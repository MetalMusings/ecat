//
//    Unit tests of a setting's value from a HAL parameter (ecat_sdoparam.c):
//    the parameter's value as the setting's bytes, what does not fit
//    refused, and the file's bytes as the parameter's value.
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../ecat_sdoparam.h"

static int failures;

#define CHECK(cond)                                          \
  do {                                                       \
    if (!(cond)) {                                           \
      printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
      failures++;                                            \
    }                                                        \
  } while (0)

int main(void) {
  uint8_t b[8];

  // unsigned: up to the setting's top, not past it; out untouched on refusal
  memset(b, 0xee, sizeof b);
  CHECK(ecat_sdoparam_uint(2, 65535, b) == 0 && b[0] == 0xff && b[1] == 0xff && b[2] == 0xee);
  memset(b, 0xee, sizeof b);
  CHECK(ecat_sdoparam_uint(2, 70000, b) == -1 && b[0] == 0xee);
  CHECK(ecat_sdoparam_uint(1, 255, b) == 0 && b[0] == 255);
  CHECK(ecat_sdoparam_uint(1, 256, b) == -1);
  CHECK(ecat_sdoparam_uint(4, 0xffffffffULL, b) == 0 && b[3] == 0xff);
  CHECK(ecat_sdoparam_uint(4, 0x100000000ULL, b) == -1);
  CHECK(ecat_sdoparam_uint(8, ~0ULL, b) == 0 && b[7] == 0xff);
  CHECK(ecat_sdoparam_uint(2, 0x1234, b) == 0 && b[0] == 0x34 && b[1] == 0x12);  // little endian
  CHECK(ecat_sdoparam_uint(3, 1, b) == -1);

  // signed: both ends
  CHECK(ecat_sdoparam_sint(1, -128, b) == 0 && b[0] == 0x80);
  CHECK(ecat_sdoparam_sint(1, 127, b) == 0 && b[0] == 0x7f);
  CHECK(ecat_sdoparam_sint(1, 128, b) == -1);
  CHECK(ecat_sdoparam_sint(1, -129, b) == -1);
  CHECK(ecat_sdoparam_sint(2, -2, b) == 0 && b[0] == 0xfe && b[1] == 0xff);
  CHECK(ecat_sdoparam_sint(4, -2147483648LL, b) == 0 && b[3] == 0x80);
  CHECK(ecat_sdoparam_sint(4, 2147483648LL, b) == -1);
  CHECK(ecat_sdoparam_sint(8, -1, b) == 0 && b[7] == 0xff);

  // real: REAL and LREAL; not a number refused; too large for a REAL refused
  {
    float f;
    double d;
    CHECK(ecat_sdoparam_real(4, 1.5, b) == 0);
    memcpy(&f, b, 4);
    CHECK(f == 1.5f);
    CHECK(ecat_sdoparam_real(8, -2.25, b) == 0);
    memcpy(&d, b, 8);
    CHECK(d == -2.25);
    CHECK(ecat_sdoparam_real(4, NAN, b) == -1);
    CHECK(ecat_sdoparam_real(8, INFINITY, b) == -1);
    CHECK(ecat_sdoparam_real(4, 1e300, b) == -1);
    CHECK(ecat_sdoparam_real(2, 1.0, b) == -1);
  }

  // the file's bytes back as the parameter's value
  {
    const uint8_t u16[] = {0xc4, 0x09}, s16[] = {0xfe, 0xff}, s8[] = {0x80}, u32[] = {0xff, 0xff, 0xff, 0xff};
    float f = 1.5f;
    double d = -2.25;
    CHECK(ecat_sdoparam_get_uint(2, u16) == 2500);
    CHECK(ecat_sdoparam_get_sint(2, s16) == -2);
    CHECK(ecat_sdoparam_get_sint(1, s8) == -128);
    CHECK(ecat_sdoparam_get_uint(4, u32) == 0xffffffffULL);
    CHECK(ecat_sdoparam_get_sint(4, u32) == -1);
    CHECK(ecat_sdoparam_get_real(4, (const uint8_t *)&f) == 1.5);
    CHECK(ecat_sdoparam_get_real(8, (const uint8_t *)&d) == -2.25);
  }

  // as text, for the message about a change while LinuxCNC runs
  {
    char t[32];
    uint8_t v[8];
    float f = 0.25f;
    ecat_sdoparam_uint(2, 3900, v);
    ecat_sdoparam_format(ECAT_SDOPARAM_UNSIGNED, 2, v, t, sizeof(t));
    CHECK(strcmp(t, "3900") == 0);
    ecat_sdoparam_sint(2, -5, v);
    ecat_sdoparam_format(ECAT_SDOPARAM_SIGNED, 2, v, t, sizeof(t));
    CHECK(strcmp(t, "-5") == 0);
    ecat_sdoparam_format(ECAT_SDOPARAM_FLOAT, 4, (const uint8_t *)&f, t, sizeof(t));
    CHECK(strcmp(t, "0.25") == 0);
    v[0] = 1;
    ecat_sdoparam_format(ECAT_SDOPARAM_BOOL, 1, v, t, sizeof(t));
    CHECK(strcmp(t, "true") == 0);
  }

  // a change while LinuxCNC runs: on change only, at most once per 5 s, the latest arrives
  {
    const long long S = 1000000000LL;
    uint8_t start[2], v[2];
    ecat_sdolive_t l;
    ecat_sdoparam_uint(2, 3900, start);
    ecat_sdolive_init(&l, 2, start);
    CHECK(!ecat_sdolive_due(&l, 2, start, 0));             // unchanged: nothing written
    ecat_sdoparam_uint(2, 3901, v);
    CHECK(ecat_sdolive_due(&l, 2, v, 10 * S));             // the first change at once
    ecat_sdolive_started(&l, 2, v, 10 * S);
    CHECK(!ecat_sdolive_due(&l, 2, v, 16 * S));            // under way, however long it takes
    ecat_sdolive_done(&l, 2, 1);
    CHECK(!ecat_sdolive_due(&l, 2, v, 11 * S));            // the slave has it
    ecat_sdoparam_uint(2, 3950, v);
    CHECK(!ecat_sdolive_due(&l, 2, v, 14 * S));            // within 5 s of the last write
    CHECK(ecat_sdolive_due(&l, 2, v, 15 * S));             // then the latest value
    ecat_sdolive_started(&l, 2, v, 15 * S);
    ecat_sdolive_done(&l, 2, 0);                           // refused
    CHECK(!ecat_sdolive_due(&l, 2, v, 30 * S));            // not again until it changes
    ecat_sdoparam_uint(2, 3960, v);
    CHECK(ecat_sdolive_due(&l, 2, v, 30 * S));
    ecat_sdolive_started(&l, 2, v, 30 * S);
    ecat_sdolive_done(&l, 2, 1);
    ecat_sdolive_restart(&l, 2, start);                    // through PREOP: the start value again
    CHECK(ecat_sdolive_due(&l, 2, v, 31 * S));             // written back at once
    CHECK(!ecat_sdolive_due(&l, 2, start, 31 * S));        // the start value needs nothing
  }

  if (failures == 0) printf("test_sdoparam: all passed\n");
  return failures != 0;
}
