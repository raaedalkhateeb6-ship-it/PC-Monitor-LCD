/*
  PC Monitor LCD Pro - licensed firmware (v2.0)
  Works with PC-Monitor-LCD-Pro.exe. Same display protocol as v1.1, plus licensing.

  Licensing (stage 1, on the Arduino):
    - Device ID = SHA-256 of the ATmega328P factory serial bytes (or, on clones without
      them, of a random value created once and kept in EEPROM). Shown as 16 hex digits.
    - The dashboard writes the license into LIC_SLOT below and uploads the firmware.
    - At boot the Arduino checks the license signature with the public key in pubkey.h.
      Without a valid license for THIS chip it only shows "NOT ACTIVATED" and its ID.

  Serial (115200 baud), one command per line:
      I?                    -> reply "PCM:ID=<16 hex>;LIC=0|1;NAME=<name>;FW=2.0;BRD=UNO|MEGA"
      0:<text> .. 3:<text>  -> LCD line 0..3            (only when licensed)
      S:<cols>,<rows>       -> LCD size, e.g. S:20,4    (saved in EEPROM)
      B:1 / B:0             -> backlight on / off

  Libraries: "LiquidCrystal I2C" (Frank de Brabander), "micro-ecc" (Kenneth MacKay)
  Boards: Uno, Nano (ATmega328P) and Mega 2560 (ATmega2560)
  Wiring: GND->GND, VCC->5V, SDA->A4 / SCL->A5 (Uno, Nano)  or  SDA->20 / SCL->21 (Mega)
*/

#include <Wire.h>
#include <EEPROM.h>
#include <avr/boot.h>
#include <avr/pgmspace.h>
#include <LiquidCrystal_I2C.h>
#include "license_check.h"
#include "pubkey.h"

#define FW_VERSION  "2.0"
#if defined(__AVR_ATmega2560__)
#define BOARD_NAME "MEGA"
#else
#define BOARD_NAME "UNO"
#endif
#define TIMEOUT_MS  4000
#define EE_SIZE_MAGIC 0xA7       // EEPROM 0..2  : LCD size
#define EE_ID_MAGIC   0x5A       // EEPROM 16..24: random ID for chips without a serial
#define EE_ID_ADDR    16

// ---- license slot: filled in by the dashboard before upload (do not change) ----
// marker(8) valid(1) id(8) nameLen(1) name(20) sig(48)
#define SLOT_LEN 86
const uint8_t LIC_SLOT[SLOT_LEN] PROGMEM __attribute__((used)) =
    {'P', 'C', 'M', 'L', 'S', 'L', 'O', 'T', 0xFF};

LiquidCrystal_I2C *lcd = nullptr;
uint8_t cols = 16, rows = 2;
uint8_t devId[8];
bool licensed = false;
char licName[21] = "";

char buf[48];
uint8_t len = 0;
unsigned long lastData = 0;
bool haveData = false;
bool waitingShown = false;

// ------------------------------------------------------------ device ID
void makeRandom(uint8_t out[8]) {
  uint8_t pool[64];
  for (uint8_t i = 0; i < 64; i++) {
    uint16_t a = analogRead(A0 + (i & 3));
    pool[i] = (uint8_t)(a ^ (a >> 8) ^ micros() ^ (micros() >> 8));
    delayMicroseconds(37 + (a & 31));
  }
  uint8_t h[32];
  license_hash(pool, sizeof(pool), h);
  memcpy(out, h, 8);
}

void computeDeviceId() {
  uint8_t src[12];
  bool usable = false;
  src[0] = 'I'; src[1] = 'D';
  for (uint8_t i = 0; i < 10; i++) {
    src[2 + i] = boot_signature_byte_get(0x0E + i);   // factory serial (lot, wafer, x, y)
    if (src[2 + i] != src[2]) usable = true;           // all bytes equal -> no real serial
  }
  if (!usable) {
    if (EEPROM.read(EE_ID_ADDR) != EE_ID_MAGIC) {
      uint8_t r[8];
      makeRandom(r);
      for (uint8_t i = 0; i < 8; i++) EEPROM.update(EE_ID_ADDR + 1 + i, r[i]);
      EEPROM.update(EE_ID_ADDR, EE_ID_MAGIC);
    }
    for (uint8_t i = 0; i < 8; i++) src[2 + i] = EEPROM.read(EE_ID_ADDR + 1 + i);
    src[10] = 'R'; src[11] = 'N';
  }
  uint8_t h[32];
  license_hash(src, sizeof(src), h);
  memcpy(devId, h, 8);
}

void printId(Print &p, bool dashes) {
  for (uint8_t i = 0; i < 8; i++) {
    if (dashes && i && !(i & 1)) p.print('-');
    if (devId[i] < 16) p.print('0');
    p.print(devId[i], HEX);
  }
}

// ------------------------------------------------------------ license
void checkLicense() {
  uint8_t slot[SLOT_LEN];
  memcpy_P(slot, LIC_SLOT, SLOT_LEN);
  const uint8_t *id = slot + 9, *sig = slot + 38;
  uint8_t nameLen = slot[17];
  licensed = false;
  if (slot[8] != 0xA5 || nameLen < 1 || nameLen > 20) return;
  if (memcmp(id, devId, 8) != 0) return;              // license is for another Arduino
  uint8_t pub[48];
  memcpy_P(pub, PUBKEY, 48);
  if (!license_verify(pub, id, (const char *)slot + 18, nameLen, sig)) return;
  memcpy(licName, slot + 18, nameLen);
  licName[nameLen] = '\0';
  licensed = true;
}

void sendStatus() {
  Serial.print(F("PCM:ID="));
  printId(Serial, false);
  Serial.print(F(";LIC="));
  Serial.print(licensed ? 1 : 0);
  Serial.print(F(";NAME="));
  Serial.print(licensed ? licName : "");
  Serial.print(F(";FW=" FW_VERSION ";BRD=" BOARD_NAME "\n"));
}

// ------------------------------------------------------------ LCD
void makeChars() {
  byte p[8];
  for (uint8_t n = 1; n <= 5; n++) {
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

void centerText(uint8_t row, const char *s) {
  uint8_t n = strlen(s);
  lcd->setCursor(n < cols ? (cols - n) / 2 : 0, row);
  lcd->print(s);
}

uint8_t findLcdAddress() {
  const uint8_t tryFirst[] = {0x27, 0x3F};
  for (uint8_t a : tryFirst) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) return a;
  }
  for (uint8_t a = 0x20; a <= 0x3F; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) return a;
  }
  return 0x27;
}

void showNotActivated() {
  lcd->clear();
  centerText(0, "NOT ACTIVATED");
  lcd->setCursor(0, 1);
  if (cols >= 20) { lcd->print(F("ID ")); printId(*lcd, false); }
  else printId(*lcd, false);
  if (rows >= 4) {
    centerText(2, "Open the dashboard");
    centerText(3, "to activate");
  }
  waitingShown = true;
}

void showWaiting() {
  if (!licensed) { showNotActivated(); return; }
  lcd->clear();
  uint8_t top = rows >= 4 ? 1 : 0;
  centerText(top, "PC MONITOR PRO");
  centerText(top + 1, "Waiting for PC");
  waitingShown = true;
}

void writeRow(uint8_t row, const char *s, uint8_t n) {
  lcd->setCursor(0, row);
  uint8_t c = 0;
  for (uint8_t i = 0; i < n && c < cols; i++, c++) lcd->write((uint8_t)s[i]);
  for (; c < cols; c++) lcd->write(' ');
}

void setSize(uint8_t c, uint8_t r) {
  if (!((c == 16 || c == 20) && (r == 2 || r == 4))) return;
  if (c == cols && r == rows) return;
  cols = c; rows = r;
  EEPROM.update(0, EE_SIZE_MAGIC);
  EEPROM.update(1, cols);
  EEPROM.update(2, rows);
  if (!licensed || !haveData) showWaiting(); else lcd->clear();
}

// ------------------------------------------------------------ serial commands
void handleLine() {
  buf[len] = '\0';
  if (len >= 2 && buf[0] == 'I' && buf[1] == '?') { sendStatus(); return; }
  if (len < 2 || buf[1] != ':') return;
  char cmd = buf[0];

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
    if (!licensed) return;                       // stage 1: no license -> no display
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

  if (EEPROM.read(0) == EE_SIZE_MAGIC) {
    uint8_t c = EEPROM.read(1), r = EEPROM.read(2);
    if ((c == 16 || c == 20) && (r == 2 || r == 4)) { cols = c; rows = r; }
  }

  lcd = new LiquidCrystal_I2C(findLcdAddress(), 20, 4);
  lcd->init();
  lcd->backlight();
  makeChars();
  lcd->clear();
  centerText(0, "PC MONITOR PRO");
  centerText(1, "Checking license");

  computeDeviceId();
  checkLicense();
  sendStatus();

  if (licensed) {
    lcd->clear();
    centerText(0, "Licensed to:");
    centerText(1, licName);
    delay(1500);
  }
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

  if (licensed && haveData && !waitingShown && millis() - lastData > TIMEOUT_MS) {
    haveData = false;
    showWaiting();
  }
}
