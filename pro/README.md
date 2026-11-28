# PC Monitor LCD **Pro** (licensed version)

Same display features as the free version, with two-stage activation tied to each Arduino.

| Part | Who has it | What it does |
|---|---|---|
| `PC-Monitor-LCD-Pro.exe` (dashboard) | customer | Shows the Arduino's **Device ID**, activates it, programs the Arduino and drives the LCD |
| `PCM-License-Generator.exe` | **only you** | Turns a Device ID + customer name into a license key |
| `private_key.pem` | **only you** | Your signing key. Made by the generator, never shared |
| `public_key.txt` | built into the dashboard and firmware | Checks licenses. Safe to share |

## How activation works
1. The customer connects the Arduino and clicks **Install firmware**. The dashboard uploads the Pro firmware itself, using a built-in avrdude.
2. The LCD and dashboard show `NOT ACTIVATED` and a **Device ID**, for example `7F3A-91C2-04BE-55D1`. The customer sends you that ID.
3. You enter the ID and the customer's name in the **License Generator**. It gives you a license key `PCML-…`, which you send back.
4. The customer clicks **Activate…** and pastes the key. The dashboard checks it, writes it **into the firmware**, and uploads it again.
   - **Stage 1, Arduino:** at every boot the firmware checks the signature with the public key. Without a valid license for *this* chip, it shows only `NOT ACTIVATED` and ignores display data.
   - **Stage 2, PC:** the dashboard checks the same signature and that the connected Arduino reports the same ID as activated. Only then does it send data.

The license is permanent and shows `Licensed to: <name>` on the LCD at startup and in the dashboard.

### Device ID
The ID is SHA-256 of the ATmega328P's factory serial bytes (lot, wafer and position on the wafer). Some clone chips don't have those bytes. On those, the firmware creates a random value once and keeps it in EEPROM, so the ID survives firmware updates. Burning a bootloader or doing a full chip erase would create a new ID.

### Security notes
- Signatures use ECDSA on the secp192r1 curve with SHA-256. Licenses can't be forged without `private_key.pem`, and no secret key is inside the dashboard or the firmware.
- The chips aren't locked, as you chose for now. Someone with the skills could read out the firmware and patch out the check. Locking the chips needs a USBasp programmer and lock bits, which can be added later.
- Keep this repo **private**, because customers should never get the source code.

## Build (GitHub Actions)
Every push to `pro/` runs **Build Pro (licensed) version**, which:
1. compiles the firmware with arduino-cli and micro-ecc, using `pro/public_key.txt`
2. bundles the firmware and avrdude into `PC-Monitor-LCD-Pro.exe`
3. builds `PCM-License-Generator.exe`

If `pro/public_key.txt` is missing, the build uses a throw-away **TEST** key and marks its artifacts `-TEST-KEY`. Use those only for testing.

## First-time setup (do once)
1. Run `PCM-License-Generator.exe` and click **Create key pair**. Back up `private_key.pem`.
2. Click **Copy** next to the public key, then save it as `pro/public_key.txt` in this repo.
3. Run `python pro/tools/make_pubkey_h.py` so the Arduino IDE can also compile the sketch.
4. Commit and push. The next build is the real one.

Never commit `private_key.pem`. The `.gitignore` already excludes it.

## Supported boards
- **Uno / Nano** (ATmega328P): SDA→A4, SCL→A5
- **Mega 2560** (ATmega2560): SDA→20, SCL→21

With **Board** set to Auto, the dashboard tries Uno/Nano, then old-bootloader Nano, then Mega. Once the Pro firmware is on the board, it reports its type, so updates go straight to the right setting. You can also pick the board yourself.

## Arduino libraries (to compile in the Arduino IDE)
- **LiquidCrystal I2C** by Frank de Brabander
- **micro-ecc** by Kenneth MacKay
