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


class LibreHW:
    """CPU/GPU sensors straight from LibreHardwareMonitorLib (same driver as the LHM app).
    Needs: pip install HardwareMonitor, the PawnIO driver, and Administrator rights."""

    def __init__(self):
        self.computer = None
        self.error = None
        try:
            from HardwareMonitor.Hardware import Computer
            c = Computer()
            c.IsCpuEnabled = True
            c.IsGpuEnabled = True
            c.Open()
            self.computer = c
        except ImportError:
            self.error = "pip install HardwareMonitor"
        except Exception as e:
            self.error = f"library error: {e}"

    def read(self):
        """-> {"cpu_temp": float|None, "gpu_temp": float|None, "gpu_load": float|None}"""
        out = {"cpu_temp": None, "gpu_temp": None, "gpu_load": None}
        if not self.computer:
            return out
        cpu_c, gpu_t, gpu_l = [], [], []
        for hw in self.computer.Hardware:
            kind = str(hw.HardwareType).lower()
            if "cpu" not in kind and "gpu" not in kind:
                continue
            hw.Update()
            for sub in hw.SubHardware:
                sub.Update()
            sensors = list(hw.Sensors) + [x for sub in hw.SubHardware for x in sub.Sensors]
            for sn in sensors:
                if sn.Value is None:
                    continue
                st, name, val = str(sn.SensorType), str(sn.Name), float(sn.Value)
                if "cpu" in kind and st == "Temperature":
                    cpu_c.append(("/cpu/" + str(sn.Identifier), name, val))
                elif "gpu" in kind and st == "Temperature":
                    gpu_t.append((name, val))
                elif "gpu" in kind and st == "Load":
                    gpu_l.append((name, val))
        out["cpu_temp"] = pick_cpu_temp(cpu_c)
        out["gpu_temp"] = pick_named(gpu_t, ("gpu core", "core", "gpu"))
        out["gpu_load"] = pick_named(gpu_l, ("gpu core", "core", "d3d 3d", "gpu"))
        return out

    def close(self):
        try:
            if self.computer:
                self.computer.Close()
        except Exception:
            pass


def pick_named(items, prefs):
    for p in prefs:
        for name, val in items:
            if p in name.lower():
                return val
    return items[0][1] if items else None


BAUD = 115200
import sys

FROZEN = getattr(sys, "frozen", False)  # True when running as the .exe
APP_DIR = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(APP_DIR, "pc_monitor_settings.json")
VERSION = "1.1"
DEG = "\xDF"    # degree sign in the LCD's character set
DOWN = "\x06"   # custom char: down arrow
UP = "\x07"     # custom char: up arrow

# metrics that are a 0..100 value and can be shown as number / bar
GAUGES = ["CPU", "RAM", "Disk", "CPU Temp", "GPU Load", "GPU Temp"]
# metrics that are text only (style is ignored)
TEXTS = ["CPU + Temp", "RAM (GB)", "Disk free", "Network", "Time", "Date & Time", "Uptime"]
METRICS = GAUGES + TEXTS + ["Empty"]
TEMPS = {"CPU Temp", "GPU Temp"}
STYLES = ["Number + Bar", "Bar", "Number"]
SIZES = {"16x2": (16, 2), "20x2": (20, 2), "20x4": (20, 4)}
SHORT1 = {"CPU": "C", "RAM": "R", "Disk": "D", "CPU Temp": "T", "GPU Load": "G", "GPU Temp": "g"}
SHORT3 = {"CPU": "CPU", "RAM": "RAM", "Disk": "DSK", "CPU Temp": "TMP", "GPU Load": "GPU", "GPU Temp": "GTp"}
LONG = {"CPU": "CPU Usage", "RAM": "RAM Usage", "Disk": "Disk", "CPU Temp": "CPU Temp",
        "GPU Load": "GPU Load", "GPU Temp": "GPU Temp"}
DEFAULT_ROWS = [("CPU", "Number + Bar"), ("RAM", "Number + Bar"),
                ("CPU Temp", "Number + Bar"), ("Network", "Number")]


# ---------------------------------------------------------------- sensors
class Sensors(threading.Thread):
    """Reads values in the background so the GUI never freezes."""

    def __init__(self):
        super().__init__(daemon=True)
        self.disk = "C:\\" if platform.system() == "Windows" else "/"
        self.values = {"CPU": 0, "RAM": 0, "Disk": 0, "CPU Temp": None,
                       "GPU Load": None, "GPU Temp": None,
                       "ram_used": 0.0, "ram_total": 0.0, "disk_free": 0.0, "disk_total": 0.0,
                       "net_down": 0.0, "net_up": 0.0, "uptime": 0}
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
            self._lhw = LibreHW()
        psutil.cpu_percent(interval=None)
        net0, t0 = psutil.net_io_counters(), time.time()
        boot = psutil.boot_time()
        n = 0
        while True:
            cpu = psutil.cpu_percent(interval=1)  # 1 s loop timer
            mem = psutil.virtual_memory()
            v = dict(self.values)
            try:
                du = psutil.disk_usage(self.disk)
                v.update({"Disk": du.percent, "disk_free": du.free / 1024**3,
                          "disk_total": du.total / 1024**3})
            except Exception:
                pass
            net1, t1 = psutil.net_io_counters(), time.time()
            dt = max(t1 - t0, 0.001)
            v["net_down"] = max(net1.bytes_recv - net0.bytes_recv, 0) / dt
            v["net_up"] = max(net1.bytes_sent - net0.bytes_sent, 0) / dt
            net0, t0 = net1, t1
            v["disk_name"] = self.disk.rstrip("\\/") or "/"
            v.update({"CPU": cpu, "RAM": mem.percent, "uptime": int(t1 - boot),
                      "ram_used": mem.used / 1024**3, "ram_total": mem.total / 1024**3})
            if n % 2 == 0:  # temperatures every 2 s
                v["CPU Temp"], v["GPU Temp"], v["GPU Load"] = self.read_hw()
            self.values = v
            n += 1

    # --- CPU temp: psutil (Linux) -> LibreHardwareMonitorLib -> LHM WMI -> LHM web server
    def read_hw(self):
        gpu_t = gpu_l = None
        if self._lhw and self._lhw.computer:
            try:
                r = self._lhw.read()
                gpu_t, gpu_l = r["gpu_temp"], r["gpu_load"]
                if r["cpu_temp"] is not None:
                    self.temp_source = "built-in (LibreHardwareMonitorLib)"
                    return r["cpu_temp"], gpu_t, gpu_l
            except Exception:
                pass
        return self.read_temp(), gpu_t, gpu_l

    def read_temp(self):
        try:
            temps = psutil.sensors_temperatures()
            for key in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
                if temps.get(key):
                    self.temp_source = f"psutil ({key})"
                    return temps[key][0].current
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


def rate(bps):
    """Bytes/s -> 4-5 char text like '850K', '1.2M', '12M'."""
    for unit, div in (("G", 1024**3), ("M", 1024**2), ("K", 1024)):
        if bps >= div:
            x = bps / div
            return f"{x:.1f}{unit}" if x < 10 else f"{x:.0f}{unit}"
    return f"{bps:.0f}B"


def fit(text, width, label=""):
    """'label' left, 'text' right, padded/cut to width."""
    if label and len(label) + 1 + len(text) <= width:
        return label + text.rjust(width - len(label))
    return text[:width].center(width)


def gauge_text(metric, val):
    if val is None:
        return " N/A", " N/A"
    if metric in TEMPS:
        return f"{round(val):3d}{DEG}", f"{round(val):3d}{DEG}C"
    return f"{round(val):3d}%", f"{round(val):3d}%"


def make_line(metric, style, values, width):
    line = _make_line(metric, style, values, width)
    return line[:width].ljust(width)


def _make_line(metric, style, v, width):
    wide = width >= 20
    if metric == "Empty":
        return ""

    if metric in GAUGES:
        val = v.get(metric)
        pct = 0 if val is None else val  # temperature bar = 0..100 °C
        short, long_ = gauge_text(metric, val)
        label = SHORT3[metric] if wide else SHORT1[metric]
        if style == "Number":
            return fit(long_, width, LONG[metric])
        if style == "Bar":
            head = label + (" " if wide else "")
            return head + bar(width - len(head), pct)
        head = label + short + " "                 # "CPU 45% " / "C 45% "
        return head + bar(width - len(head), pct)

    if metric == "CPU + Temp":
        _, t = gauge_text("CPU Temp", v.get("CPU Temp"))
        return fit(f"{round(v['CPU']):3d}% {t}", width, "CPU")
    if metric == "RAM (GB)":
        return fit(f"{v['ram_used']:.1f}/{v['ram_total']:.0f}G", width, "RAM")
    if metric == "Disk free":
        drive = v.get("disk_name", "Disk")
        return fit(f"{v['disk_free']:.0f}/{v['disk_total']:.0f}G free", width, drive)
    if metric == "Network":
        s = f"{DOWN}{rate(v['net_down']):>5} {UP}{rate(v['net_up']):>5}"
        return fit(s, width, "Net" if wide else "")
    if metric == "Time":
        return fit(time.strftime("%H:%M:%S"), width, "Time")
    if metric == "Date & Time":
        fmt = "%a %d/%m/%Y %H:%M" if wide else "%d/%m %H:%M:%S"
        return time.strftime(fmt).center(width)
    if metric == "Uptime":
        s = v["uptime"]
        d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
        txt = f"{d}d {h:02d}:{m:02d}" if d else f"{h:02d}:{m:02d}:{s % 60:02d}"
        return fit(txt, width, "Uptime" if wide else "Up")
    return ""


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
            m = ttk.Combobox(f, textvariable=mv, values=METRICS, width=12, state="readonly")
            st = ttk.Combobox(f, textvariable=sv, values=STYLES, width=13, state="readonly")
            m.bind("<<ComboboxSelected>>", lambda e: self.on_metric())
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
        self.on_metric(save=False)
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
        self.cw, self.ch = (20, 32) if cols <= 16 else (18, 30)
        self.canvas.config(width=cols * self.cw + 12, height=rows * self.ch + 12)
        self._size_sent = 0  # tell the Arduino the new size
        if save:
            self.save_settings()

    def on_metric(self, save=True):
        # style only matters for gauge metrics (CPU, RAM, temps...)
        for (mv, sv), (lbl, m, st) in zip(self.row_vars, self.row_widgets):
            st.config(state="readonly" if mv.get() in GAUGES else "disabled")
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
            self._size_sent = 0
            self._need_bl = True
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
            if time.time() - getattr(self, "_size_sent", 0) > 10:  # resend size every 10 s
                self.send(f"S:{cols},{rows}\n")
                self._size_sent = time.time()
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
                    shown = {DEG: "°", DOWN: "↓", UP: "↑"}.get(ch, ch)
                    c.create_text(x + self.cw / 2, y + self.ch / 2, text=shown, fill=on,
                                  font=("Consolas", 14 if self.cw >= 20 else 13, "bold"))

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
