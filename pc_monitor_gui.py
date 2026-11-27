r"""
PC Monitor GUI - choose what the Arduino I2C LCD shows.

Install:  pip install psutil pyserial
CPU temperature on Windows (built in, no LibreHardwareMonitor window needed):
          pip install HardwareMonitor
          winget install PawnIO          (the kernel driver, install once)
          and run this program as Administrator.
Run:      python pc_monitor_gui.py        (pythonw to hide the console)
"""
import json
import os
import platform
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import ttk

import psutil
import serial
import serial.tools.list_ports

try:
    import wmi  # optional, Windows only
except Exception:
    wmi = None


def is_admin():
    if platform.system() != "Windows":
        return True
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


class LibreHWTemp:
    """CPU temperature straight from LibreHardwareMonitorLib (same driver as the LHM app).
    Needs: pip install HardwareMonitor, the PawnIO driver, and Administrator rights."""

    def __init__(self):
        self.computer = None
        self.error = None
        try:
            from HardwareMonitor.Hardware import Computer
            c = Computer()
            c.IsCpuEnabled = True
            c.Open()
            self.computer = c
        except ImportError:
            self.error = "pip install HardwareMonitor"
        except Exception as e:
            self.error = f"library error: {e}"

    def read(self):
        if not self.computer:
            return None
        cands = []
        for hw in self.computer.Hardware:
            if "cpu" not in str(hw.HardwareType).lower():
                continue
            hw.Update()
            for sub in hw.SubHardware:
                sub.Update()
            sensors = list(hw.Sensors) + [x for sub in hw.SubHardware for x in sub.Sensors]
            for sn in sensors:
                if str(sn.SensorType) == "Temperature" and sn.Value is not None:
                    cands.append(("/cpu/" + str(sn.Identifier), str(sn.Name), float(sn.Value)))
        return pick_cpu_temp(cands)

    def close(self):
        try:
            if self.computer:
                self.computer.Close()
        except Exception:
            pass

BAUD = 115200
import sys

FROZEN = getattr(sys, "frozen", False)  # True when running as the .exe
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(APP_DIR, "pc_monitor_settings.json")
VERSION = "1.0"
DEG = "\xDF"  # degree sign in the LCD's character set

METRICS = ["CPU", "RAM", "RAM (GB)", "Disk", "CPU Temp", "Empty"]
STYLES = ["Number + Bar", "Bar", "Number"]
SIZES = {"16x2": (16, 2), "20x2": (20, 2), "20x4": (20, 4)}
SHORT = {"CPU": "C", "RAM": "R", "Disk": "D", "CPU Temp": "T"}
LONG = {"CPU": "CPU Usage", "RAM": "RAM Usage", "Disk": "Disk", "CPU Temp": "CPU Temp"}
DEFAULT_ROWS = [("CPU", "Number + Bar"), ("RAM", "Number + Bar"),
                ("Disk", "Number + Bar"), ("CPU Temp", "Number + Bar")]


# ---------------------------------------------------------------- sensors
class Sensors(threading.Thread):
    """Reads values in the background so the GUI never freezes."""

    def __init__(self):
        super().__init__(daemon=True)
        self.disk = "C:\\" if platform.system() == "Windows" else "/"
        self.values = {"CPU": 0, "RAM": 0, "Disk": 0, "CPU Temp": None,
                       "ram_used": 0.0, "ram_total": 0.0}
        self.temp_source = "searching..."
        self._wmi = {}
        self._wmi_ready = False
        self._lhw = None

    def run(self):
        if wmi:
            try:
                import pythoncom
                pythoncom.CoInitialize()
                self._wmi_ready = True
            except Exception:
                pass
        if platform.system() == "Windows" and is_admin():
            self._lhw = LibreHWTemp()
        psutil.cpu_percent(interval=None)
        n = 0
        while True:
            cpu = psutil.cpu_percent(interval=1)  # 1 s loop timer
            mem = psutil.virtual_memory()
            try:
                dsk = psutil.disk_usage(self.disk).percent
            except Exception:
                dsk = 0
            v = dict(self.values)
            v.update({"CPU": cpu, "RAM": mem.percent, "Disk": dsk,
                      "ram_used": mem.used / 1024**3, "ram_total": mem.total / 1024**3})
            if n % 2 == 0:  # temperature every 2 s
                v["CPU Temp"] = self.read_temp()
            self.values = v
            n += 1

    # --- CPU temperature: psutil (Linux) -> LibreHardwareMonitor WMI -> LHM web server
    def read_temp(self):
        try:
            temps = psutil.sensors_temperatures()
            for key in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
                if temps.get(key):
                    self.temp_source = f"psutil ({key})"
                    return temps[key][0].current
        except Exception:
            pass

        if self._lhw and self._lhw.computer:
            try:
                t = self._lhw.read()
                if t is not None:
                    self.temp_source = "built-in (LibreHardwareMonitorLib)"
                    return t
            except Exception:
                pass

        if wmi and self._wmi_ready:
            for ns in ("root\\LibreHardwareMonitor", "root\\OpenHardwareMonitor"):
                try:
                    if ns not in self._wmi:
                        self._wmi[ns] = wmi.WMI(namespace=ns)
                    cands = [(s.Identifier or "", s.Name or "", float(s.Value))
                             for s in self._wmi[ns].Sensor(SensorType="Temperature")]
                    t = pick_cpu_temp(cands)
                    if t is not None:
                        self.temp_source = ns.split("\\")[1] + " (WMI)"
                        return t
                except Exception:
                    self._wmi.pop(ns, None)

        try:
            with urllib.request.urlopen("http://localhost:8085/data.json", timeout=0.5) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            cands = []
            walk_lhm_json(data, "", cands)
            t = pick_cpu_temp(cands)
            if t is not None:
                self.temp_source = "LibreHardwareMonitor (web)"
                return t
        except Exception:
            pass

        if platform.system() == "Windows" and not is_admin():
            self.temp_source = "not found - run as Administrator"
        elif self._lhw and self._lhw.error:
            self.temp_source = f"not found - {self._lhw.error}"
        elif self._lhw and self._lhw.computer:
            self.temp_source = "not found - install PawnIO driver (winget install PawnIO)"
        else:
            self.temp_source = "not found"
        return None


def walk_lhm_json(node, path, out):
    text = node.get("Text", "")
    val = str(node.get("Value", ""))
    sid = node.get("SensorId", "") or ""
    here = f"{path}/{text}"
    if "°C" in val or node.get("Type") == "Temperature":
        try:
            num = float(val.replace("°C", "").replace(",", ".").strip())
            out.append((sid or here, text, num))
        except ValueError:
            pass
    for ch in node.get("Children", []):
        walk_lhm_json(ch, here, out)


def pick_cpu_temp(cands):
    """cands = [(identifier/path, name, value)] -> best CPU temperature or None."""
    def is_cpu(ident):
        i = ident.lower()
        return "cpu" in i or "intel" in i or "amd" in i or "ryzen" in i
    prefs = ("cpu package", "core (tctl/tdie)", "tctl", "tdie", "core average", "cpu", "core")
    cpu = [c for c in cands if is_cpu(c[0]) and c[2] > 0]
    for p in prefs:
        for ident, name, val in cpu:
            if p in name.lower():
                return val
    return cpu[0][2] if cpu else None


# ---------------------------------------------------------------- LCD text
def bar(cells, pct):
    """Bar of 'cells' characters; bytes 1..5 = partial/full segments."""
    pct = max(0.0, min(100.0, pct))
    units = round(cells * 5 * pct / 100)
    out = ""
    for i in range(cells):
        u = units - i * 5
        out += "\x05" if u >= 5 else (chr(u) if u > 0 else " ")
    return out


def make_line(metric, style, values, width):
    if metric == "Empty":
        return " " * width

    if metric == "RAM (GB)":
        s = f"RAM {values['ram_used']:.1f}/{values['ram_total']:.0f}G"
        if len(s) > width:
            s = f"{values['ram_used']:.1f}/{values['ram_total']:.0f}GB"
        return s[:width].ljust(width)

    val = values.get(metric)
    is_temp = metric == "CPU Temp"
    pct = 0 if val is None else (min(val, 100) if is_temp else val)  # temp bar: 0..100 °C

    if val is None:
        num_short, num_long = " N/A", " N/A"
    elif is_temp:
        num_short = f"{round(val):3d}{DEG}"         # " 52°"
        num_long = f"{round(val):3d}{DEG}C"         # " 52°C"
    else:
        num_short = num_long = f"{round(val):3d}%"  # " 45%"

    if style == "Number":
        name = LONG[metric]
        return (name.ljust(width - len(num_long)) + num_long)[:width]
    if style == "Bar":
        return SHORT[metric] + bar(width - 1, pct)
    # Number + Bar: "C 45% " + bar
    head = SHORT[metric] + num_short + " "
    return head + bar(width - len(head), pct)


# ---------------------------------------------------------------- GUI
class App:
    def __init__(self, root):
        self.root = root
        root.title(f"PC Monitor - LCD  v{VERSION}")
        try:
            icon = os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "icon.ico")
            if os.path.exists(icon):
                root.iconbitmap(icon)
        except Exception:
            pass
        root.resizable(False, False)
        self.sensors = Sensors()
        self.sensors.start()
        self.ser = None
        self.ready_at = 0
        self.lines = []

        s = self.load_settings()
        self.port_var = tk.StringVar(value=s.get("port", ""))
        self.size_var = tk.StringVar(value=s.get("size", "16x2"))
        self.disk_var = tk.StringVar(value=s.get("disk", self.sensors.disk))
        self.backlight_var = tk.BooleanVar(value=s.get("backlight", True))
        self.autoconnect_var = tk.BooleanVar(value=s.get("autoconnect", False))
        saved_rows = s.get("rows", DEFAULT_ROWS)
        self.row_vars = []
        for i in range(4):
            m, st = saved_rows[i] if i < len(saved_rows) else DEFAULT_ROWS[i]
            self.row_vars.append((tk.StringVar(value=m), tk.StringVar(value=st)))
        self.sensors.disk = self.disk_var.get()

        pad = {"padx": 6, "pady": 4}

        # connection
        f = ttk.LabelFrame(root, text="Connection")
        f.grid(row=0, column=0, sticky="ew", **pad)
        ttk.Label(f, text="Port").grid(row=0, column=0, **pad)
        self.port_box = ttk.Combobox(f, textvariable=self.port_var, width=28)
        self.port_box.grid(row=0, column=1, **pad)
        ttk.Button(f, text="↻", width=3, command=self.refresh_ports).grid(row=0, column=2)
        self.conn_btn = ttk.Button(f, text="Connect", command=self.toggle_connect)
        self.conn_btn.grid(row=0, column=3, **pad)
        self.status = ttk.Label(f, text="Disconnected", foreground="red")
        self.status.grid(row=1, column=0, columnspan=4, sticky="w", **pad)
        ttk.Checkbutton(f, text="Connect on start", variable=self.autoconnect_var,
                        command=self.save_settings).grid(row=2, column=0, columnspan=2, sticky="w", **pad)

        # display options
        f = ttk.LabelFrame(root, text="Display")
        f.grid(row=1, column=0, sticky="ew", **pad)
        ttk.Label(f, text="LCD size").grid(row=0, column=0, sticky="w", **pad)
        cb = ttk.Combobox(f, textvariable=self.size_var, values=list(SIZES), width=8, state="readonly")
        cb.grid(row=0, column=1, sticky="w", **pad)
        cb.bind("<<ComboboxSelected>>", lambda e: self.on_size())
        ttk.Checkbutton(f, text="Backlight", variable=self.backlight_var,
                        command=self.send_backlight).grid(row=0, column=2, **pad)

        ttk.Label(f, text="Disk").grid(row=1, column=0, sticky="w", **pad)
        disks = [p.mountpoint for p in psutil.disk_partitions(all=False)] or [self.sensors.disk]
        cb = ttk.Combobox(f, textvariable=self.disk_var, values=disks, width=8, state="readonly")
        cb.grid(row=1, column=1, sticky="w", **pad)
        cb.bind("<<ComboboxSelected>>", lambda e: self.on_disk())

        self.row_widgets = []
        for i, (mv, sv) in enumerate(self.row_vars):
            lbl = ttk.Label(f, text=f"Line {i + 1}")
            m = ttk.Combobox(f, textvariable=mv, values=METRICS, width=10, state="readonly")
            st = ttk.Combobox(f, textvariable=sv, values=STYLES, width=13, state="readonly")
            m.bind("<<ComboboxSelected>>", lambda e: self.save_settings())
            st.bind("<<ComboboxSelected>>", lambda e: self.save_settings())
            self.row_widgets.append((lbl, m, st))

        # preview
        f = ttk.LabelFrame(root, text="LCD preview")
        f.grid(row=2, column=0, sticky="ew", **pad)
        self.canvas = tk.Canvas(f, bg="#1a3cff", highlightthickness=0)
        self.canvas.pack(padx=8, pady=8)
        self.temp_label = ttk.Label(f, text="")
        self.temp_label.pack(anchor="w", padx=8, pady=(0, 6))
        if platform.system() == "Windows" and not is_admin():
            ttk.Button(f, text="Restart as Administrator (for CPU temp)",
                       command=self.restart_admin).pack(anchor="w", padx=8, pady=(0, 8))

        self.refresh_ports()
        self.on_size(save=False)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if self.autoconnect_var.get():
            root.after(500, self.connect)
        self.tick()

    # ---------- settings
    def load_settings(self):
        try:
            with open(SETTINGS_FILE, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return {}

    def save_settings(self):
        data = {"port": self.port_var.get(), "size": self.size_var.get(),
                "disk": self.disk_var.get(), "backlight": self.backlight_var.get(),
                "autoconnect": self.autoconnect_var.get(),
                "rows": [(m.get(), s.get()) for m, s in self.row_vars]}
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
        except Exception:
            pass

    # ---------- layout
    def on_size(self, save=True):
        cols, rows = SIZES[self.size_var.get()]
        for i, (lbl, m, st) in enumerate(self.row_widgets):
            if i < rows:
                lbl.grid(row=2 + i, column=0, sticky="w", padx=6, pady=3)
                m.grid(row=2 + i, column=1, sticky="w", padx=6, pady=3)
                st.grid(row=2 + i, column=2, sticky="w", padx=6, pady=3)
            else:
                lbl.grid_remove(); m.grid_remove(); st.grid_remove()
        self.cw, self.ch = 20, 32
        self.canvas.config(width=cols * self.cw + 12, height=rows * self.ch + 12)
        if save:
            self.save_settings()

    def on_disk(self):
        self.sensors.disk = self.disk_var.get()
        self.save_settings()

    # ---------- serial
    def refresh_ports(self):
        ports = list(serial.tools.list_ports.comports())
        items = [f"{p.device} - {p.description}" for p in ports]
        self.port_box["values"] = items
        cur = self.port_var.get().split(" - ")[0]
        match = [i for i in items if i.split(" - ")[0] == cur]
        if match:
            self.port_var.set(match[0])
        elif items:
            keys = ("arduino", "ch340", "ch341", "cp210", "ft232", "usb-serial", "usb serial")
            best = [i for i in items if any(k in i.lower() for k in keys)]
            self.port_var.set(best[0] if best else items[0])

    def toggle_connect(self):
        self.disconnect() if self.ser else self.connect()

    def connect(self):
        port = self.port_var.get().split(" - ")[0].strip()
        if not port:
            self.set_status("Choose a port", "red")
            return
        try:
            self.ser = serial.Serial(port, BAUD, timeout=0, write_timeout=1)
            self.ready_at = time.time() + 2  # Arduino resets when the port opens
            self.conn_btn.config(text="Disconnect")
            self.set_status(f"Connected to {port}", "green")
            self.save_settings()
        except Exception as e:
            self.ser = None
            self.set_status(f"Cannot open {port}: {e}", "red")

    def disconnect(self, msg="Disconnected"):
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass
        self.ser = None
        self.conn_btn.config(text="Connect")
        self.set_status(msg, "red")

    def set_status(self, text, color):
        self.status.config(text=text, foreground=color)

    def send(self, text):
        if not self.ser or time.time() < self.ready_at:
            return
        try:
            self.ser.write(text.encode("latin-1", "replace"))
            self.ser.reset_input_buffer()
        except Exception as e:
            self.disconnect(f"Lost connection: {e}")

    def send_backlight(self):
        self.save_settings()
        self.send(f"B:{1 if self.backlight_var.get() else 0}\n")

    # ---------- main loop
    def tick(self):
        cols, rows = SIZES[self.size_var.get()]
        vals = self.sensors.values
        self.lines = [make_line(self.row_vars[i][0].get(), self.row_vars[i][1].get(), vals, cols)
                      for i in range(rows)]
        if self.ser and time.time() >= self.ready_at:
            if getattr(self, "_need_bl", True):
                self.send(f"B:{1 if self.backlight_var.get() else 0}\n")
                self._need_bl = False
            for i, line in enumerate(self.lines):
                self.send(f"{i}:{line}\n")
        elif not self.ser:
            self._need_bl = True
        self.draw_preview(cols, rows)
        t = vals.get("CPU Temp")
        self.temp_label.config(text=f"CPU temp source: {self.sensors.temp_source}"
                                    + (f"  ({t:.0f} °C)" if t is not None else ""))
        self.root.after(1000, self.tick)

    def draw_preview(self, cols, rows):
        c = self.canvas
        c.delete("all")
        on = "#e8f0ff" if self.backlight_var.get() else "#7a86b8"
        c.config(bg="#1a3cff" if self.backlight_var.get() else "#0b1a70")
        for r, line in enumerate(self.lines):
            for i, ch in enumerate(line):
                x = 6 + i * self.cw
                y = 6 + r * self.ch
                c.create_rectangle(x + 1, y + 1, x + self.cw - 1, y + self.ch - 1,
                                   outline="", fill="#2448ff")
                o = ord(ch)
                if 1 <= o <= 5:
                    w = (self.cw - 4) * o / 5
                    c.create_rectangle(x + 2, y + 4, x + 2 + w, y + self.ch - 4, outline="", fill=on)
                else:
                    shown = "°" if ch == DEG else ch
                    c.create_text(x + self.cw / 2, y + self.ch / 2, text=shown, fill=on,
                                  font=("Consolas", 14, "bold"))

    def restart_admin(self):
        import ctypes
        self.save_settings()
        self.disconnect()
        if FROZEN:
            exe, args = sys.executable, ""
        else:
            exe, args = sys.executable, f'"{os.path.abspath(__file__)}"'
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, APP_DIR, 1)
        if rc > 32:  # started OK
            self.root.destroy()

    def on_close(self):
        self.save_settings()
        self.disconnect()
        if self.sensors._lhw:
            self.sensors._lhw.close()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except Exception:
        pass
    App(root)
    root.mainloop()
