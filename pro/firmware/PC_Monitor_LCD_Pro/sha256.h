// Small SHA-256 (FIPS 180-4) for AVR. Constants live in flash to save RAM.
#pragma once
#include <stdint.h>
#include <stddef.h>

struct Sha256 {
  uint32_t h[8];
  uint8_t buf[64];
  uint32_t bits_lo, bits_hi;
  uint8_t len;
};

void sha256_init(Sha256 *s);
void sha256_update(Sha256 *s, const uint8_t *data, size_t n);
void sha256_final(Sha256 *s, uint8_t out[32]);
