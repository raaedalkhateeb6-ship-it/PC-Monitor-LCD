/*
  PC Monitor LCD - receiver for pc_monitor_gui.py
  The PC decides what each line shows; the Arduino just draws it.

  Serial (115200 baud), one command per line:
      0:<text>\n     -> write <text> on LCD line 0 (padded with spaces)
      1:<text>\n     -> line 1  (2: and 3: for 20x4)
      B:1\n / B:0\n  -> backlight on / off
  Bytes 1..5 in <text> = bar segments (1..5 pixel columns filled).
  Byte 0xDF = degree sign on standard HD44780 LCDs.

  Wiring (Uno/Nano): GND->GND, VCC->5V, SDA->A4, SCL->A5
  Library: "LiquidCrystal I2C" by Frank de Brabander

  Set LCD_COLS / LCD_ROWS to your LCD and pick the same size in the GUI.
*/

#include <Wire.h>
#include <LiquidCrystal_I2C.h>

#define LCD_ADDR   0x27      // or 0x3F
#define LCD_COLS   16        // 16 or 20
#define LCD_ROWS   2         // 2 or 4
#define TIMEOUT_MS 4000      // show "waiting" if the PC stops sending

LiquidCrystal_I2C lcd(LCD_ADDR, LCD_COLS, LCD_ROWS);

char buf[40];
uint8_t len = 0;
unsigned long lastData = 0;
bool haveData = false;
bool waitingShown = false;

void makeBarChars() {
  byte pattern[8];
  for (uint8_t n = 1; n <= 5; n++) {
    byte row = 0;
    for (uint8_t c = 0; c < n; c++) row |= (0x10 >> c);
    for (uint8_t r = 0; r < 8; r++) pattern[r] = row;
    lcd.createChar(n, pattern);
  }
}

void writeRow(uint8_t row, const char *s, uint8_t n) {
  lcd.setCursor(0, row);
  uint8_t c = 0;
  for (uint8_t i = 0; i < n && c < LCD_COLS; i++, c++) lcd.write((uint8_t)s[i]);
  for (; c < LCD_COLS; c++) lcd.write(' ');
}

void showWaiting() {
  lcd.clear();
  lcd.setCursor((LCD_COLS - 10) / 2, 0);
  lcd.print(F("PC MONITOR"));
  lcd.setCursor((LCD_COLS - 14) / 2, 1);
  lcd.print(F("Waiting for PC"));
  waitingShown = true;
}

void handleLine() {
  if (len < 2 || buf[1] != ':') return;
  char cmd = buf[0];

  if (cmd == 'B') {
    if (len >= 3 && buf[2] == '0') lcd.noBacklight(); else lcd.backlight();
    return;
  }
  if (cmd >= '0' && cmd < '0' + LCD_ROWS) {
    if (waitingShown) { lcd.clear(); waitingShown = false; }
    writeRow(cmd - '0', buf + 2, len - 2);
    lastData = millis();
    haveData = true;
  }
}

void setup() {
  Serial.begin(115200);
  lcd.init();
  lcd.backlight();
  makeBarChars();
  showWaiting();
}

void loop() {
  while (Serial.available()) {
    uint8_t ch = Serial.read();
    if (ch == '\n') {
      handleLine();
      len = 0;
    } else if (ch != '\r' && len < sizeof(buf)) {
      buf[len++] = ch;
    }
  }

  if (haveData && !waitingShown && millis() - lastData > TIMEOUT_MS) {
    showWaiting();
  }
}
