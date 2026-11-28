//
//  Sync managers the file does not configure (ecat_syncs.h).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include "ecat_syncs.h"

int ecat_syncs_to_clear(const uint8_t *configured, int n, const unsigned *default_pdos, uint8_t *out) {
  int lowest = 256, count = 0;
  for (int i = 0; i < n; i++) {
    if (configured[i] < lowest) lowest = configured[i];
  }
  if (n <= 0) return 0;
  // only the mailbox's places: from SM2 on the master writes the assignment by
  // CoE, and an empty one there would be sent to the slave
  if (lowest > 2) lowest = 2;
  for (int sm = 0; sm < lowest; sm++) {
    if (default_pdos[sm] > 0) out[count++] = (uint8_t)sm;
  }
  return count;
}
