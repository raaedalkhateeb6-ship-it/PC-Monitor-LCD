/*
  PC CPU Monitor - Arduino + 16x2 I2C LCD
  Line 1: "CPU Usage    45%"
  Line 2: full-width bar graph (16 cells x 5 pixels = 80 steps)

  Works with the same pc_monitor.py (it reads only the first value = CPU %).
  Serial: 115200 baud, lines like "45,62,71,103,160\n" (or just "45\n")

  Wiring (Uno/Nano): GND->GND, VCC->5V, SDA->A4, SCL->A5
  Library: "LiquidCrystal I2C" by Frank de Brabander
*/

#include <Wire.h>
#include <LiquidCrystal_I2C.h>

#define LCD_ADDR   0x27      // or 0x3F
#define LCD_COLS   16
#define TIMEOUT_MS 3000

LiquidCrystal_I2C lcd(LCD_ADDR, LCD_COLS, 2);

char buf[40];
uint8_t idx = 0;
int cpu = 0;
unsigned long lastData = 0;
bool haveData = false;
bool waitingShown = false;

// custom chars 1..5 = 1..5 pixel columns filled (5 = full block)
void makeBarChars() {
  byte pattern[8];
  for (uint8_t n = 1; n <= 5; n++) {
    byte row = 0;
    for (uint8_t c = 0; c < n; c++) row |= (0x10 >> c);
    for (uint8_t r = 0; r < 8; r++) pattern[r] = row;
    lcd.createChar(n, pattern);
  }
}

void printLine(uint8_t row, const char *s) {
  lcd.setCursor(0, row);
  uint8_t i = 0;
  for (; s[i] && i < LCD_COLS; i++) lcd.write(s[i]);
  for (; i < LCD_COLS; i++) lcd.write(' ');
}

void drawBar(uint8_t row, int pct) {
  pct = constrain(pct, 0, 100);
  int units = (long)LCD_COLS * 5 * pct / 100;
  lcd.setCursor(0, row);
  for (uint8_t i = 0; i < LCD_COLS; i++) {
    int u = units - i * 5;
    if (u >= 5)     lcd.write((uint8_t)5);
    else if (u > 0) lcd.write((uint8_t)u);
    else            lcd.write(' ');
  }
}

void showWaiting() {
  printLine(0, "  CPU MONITOR");
  printLine(1, " Waiting for PC");
  waitingShown = true;
}

void showCpu() {
  waitingShown = false;
  char s[17];
  snprintf(s, sizeof(s), "CPU Usage   %3d%%", constrain(cpu, 0, 100));
  printLine(0, s);
  drawBar(1, cpu);
}

void setup() {
  Serial.begin(115200);
  lcd.init();
  lcd.backlight();
  makeBarChars();
  lcd.clear();
  showWaiting();
}

void loop() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') {
      buf[idx] = '\0';
      int v;
      if (sscanf(buf, "%d", &v) == 1) {   // first number = CPU %
        cpu = v;
        lastData = millis();
        haveData = true;
        showCpu();
      }
      idx = 0;
    } else if (ch != '\r' && idx < sizeof(buf) - 1) {
      buf[idx++] = ch;
    }
  }

  if (haveData && !waitingShown && millis() - lastData > TIMEOUT_MS) {
    showWaiting();
  }
}
