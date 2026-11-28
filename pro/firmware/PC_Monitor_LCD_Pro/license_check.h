#pragma once
#include <stdint.h>

// Verifies an ECDSA (secp192r1, SHA-256) signature over "PCML" + id(8) + name.
// pub = 48 bytes (x || y), sig = 48 bytes (r || s), all big-endian.
bool license_verify(const uint8_t pub[48], const uint8_t id[8],
                    const char *name, uint8_t nameLen, const uint8_t sig[48]);

// SHA-256 helper used for the Device ID.
void license_hash(const uint8_t *data, uint8_t n, uint8_t out[32]);
