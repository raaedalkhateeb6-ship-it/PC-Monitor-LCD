r"""
PC Monitor LCD Pro - licensed dashboard (v2.0).

Same display features as pc_monitor_gui.py, plus:
  * reads the Arduino's Device ID and shows it (with a Copy button)
  * "Activate": checks the license key, writes it into the firmware and uploads it
    to the Arduino (built-in avrdude) - stage 1
  * only sends data to the LCD when the license is valid on this PC AND the Arduino
    reports the same ID as activated - stage 2

Run from source:  python pc_monitor_pro.py
  needs: pip install psutil pyserial ecdsa HardwareMonitor
  and resources/firmware_uno.hex, firmware_mega.hex + resources/avrdude/ (the GitHub build adds these)
"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))      # free version lives one folder up

import license_core as L          # noqa: E402
import pc_monitor_gui as base     # noqa: E402

VERSION = "2.0 Pro"
FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
RES_DIR = os.path.join(getattr(sys, "_MEIPASS", HERE), "resources")
LICENSE_FILE = os.path.join(APP_DIR, "license.lic")
# (name, avrdude part, avrdude programmer, baud, firmware file)
UNO = ("Uno / Nano", "atmega328p", "arduino", 115200, "firmware_uno.hex")
NANO_OLD = ("Nano (old bootloader)", "atmega328p", "arduino", 57600, "firmware_uno.hex")
MEGA = ("Mega 2560", "atmega2560", "wiring", 115200, "firmware_mega.hex")
BOARDS = {"Auto": [UNO, NANO_OLD, MEGA],
          "Arduino Mega 2560": [MEGA],
          "Uno / Nano (new bootloader)": [UNO],
          "Nano (old bootloader)": [NANO_OLD]}

base.VERSION = VERSION
base.SETTINGS_FILE = os.path.join(APP_DIR, "pc_monitor_pro_settings.json")


def res(*parts):
    return os.path.join(RES_DIR, *parts)


def load_public_key():
    try:
        with open(res("public_key.txt"), encoding="utf-8") as fh:
            return L.load_public_key(fh.read())
    except Exception:
        return None


class ProApp(base.App):
    def __init__(self, root):
        self.vk = load_public_key()
        self.dev = None            # last status from the Arduino (dict) or None
        self.dev_time = 0
        self.connected_at = 0
        self.last_query = 0
        self.rx = b""
        self.lic = None            # license stored on this PC (decoded) if valid
        self.flashing = False
        self.flash_result = None
        self.pro_ready = False
        super().__init__(root)
        self.board_var = tk.StringVar(value=self.load_settings().get("board", "Auto"))
        self.build_license_panel()
        self.load_license()
        self.pro_ready = True

    # ------------------------------------------------------------ UI
    def build_license_panel(self):
        pad = {"padx": 6, "pady": 4}
        f = ttk.LabelFrame(self.root, text="Arduino & License")
        f.grid(row=3, column=0, sticky="ew", **pad)
        ttk.Label(f, text="Device ID").grid(row=0, column=0, sticky="w", **pad)
        self.id_var = tk.StringVar(value="-")
        e = ttk.Entry(f, textvariable=self.id_var, width=22, state="readonly", font=("Consolas", 11, "bold"))
        e.grid(row=0, column=1, sticky="w", **pad)
        ttk.Button(f, text="Copy", command=self.copy_id).grid(row=0, column=2, sticky="w", **pad)

        self.lic_status = ttk.Label(f, text="", wraplength=430, justify="left")
        self.lic_status.grid(row=1, column=0, columnspan=4, sticky="w", **pad)

        bf = ttk.Frame(f)
        bf.grid(row=2, column=0, columnspan=4, sticky="w", **pad)
        self.act_btn = ttk.Button(bf, text="Activate...", command=self.activate_dialog)
        self.act_btn.pack(side="left", padx=(0, 6))
        self.fw_btn = ttk.Button(bf, text="Install firmware", command=self.install_firmware)
        self.fw_btn.pack(side="left", padx=(0, 12))
        ttk.Label(bf, text="Board").pack(side="left")
        cb = ttk.Combobox(bf, textvariable=self.board_var, values=list(BOARDS), width=26, state="readonly")
        if self.board_var.get() not in BOARDS:
            self.board_var.set("Auto")
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.save_settings())

    def save_settings(self):
        super().save_settings()
        try:
            import json
            with open(base.SETTINGS_FILE, encoding="utf-8") as fh:
                data = json.load(fh)
            data["board"] = self.board_var.get() if hasattr(self, "board_var") else "Auto"
            with open(base.SETTINGS_FILE, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        except Exception:
            pass

    def copy_id(self):
        if self.dev:
            self.root.clipboard_clear()
            self.root.clipboard_append(L.format_device_id(self.dev["id_bytes"]))

    # ------------------------------------------------------------ license state
    def load_license(self):
        self.lic = None
        if self.vk and os.path.exists(LICENSE_FILE):
            try:
                with open(LICENSE_FILE, encoding="utf-8") as fh:
                    lic = L.decode_license(fh.read())
                if L.verify_license(self.vk, lic):
                    self.lic = lic
            except Exception:
                pass

    def licensed(self):
        d, lic = self.dev, self.lic
        return bool(d and lic and d["licensed"] and lic["id"] == d["id_bytes"]
                    and d.get("NAME", "") == lic["name"])

    def license_text(self):
        if not self.vk:
            return "This build has no public key - it cannot check licenses.", "red"
        if self.flashing:
            return "Programming the Arduino... do not unplug it.", "blue"
        if not self.ser:
            return "Connect to the Arduino to read its Device ID.", "gray"
        if not self.dev:
            if time.time() - self.connected_at > 7:
                return ("No reply from the Arduino. It probably doesn't have the Pro firmware yet - "
                        "click 'Install firmware'."), "red"
            return "Reading the Arduino...", "gray"
        if self.licensed():
            return f"Activated  ✔   Licensed to: {self.lic['name']}", "green"
        if self.dev["licensed"]:
            return ("The Arduino is activated, but this PC has no matching license. "
                    "Click 'Activate...' and paste the license key."), "orange"
        return ("NOT ACTIVATED - send the Device ID above to get a license key, "
                "then click 'Activate...'."), "red"

    def locked_lines(self, cols, rows):
        idtxt = self.dev["ID"] if self.dev else "????????????????"
        lines = ["NOT ACTIVATED".center(cols), (("ID " if cols >= 20 else "") + idtxt).ljust(cols)]
        if rows >= 4:
            lines += ["Open the dashboard".center(cols), "to activate".center(cols)]
        return [l[:cols].ljust(cols) for l in lines[:rows]]

    # ------------------------------------------------------------ serial
    def connect(self):
        super().connect()
        self.dev, self.rx = None, b""
        self.connected_at = time.time()
        self.last_query = 0

    def disconnect(self, msg="Disconnected"):
        super().disconnect(msg)
        self.dev = None

    def send(self, text):  # like the base one, but keeps the Arduino's replies
        if not self.ser or time.time() < self.ready_at:
            return
        try:
            self.ser.write(text.encode("latin-1", "replace"))
        except Exception as e:
            self.disconnect(f"Lost connection: {e}")

    def read_serial(self):
        if not self.ser:
            return
        try:
            n = self.ser.in_waiting
            if n:
                self.rx += self.ser.read(n)
        except Exception as e:
            self.disconnect(f"Lost connection: {e}")
            return
        while b"\n" in self.rx:
            line, self.rx = self.rx.split(b"\n", 1)
            st = L.parse_status(line.decode("latin-1").strip())
            if st:
                self.dev, self.dev_time = st, time.time()
        self.rx = self.rx[-200:]

    # ------------------------------------------------------------ main loop
    def tick(self):
        if not self.pro_ready:            # first tick runs inside base __init__
            self.root.after(1000, self.tick)
            return
        cols, rows = base.SIZES[self.size_var.get()]
        vals = self.sensors.values
        self.read_serial()
        ok = self.licensed()
        if ok:
            self.lines = [base.make_line(self.row_vars[i][0].get(), self.row_vars[i][1].get(), vals, cols)
                          for i in range(rows)]
        else:
            self.lines = self.locked_lines(cols, rows)

        if self.ser and not self.flashing and time.time() >= self.ready_at:
            if time.time() - self.last_query > (2 if not self.dev else 10):
                self.send("I?\n")
                self.last_query = time.time()
            if time.time() - getattr(self, "_size_sent", 0) > 10:
                self.send(f"S:{cols},{rows}\n")
                self._size_sent = time.time()
            if getattr(self, "_need_bl", True):
                self.send(f"B:{1 if self.backlight_var.get() else 0}\n")
                self._need_bl = False
            if ok:
                for i, line in enumerate(self.lines):
                    self.send(f"{i}:{line}\n")
        elif not self.ser:
            self._need_bl = True

        self.draw_preview(cols, rows)
        t = vals.get("CPU Temp")
        self.temp_label.config(text=f"CPU temp source: {self.sensors.temp_source}"
                                    + (f"  ({t:.0f} °C)" if t is not None else ""))
        self.id_var.set(L.format_device_id(self.dev["id_bytes"]) if self.dev else "-")
        text, color = self.license_text()
        self.lic_status.config(text=text, foreground=color)
        state = "disabled" if self.flashing else "normal"
        self.act_btn.config(state=state)
        self.fw_btn.config(state=state)
        self.root.after(1000, self.tick)

    # ------------------------------------------------------------ activation
    def activate_dialog(self):
        if not self.vk:
            messagebox.showerror("Activate", "This build has no public key.")
            return
        w = tk.Toplevel(self.root)
        w.title("Activate")
        w.transient(self.root)
        w.resizable(False, False)
        ttk.Label(w, text="Paste the license key:").grid(row=0, column=0, columnspan=3, sticky="w", padx=8, pady=6)
        txt = tk.Text(w, width=64, height=4, wrap="char", font=("Consolas", 10))
        txt.grid(row=1, column=0, columnspan=3, padx=8)
        try:
            clip = self.root.clipboard_get()
            if clip.strip().upper().startswith("PCML"):
                txt.insert("1.0", clip.strip())
        except Exception:
            pass

        def load_file():
            p = filedialog.askopenfilename(parent=w, filetypes=[("License", "*.lic"), ("All files", "*.*")])
            if p:
                with open(p, encoding="utf-8") as fh:
                    txt.delete("1.0", "end")
                    txt.insert("1.0", fh.read().strip())

        def go():
            if self.do_activate(txt.get("1.0", "end"), parent=w):
                w.destroy()

        ttk.Button(w, text="Load .lic file...", command=load_file).grid(row=2, column=0, sticky="w", padx=8, pady=8)
        ttk.Button(w, text="Activate", command=go).grid(row=2, column=2, sticky="e", padx=8, pady=8)
        w.grab_set()

    def do_activate(self, key_text, parent=None):
        try:
            lic = L.decode_license(key_text)
        except L.LicenseError as e:
            messagebox.showerror("Activate", str(e), parent=parent)
            return False
        if not L.verify_license(self.vk, lic):
            messagebox.showerror("Activate", "This license key is not valid.", parent=parent)
            return False
        if not self.dev:
            messagebox.showerror("Activate",
                                 "Connect to the Arduino first so its Device ID can be read.\n"
                                 "If it doesn't answer, click 'Install firmware' first.", parent=parent)
            return False
        if lic["id"] != self.dev["id_bytes"]:
            messagebox.showerror("Activate",
                                 f"This license is for Device ID {L.format_device_id(lic['id'])},\n"
                                 f"but the connected Arduino is {L.format_device_id(self.dev['id_bytes'])}.",
                                 parent=parent)
            return False

        with open(LICENSE_FILE, "w", encoding="utf-8") as fh:          # stage 2: this PC
            fh.write(key_text.strip() + "\n")
        self.lic = lic

        if self.dev["licensed"] and self.dev.get("NAME") == lic["name"]:
            messagebox.showinfo("Activate", f"Activated. Licensed to {lic['name']}.", parent=parent)
            return True

        if not messagebox.askokcancel(
                "Activate",
                "The license is valid.\n\nNow the dashboard will program the Arduino with the activated "
                "firmware (about 10 seconds). Don't unplug it. Continue?", parent=parent):
            return True
        self.program(lic)
        return True

    def install_firmware(self):
        lic = self.lic if (self.lic and self.dev and self.lic["id"] == self.dev["id_bytes"]) else None
        msg = ("Program the Arduino with the activated Pro firmware?" if lic else
               "Program the Arduino with the Pro firmware (not activated)?\n\n"
               "After that it shows its Device ID, which you need to get a license.")
        if messagebox.askokcancel("Install firmware", msg + "\n\nThis replaces the sketch on the Arduino."):
            self.program(lic)

    # ------------------------------------------------------------ programming (avrdude)
    def board_order(self, port):
        order = list(BOARDS.get(self.board_var.get(), BOARDS["Auto"]))
        if self.board_var.get() == "Auto":
            hint = ""
            if self.dev:                                   # Pro firmware already says what it is
                hint = self.dev.get("BRD", "")
            else:
                try:
                    for p in base.serial.tools.list_ports.comports():
                        if p.device == port:
                            hint = "MEGA" if ("mega" in (p.description or "").lower()
                                              or p.pid in (0x0010, 0x0042)) else ""
                except Exception:
                    pass
            if hint == "MEGA":
                order.sort(key=lambda b: b is not MEGA)
        return order

    def program(self, lic):
        port = self.port_var.get().split(" - ")[0].strip()
        avrdude = res("avrdude", "avrdude.exe" if os.name == "nt" else "avrdude")
        conf = res("avrdude", "avrdude.conf")
        if not port:
            messagebox.showerror("Program", "Choose the Arduino's COM port first.")
            return
        if not os.path.exists(avrdude):
            messagebox.showerror("Program", f"Missing file:\n{avrdude}")
            return
        jobs = []
        for name, part, prog, baud, fw in self.board_order(port):
            try:
                with open(res(fw), encoding="ascii") as fh:
                    patched = L.patch_hex(fh.read(), L.slot_bytes(lic))
            except (OSError, L.LicenseError) as e:
                messagebox.showerror("Program", f"Firmware for {name}: {e}")
                return
            tmp = os.path.join(tempfile.gettempdir(), f"pcm_pro_{part}.hex")
            with open(tmp, "w", encoding="ascii") as fh:
                fh.write(patched)
            jobs.append((name, part, prog, baud, tmp))

        self.disconnect("Programming...")
        self.flashing = True
        self.flash_result = None

        def work():
            log = []
            ok = False
            for name, part, prog, baud, tmp in jobs:
                cmd = [avrdude, "-p", part, "-c", prog, "-P", port, "-b", str(baud),
                       "-D", "-U", f"flash:w:{tmp}:i"]
                if os.path.exists(conf):
                    cmd[1:1] = ["-C", conf]
                try:
                    flags = 0x08000000 if os.name == "nt" else 0      # CREATE_NO_WINDOW
                    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, creationflags=flags)
                    log.append(f"--- {name}: {part}, {prog}, {baud} baud ---\n{r.stdout}{r.stderr}")
                    if r.returncode == 0:
                        ok = True
                        log.append(f"Programmed as {name}.")
                        break
                except Exception as e:
                    log.append(f"--- {name} ---\n{e}")
            self.flash_result = (ok, "\n".join(log))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(500, self.program_wait)

    def program_wait(self):
        if self.flash_result is None:
            self.root.after(500, self.program_wait)
            return
        ok, log = self.flash_result
        self.flashing = False
        if ok:
            self.set_status("Programmed OK - reconnecting...", "green")
            self.root.after(1500, self.connect)
        else:
            self.set_status("Programming failed", "red")
            w = tk.Toplevel(self.root)
            w.title("Programming failed")
            ttk.Label(w, text="Upload failed. Check the COM port and board type, close other programs "
                              "using the port (Arduino IDE), then try again.",
                      wraplength=520).pack(padx=8, pady=6, anchor="w")
            t = tk.Text(w, width=90, height=18, font=("Consolas", 9))
            t.pack(padx=8, pady=(0, 8))
            t.insert("1.0", log[-6000:])

    def restart_admin(self):
        import ctypes
        self.save_settings()
        self.disconnect()
        exe, args = (sys.executable, "") if FROZEN else (sys.executable, f'"{os.path.abspath(__file__)}"')
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, APP_DIR, 1)
        if rc > 32:
            self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except Exception:
        pass
    ProApp(root)
    root.mainloop()
