r"""
PC Monitor sender - reads CPU / RAM / Disk usage and sends it to the Arduino.

Install:   pip install psutil pyserial
Run:       python pc_monitor.py            (auto-detects the Arduino port)
           python pc_monitor.py COM5       (or give the port yourself)
           python pc_monitor.py COM5 D:\   (and choose which disk to show)
"""
import sys
import time
import platform

import psutil
import serial
import serial.tools.list_ports

BAUD = 115200
KNOWN_CHIPS = ("arduino", "ch340", "ch341", "cp210", "ft232", "usb-serial", "usb serial")


def find_port():
    ports = list(serial.tools.list_ports.comports())
    for p in ports:
        text = f"{p.description} {p.manufacturer or ''}".lower()
        if any(k in text for k in KNOWN_CHIPS):
            return p.device
    return ports[0].device if ports else None


def default_disk():
    return "C:\\" if platform.system() == "Windows" else "/"


def open_serial(port):
    ser = serial.Serial(port, BAUD, timeout=1)
    time.sleep(2)  # opening the port resets the Arduino; let it boot
    return ser


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else None
    disk_path = sys.argv[2] if len(sys.argv) > 2 else default_disk()
    psutil.cpu_percent(interval=None)  # prime the CPU counter

    ser = None
    while True:
        try:
            if ser is None:
                p = port or find_port()
                if not p:
                    print("No serial port found, retrying...")
                    time.sleep(3)
                    continue
                print(f"Connecting to {p} ...")
                ser = open_serial(p)
                print("Connected. Ctrl+C to stop.")

            cpu = round(psutil.cpu_percent(interval=1))  # also acts as the 1 s loop delay
            mem = psutil.virtual_memory()
            dsk = psutil.disk_usage(disk_path)

            used10 = round(mem.used / 1024**3 * 10)
            total10 = round(mem.total / 1024**3 * 10)
            line = f"{cpu},{round(mem.percent)},{round(dsk.percent)},{used10},{total10}\n"
            ser.write(line.encode())
            reply = ""
            while ser.in_waiting:
                reply = ser.readline().decode(errors="replace").strip() or reply
            print(f"CPU {cpu:3d}%  RAM {mem.percent:5.1f}%  DISK {dsk.percent:5.1f}%   Arduino: {reply or '(no reply)'}      ", end="\r")

        except (serial.SerialException, OSError) as e:
            print(f"\nSerial error: {e} - reconnecting...")
            try:
                if ser:
                    ser.close()
            except Exception:
                pass
            ser = None
            time.sleep(2)
        except KeyboardInterrupt:
            print("\nBye")
            if ser:
                ser.close()
            break


if __name__ == "__main__":
    main()
