/*
  PC Monitor - Arduino + I2C character LCD (16x2 or 20x4, PCF8574 backpack)
  Shows CPU, RAM and Disk usage sent from the PC over USB serial.

  Serial protocol (115200 baud), one line per update (sent by pc_monitor.py):
      cpu,ram,disk,ramUsed10,ramTotal10\n
  Example:  "37,64,71,103,160\n"   (RAM in tenths of a GB)

  Wiring (Uno / Nano):
      LCD GND -> GND     LCD VCC -> 5V
      LCD SDA -> A4      LCD SCL -> A5
  (Mega: SDA=20, SCL=21 | Leonardo/Pro Micro: SDA=2, SCL=3)

  Library (Library Manager): "LiquidCrystal I2C" by Frank de Brabander

  Blank screen with the backlight on? Turn the blue contrast pot on the back.
  Nothing at all? Change LCD_ADDR to 0x3F.
*/

#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ---- settings ----
#define LCD_ADDR   0x27      // most common; some modules use 0x3F
#define LCD_COLS   16        // 16 for 16x2, 20 for 20x4
#define LCD_ROWS   2         // 2 for 16x2,  4 for 20x4
#define TIMEOUT_MS 3000      // show "waiting" if no data for 3 s
// ------------------

LiquidCrystal_I2C lcd(LCD_ADDR, LCD_COLS, LCD_ROWS);

char buf[40];
uint8_t idx = 0;
int cpu = 0, ram = 0, disk = 0, ramUsed10 = 0, ramTotal10 = 0;
unsigned long lastData = 0;
bool haveData = false;
bool waitingShown = false;

// custom chars: 1..4 columns filled (5 columns = built-in full block 0xFF)
byte partial[4][8];

void makeBarChars() {
  for (uint8_t n = 1; n <= 4; n++) {
    byte row = 0;
    for (uint8_t c = 0; c < n; c++) row |= (0x10 >> c);
    for (uint8_t r = 0; r < 8; r++) partial[n - 1][r] = row;
    lcd.createChar(n, partial[n - 1]);
  }
}

// draw a bar of 'cells' characters at (col,row) for 0..100 %
void drawBar(uint8_t col, uint8_t row, uint8_t cells, int pct) {
  pct = constrain(pct, 0, 100);
  int units = (long)cells * 5 * pct / 100;   // 5 pixel-columns per cell
  lcd.setCursor(col, row);
  for (uint8_t i = 0; i < cells; i++) {
    int u = units - i * 5;
    if (u >= 5)      lcd.write(0xFF);
    else if (u > 0)  lcd.write((uint8_t)u);
    else             lcd.write(' ');
  }
}

void printLine(uint8_t row, const char *s) {
  // pad with spaces so old characters are overwritten (no flicker from clear())
  lcd.setCursor(0, row);
  uint8_t i = 0;
  for (; s[i] && i < LCD_COLS; i++) lcd.write(s[i]);
  for (; i < LCD_COLS; i++) lcd.write(' ');
}

void showWaiting() {
  lcd.clear();
  lcd.setCursor((LCD_COLS - 10) / 2, 0);
  lcd.print(F("PC MONITOR"));
  lcd.setCursor((LCD_COLS - 14) / 2, 1);
  lcd.print(F("Waiting for PC"));
  waitingShown = true;
}

void showStats() {
  if (waitingShown) { lcd.clear(); waitingShown = false; }
  char s[24];
  int usedInt = ramUsed10 / 10, usedDec = ramUsed10 % 10;
  int totalGB = (ramTotal10 + 5) / 10;

#if LCD_ROWS >= 4
  // 20x4:  "CPU  45% |||||||    "  + RAM GB on line 4
  const uint8_t barCol = 9, barCells = LCD_COLS - barCol;
  const char *labels[3] = {"CPU", "RAM", "DSK"};
  int vals[3] = {cpu, ram, disk};
  for (uint8_t i = 0; i < 3; i++) {
    snprintf(s, sizeof(s), "%s %3d%% ", labels[i], vals[i]);
    lcd.setCursor(0, i);
    lcd.print(s);
    drawBar(barCol, i, barCells, vals[i]);
  }
  snprintf(s, sizeof(s), "RAM %d.%d / %d GB", usedInt, usedDec, totalGB);
  printLine(3, s);
#else
  // 16x2:  "CPU 45%  RAM 62%"
  //        "DSK 71%  8.3/16G"
  snprintf(s, sizeof(s), "CPU%3d%%  RAM%3d%%", cpu, ram);
  printLine(0, s);
  snprintf(s, sizeof(s), "DSK%3d%% %2d.%d/%dG", disk, usedInt, usedDec, totalGB);
  printLine(1, s);
#endif
}

void parseLine(char *s) {
  int a, b, c, d = 0, e = 0;
  int n = sscanf(s, "%d,%d,%d,%d,%d", &a, &b, &c, &d, &e);
  if (n >= 3) {
    cpu = a; ram = b; disk = c;
    if (n >= 5) { ramUsed10 = d; ramTotal10 = e; }
    lastData = millis();
    haveData = true;
    digitalWrite(LED_BUILTIN, !digitalRead(LED_BUILTIN));  // blink on each update
    showStats();
    Serial.print(F("OK "));            // debug echo back to the PC
    Serial.print(cpu); Serial.print(',');
    Serial.print(ram); Serial.print(',');
    Serial.println(disk);
  } else {
    Serial.print(F("BAD LINE: "));
    Serial.println(s);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(LED_BUILTIN, OUTPUT);
  lcd.init();
  lcd.backlight();
  makeBarChars();
  showWaiting();
  Serial.println(F("READY"));
}

void loop() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') {
      buf[idx] = '\0';
      parseLine(buf);
      idx = 0;
    } else if (ch != '\r' && idx < sizeof(buf) - 1) {
      buf[idx++] = ch;
    }
  }

  if (haveData && !waitingShown && millis() - lastData > TIMEOUT_MS) {
    showWaiting();
  }
}
