"""
PC Monitor LCD Pro - licensing core (shared by the dashboard and the License Generator).

Scheme
------
* Device ID  : 8 bytes made by the Arduino from the ATmega328P's factory serial bytes
               (or a random value kept in EEPROM on clones). Shown as 16 hex digits.
* License    : ECDSA signature (curve secp192r1 / NIST P-192, SHA-256) over
               b"PCML" + device_id + customer_name, made with the PRIVATE key that
               only the License Generator has.
* Stage 1    : the dashboard writes the license into a slot inside the firmware and
               uploads it; the Arduino verifies the signature with the PUBLIC key
               compiled into the firmware and refuses to run without it.
* Stage 2    : the dashboard verifies the same signature with the public key and also
               checks that the connected Arduino reports the same ID and "licensed".
"""
import base64
import hashlib
import re

from ecdsa import NIST192p, SigningKey, VerifyingKey, BadSignatureError
from ecdsa.util import sigdecode_string, sigencode_string

CURVE = NIST192p
MAGIC = b"PCML"
KEY_PREFIX = "PCML-"
FORMAT_VERSION = 1
NAME_MAX = 20                       # fits one line of a 20x4 LCD
SIG_LEN = 48                        # r || s, 24 bytes each
SLOT_MARKER = b"PCMLSLOT"
SLOT_VALID = 0xA5
# slot layout after the marker: valid(1) id(8) name_len(1) name(20) sig(48)
SLOT_DATA_LEN = 1 + 8 + 1 + NAME_MAX + SIG_LEN


class LicenseError(Exception):
    pass


# ---------------------------------------------------------------- device ID
def parse_device_id(text):
    """'7F3A-91C2-04BE-55D1' / '7f3a91c204be55d1' -> 8 bytes."""
    h = re.sub(r"[^0-9A-Fa-f]", "", text or "")
    if len(h) != 16:
        raise LicenseError("Device ID must be 16 hex digits (e.g. 7F3A-91C2-04BE-55D1)")
    return bytes.fromhex(h)


def format_device_id(dev_id):
    h = dev_id.hex().upper()
    return "-".join(h[i:i + 4] for i in range(0, 16, 4))


def clean_name(name):
    name = (name or "").strip()
    if not name:
        raise LicenseError("Customer name is empty")
    try:
        raw = name.encode("ascii")
    except UnicodeEncodeError:
        raise LicenseError("Customer name must use English letters/numbers (the LCD can't show other scripts)")
    if any(b < 32 or b > 126 for b in raw):
        raise LicenseError("Customer name has characters the LCD can't show")
    if len(raw) > NAME_MAX:
        raise LicenseError(f"Customer name is too long (max {NAME_MAX} characters)")
    return name


# ---------------------------------------------------------------- keys
def new_private_key():
    return SigningKey.generate(curve=CURVE, hashfunc=hashlib.sha256)


def load_private_key(pem_text):
    return SigningKey.from_pem(pem_text, hashfunc=hashlib.sha256)


def public_key_hex(sk):
    return sk.get_verifying_key().to_string().hex().upper()   # 96 hex = x || y


def load_public_key(hex_text):
    raw = bytes.fromhex(re.sub(r"\s", "", hex_text))
    if len(raw) != 48:
        raise LicenseError("Public key must be 96 hex digits")
    return VerifyingKey.from_string(raw, curve=CURVE, hashfunc=hashlib.sha256)


# ---------------------------------------------------------------- licenses
def _digest(dev_id, name):
    return hashlib.sha256(MAGIC + dev_id + name.encode("ascii")).digest()


def make_license(sk, dev_id, name):
    name = clean_name(name)
    sig = sk.sign_digest_deterministic(_digest(dev_id, name), hashfunc=hashlib.sha256,
                                       sigencode=sigencode_string, allow_truncate=True)
    payload = bytes([FORMAT_VERSION]) + dev_id + bytes([len(name)]) + name.encode("ascii") + sig
    b32 = base64.b32encode(payload).decode().rstrip("=")
    return KEY_PREFIX + "-".join(b32[i:i + 5] for i in range(0, len(b32), 5))


def decode_license(key_text):
    """-> dict(id=bytes, name=str, sig=bytes). Raises LicenseError."""
    t = re.sub(r"[\s\-]", "", (key_text or "").upper())
    if t.startswith("PCML"):
        t = t[4:]
    if not t:
        raise LicenseError("License key is empty")
    try:
        raw = base64.b32decode(t + "=" * (-len(t) % 8))
    except Exception:
        raise LicenseError("License key is not valid (typing mistake?)")
    if len(raw) < 1 + 8 + 1 + 1 + SIG_LEN or raw[0] != FORMAT_VERSION:
        raise LicenseError("License key is not valid")
    dev_id, n = raw[1:9], raw[9]
    if n < 1 or n > NAME_MAX or len(raw) != 10 + n + SIG_LEN:
        raise LicenseError("License key is not valid")
    try:
        name = raw[10:10 + n].decode("ascii")
    except UnicodeDecodeError:
        raise LicenseError("License key is not valid")
    return {"id": dev_id, "name": name, "sig": raw[10 + n:]}


def verify_license(vk, lic):
    try:
        return vk.verify_digest(lic["sig"], _digest(lic["id"], lic["name"]),
                                sigdecode=sigdecode_string, allow_truncate=True)
    except BadSignatureError:
        return False


# ---------------------------------------------------------------- firmware patching
def slot_bytes(lic=None):
    """Bytes to write after SLOT_MARKER. None -> empty (not activated) slot."""
    if lic is None:
        return bytes([0xFF]) + bytes(SLOT_DATA_LEN - 1)
    name = lic["name"].encode("ascii")
    return (bytes([SLOT_VALID]) + lic["id"] + bytes([len(name)]) +
            name.ljust(NAME_MAX, b"\0") + lic["sig"])


def patch_hex(hex_text, data):
    """Write 'data' right after SLOT_MARKER inside an Intel HEX image. Returns new hex text."""
    records = []
    image = {}
    base = 0
    for line in hex_text.splitlines():
        line = line.strip()
        if not line:
            continue
        if not line.startswith(":"):
            raise LicenseError("Firmware file is not Intel HEX")
        raw = bytes.fromhex(line[1:])
        n, addr, rtype = raw[0], (raw[1] << 8) | raw[2], raw[3]
        if (sum(raw) & 0xFF) != 0:
            raise LicenseError("Firmware file is damaged (checksum)")
        rec = {"n": n, "addr": addr, "type": rtype, "data": bytearray(raw[4:4 + n]), "base": base}
        if rtype == 0:
            for i, b in enumerate(rec["data"]):
                image[base + addr + i] = b
        elif rtype == 2:
            base = int.from_bytes(raw[4:6], "big") << 4
        elif rtype == 4:
            base = int.from_bytes(raw[4:6], "big") << 16
        records.append(rec)

    if not image:
        raise LicenseError("Firmware file is empty")
    lo, hi = min(image), max(image)
    flat = bytes(image.get(a, 0xFF) for a in range(lo, hi + 1))
    pos = flat.find(SLOT_MARKER)
    if pos < 0 or flat.find(SLOT_MARKER, pos + 1) >= 0:
        raise LicenseError("License slot not found in firmware")
    start = lo + pos + len(SLOT_MARKER)
    for i, b in enumerate(data):
        image[start + i] = b

    out = []
    for r in records:
        if r["type"] == 0:
            a0 = r["base"] + r["addr"]
            r["data"] = bytearray(image[a0 + i] for i in range(r["n"]))
        body = bytes([r["n"], r["addr"] >> 8, r["addr"] & 0xFF, r["type"]]) + bytes(r["data"])
        out.append(":" + (body + bytes([(-sum(body)) & 0xFF])).hex().upper())
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- Arduino status line
def parse_status(line):
    """'PCM:ID=7F3A91C204BE55D1;LIC=1;NAME=Ali;FW=2.0' -> dict or None."""
    if not line.startswith("PCM:"):
        return None
    out = {}
    for part in line[4:].split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().upper()] = v.strip()
    try:
        out["id_bytes"] = parse_device_id(out.get("ID", ""))
    except LicenseError:
        return None
    out["licensed"] = out.get("LIC") == "1"
    return out
