/*
  PC Monitor LCD v1.1 - receiver for pc_monitor_gui.py / PC-Monitor-LCD.exe
  One sketch for 16x2, 20x2 and 20x4 I2C LCDs: the PC tells it the size,
  and the I2C address (0x27 or 0x3F) is found automatically. No edits needed.

  Serial (115200 baud), one command per line:
      0:<text>\n ... 3:<text>\n  -> write <text> on LCD line 0..3 (padded)
      S:<cols>,<rows>\n            -> LCD size, e.g. S:20,4 (saved in EEPROM)
      B:1\n / B:0\n                -> backlight on / off
  Bytes 1..5 in <text> = bar segments, 6 = down arrow, 7 = up arrow,
  0xDF = degree sign.

  Wiring (Uno/Nano): GND->GND, VCC->5V, SDA->A4, SCL->A5
  Library: "LiquidCrystal I2C" by Frank de Brabander
*/

#include <Wire.h>
#include <EEPROM.h>
#include <LiquidCrystal_I2C.h>

#define TIMEOUT_MS 4000          // show "waiting" if the PC stops sending
#define EE_MAGIC   0xA7          // marks a valid saved size in EEPROM

LiquidCrystal_I2C *lcd = nullptr;
uint8_t cols = 16, rows = 2;     // active size (sent by the PC)

char buf[48];
uint8_t len = 0;
unsigned long lastData = 0;
bool haveData = false;
bool waitingShown = false;

uint8_t findLcdAddress() {
  const uint8_t tryFirst[] = {0x27, 0x3F};
  for (uint8_t a : tryFirst) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) return a;
  }
  for (uint8_t a = 0x20; a <= 0x3F; a++) {   // any other PCF8574 / PCF8574A address
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) return a;
  }
  return 0x27;
}

void makeChars() {
  byte p[8];
  for (uint8_t n = 1; n <= 5; n++) {             // bar segments
    byte row = 0;
    for (uint8_t c = 0; c < n; c++) row |= (0x10 >> c);
    for (uint8_t r = 0; r < 8; r++) p[r] = row;
    lcd->createChar(n, p);
  }
  byte down[8] = {0x04, 0x04, 0x04, 0x04, 0x15, 0x0E, 0x04, 0x00};
  byte up[8]   = {0x04, 0x0E, 0x15, 0x04, 0x04, 0x04, 0x04, 0x00};
  lcd->createChar(6, down);
  lcd->createChar(7, up);
}

void writeRow(uint8_t row, const char *s, uint8_t n) {
  lcd->setCursor(0, row);
  uint8_t c = 0;
  for (uint8_t i = 0; i < n && c < cols; i++, c++) lcd->write((uint8_t)s[i]);
  for (; c < cols; c++) lcd->write(' ');
}

void showWaiting() {
  lcd->clear();
  uint8_t top = rows >= 4 ? 1 : 0;
  lcd->setCursor((cols - 10) / 2, top);
  lcd->print(F("PC MONITOR"));
  lcd->setCursor((cols - 14) / 2, top + 1);
  lcd->print(F("Waiting for PC"));
  waitingShown = true;
}

void setSize(uint8_t c, uint8_t r) {
  if (!((c == 16 || c == 20) && (r == 2 || r == 4))) return;
  if (c == cols && r == rows) return;
  cols = c; rows = r;
  EEPROM.update(0, EE_MAGIC);
  EEPROM.update(1, cols);
  EEPROM.update(2, rows);
  lcd->clear();
  if (!haveData) showWaiting();
}

void handleLine() {
  if (len < 2 || buf[1] != ':') return;
  char cmd = buf[0];
  buf[len] = '\0';

  if (cmd == 'B') {
    if (len >= 3 && buf[2] == '0') lcd->noBacklight(); else lcd->backlight();
    return;
  }
  if (cmd == 'S') {
    int c = 0, r = 0;
    if (sscanf(buf + 2, "%d,%d", &c, &r) == 2) setSize(c, r);
    return;
  }
  if (cmd >= '0' && cmd <= '3') {
    uint8_t row = cmd - '0';
    if (row >= rows) return;
    if (waitingShown) { lcd->clear(); waitingShown = false; }
    writeRow(row, buf + 2, len - 2);
    lastData = millis();
    haveData = true;
  }
}

void setup() {
  Serial.begin(115200);
  Wire.begin();

  if (EEPROM.read(0) == EE_MAGIC) {
    uint8_t c = EEPROM.read(1), r = EEPROM.read(2);
    if ((c == 16 || c == 20) && (r == 2 || r == 4)) { cols = c; rows = r; }
  }

  // driver is set up as 20x4; this also works for 16x2 (the PC limits what it sends)
  lcd = new LiquidCrystal_I2C(findLcdAddress(), 20, 4);
  lcd->init();
  lcd->backlight();
  makeChars();
  showWaiting();
}

void loop() {
  while (Serial.available()) {
    uint8_t ch = Serial.read();
    if (ch == '\n') {
      handleLine();
      len = 0;
    } else if (ch != '\r' && len < sizeof(buf) - 1) {
      buf[len++] = ch;
    }
  }

  if (haveData && !waitingShown && millis() - lastData > TIMEOUT_MS) {
    haveData = false;
    showWaiting();
  }
}
