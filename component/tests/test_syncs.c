//
//    Unit tests of the sync managers the file does not configure
//    (ecat_syncs.c).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include <stdio.h>
#include <string.h>

#include "../ecat_syncs.h"

static int failures;

#define CHECK(cond)                                                   \
  do {                                                                \
    if (!(cond)) {                                                    \
      printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);          \
      failures++;                                                     \
    }                                                                 \
  } while (0)

int main(void) {
  uint8_t out[2];
  const unsigned lc10e[2] = {9, 0};     // the SII's optional PDOs on SM0
  const unsigned both[2] = {1, 1};
  const unsigned standard[2] = {0, 0};  // every device that keeps to the standard

  // a drive with process data on SM2 and SM3: a standard one is not touched,
  // the LC10E's SM0 is cleared
  const uint8_t drive[] = {2, 3};
  CHECK(ecat_syncs_to_clear(drive, 2, standard, out) == 0);
  CHECK(ecat_syncs_to_clear(drive, 2, lc10e, out) == 1);
  CHECK(out[0] == 0);
  CHECK(ecat_syncs_to_clear(drive, 2, both, out) == 2);
  CHECK(out[0] == 0 && out[1] == 1);

  // the order in the file does not matter
  const uint8_t reversed[] = {3, 2};
  CHECK(ecat_syncs_to_clear(reversed, 2, lc10e, out) == 1);

  // a terminal without a mailbox (EL2008: outputs on SM0): its PDOs stay
  const uint8_t el2008[] = {0};
  CHECK(ecat_syncs_to_clear(el2008, 1, both, out) == 0);
  const uint8_t el1008[] = {0, 1};
  CHECK(ecat_syncs_to_clear(el1008, 2, both, out) == 0);

  // only inputs, on SM3: SM0 and SM1, never SM2 (its assignment would be
  // written to the slave by CoE)
  const uint8_t inputs[] = {3};
  const unsigned with_sm2[3] = {1, 1, 1};  // SM2's defaults are not looked at
  CHECK(ecat_syncs_to_clear(inputs, 1, with_sm2, out) == 2);
  CHECK(out[0] == 0 && out[1] == 1);

  // process data from SM1 on: SM0 only
  const uint8_t from1[] = {1, 2};
  CHECK(ecat_syncs_to_clear(from1, 2, both, out) == 1);
  CHECK(out[0] == 0);

  // nothing configured: nothing is cleared
  CHECK(ecat_syncs_to_clear(drive, 0, both, out) == 0);

  if (failures) {
    printf("test_syncs: %d failure(s)\n", failures);
    return 1;
  }
  printf("test_syncs: OK\n");
  return 0;
}
