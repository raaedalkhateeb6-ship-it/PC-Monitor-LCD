#include "license_check.h"
#include "sha256.h"
#include <uECC.h>

bool license_verify(const uint8_t pub[48], const uint8_t id[8],
                    const char *name, uint8_t nameLen, const uint8_t sig[48]) {
  Sha256 s;
  uint8_t digest[32];
  sha256_init(&s);
  sha256_update(&s, (const uint8_t *)"PCML", 4);
  sha256_update(&s, id, 8);
  sha256_update(&s, (const uint8_t *)name, nameLen);
  sha256_final(&s, digest);
  return uECC_verify(pub, digest, sizeof(digest), sig, uECC_secp192r1()) == 1;
}

void license_hash(const uint8_t *data, uint8_t n, uint8_t out[32]) {
  Sha256 s;
  sha256_init(&s);
  sha256_update(&s, data, n);
  sha256_final(&s, out);
}
