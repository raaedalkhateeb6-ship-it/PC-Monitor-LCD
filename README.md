# PC Monitor LCD with GUI

Shows PC stats (CPU, RAM, disk, CPU temperature) on an Arduino with an I2C character LCD. You choose what each line shows from a Windows GUI.

![16x2 I2C LCD showing CPU usage and CPU temperature](docs/lcd_demo.jpg)

## Download (Windows)
Get `PC-Monitor-LCD.exe` and the Arduino sketch from the [Releases page](../../releases). The exe needs no Python. It asks for Administrator rights when it starts, which are needed for the CPU temperature.

To build it yourself: `pip install -r requirements.txt pyinstaller`, then run the command in `.github/workflows/release.yml`.

## 1. Arduino
1. Wiring (Uno/Nano): GND→GND, VCC→5V, SDA→A4, SCL→A5
2. Install the **LiquidCrystal I2C** library (by Frank de Brabander).
3. Upload `PC_Monitor_LCD_GUI/PC_Monitor_LCD_GUI.ino`. **No editing needed.** The same sketch works for 16x2, 20x2 and 20x4 LCDs:
   - the I2C address (0x27 / 0x3F) is found automatically
   - the GUI tells the Arduino the LCD size, and the Arduino remembers it in EEPROM
4. The LCD should show "Waiting for PC".

## 2. PC
```
pip install -r requirements.txt
python pc_monitor_gui.py
```
- Choose the COM port and click **Connect**. Close the Arduino Serial Monitor first.
- Pick the **LCD size** that matches the sketch.
- For each line, choose:
  - **What to show:**
    - With a style (Number + Bar, Bar, Number): CPU, RAM, Disk, CPU Temp, GPU Load, GPU Temp
    - Text lines: CPU + Temp, RAM (GB), Disk free, Network (↓ download / ↑ upload speed), Time, Date & Time, Uptime, Empty
  - **How to show it:** Number + Bar, Bar, or Number (only for the first group)
- The preview in the window shows exactly what the LCD shows.
- Settings are saved in `pc_monitor_settings.json`. Tick **Connect on start** to connect automatically.
- To run without a console window, use `pythonw pc_monitor_gui.py`.

## 3. CPU temperature on Windows
CPU temperature can only be read through a kernel driver. The GUI loads LibreHardwareMonitor's own library, which uses the same driver, so you **don't** need the LibreHardwareMonitor window open.

Do this once:
```
pip install HardwareMonitor
winget install PawnIO
```
- `HardwareMonitor` is the Python package for LibreHardwareMonitorLib.
- **PawnIO** is the signed kernel driver it uses. You can also get it from https://pawnio.eu

Then run the GUI **as Administrator**. Either use an admin terminal, or click **Restart as Administrator** in the window.

The line at the bottom of the window tells you what's missing, if anything:
- `built-in (LibreHardwareMonitorLib)`: working
- `run as Administrator`: start it as admin
- `pip install HardwareMonitor`: the package isn't installed
- `install PawnIO driver`: the driver is missing

Fallback: if the LibreHardwareMonitor app is running with **Options → Remote Web Server → Run** on, the GUI uses that instead.

## 20x4 example
```
CPU 45% █████▎
RAM 62% ███████▎
TMP 52° ██████▏
Net    ↓ 1.2M ↑ 350K
```
On 20-column LCDs the labels are 3 letters (CPU, RAM, DSK, TMP, GPU, GTp = GPU temp) and the bars are longer. On 16 columns they are 1 letter (C, R, D, T, G, g).

GPU Load and GPU Temp come from the same library as the CPU temperature, so they also need Administrator rights and PawnIO.

## Examples (16x2)
```
C 45% █████▌        CPU Usage    45%
R 62% ██████▏       T 52° █████▏
```

## Examples (no GUI)
These sketches work with `examples/pc_monitor_simple.py`:
- `examples/PC_CPU_Bar_LCD`: CPU only, with a full-width bar
- `examples/PC_CPU_RAM_Bar_LCD`: CPU and RAM with bars (`C` / `R` labels)
- `examples/PC_Monitor_LCD`: CPU, RAM and disk as numbers (16x2), or with bars (20x4)
