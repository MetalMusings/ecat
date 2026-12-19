//
//  Two frames a cycle (ecat_inframe.h).
//

#include <string.h>

#include "ecat_inframe.h"

void ecat_inframe_init(ecat_inframe_t *t) { memset(t, 0, sizeof(*t)); }

long ecat_inframe_sm_start(unsigned int offset, unsigned int bit_position, unsigned long bits_before) {
  unsigned long bits = (unsigned long)offset * 8 + bit_position;

  // a sync manager starts on a byte
  if (bit_position > 7 || bits < bits_before || (bits - bits_before) % 8 != 0) return -1;
  return (long)((bits - bits_before) / 8);
}

int ecat_inframe_add(ecat_inframe_t *t, uint32_t main_off, uint32_t in_off, uint32_t len) {
  if (t->n >= ECAT_INFRAME_RANGES || len == 0) return -1;
  t->r[t->n].main_off = main_off;
  t->r[t->n].in_off = in_off;
  t->r[t->n].len = len;
  t->n++;
  return 0;
}

int ecat_inframe_take(ecat_inframe_t *t, uint8_t *main_data, const uint8_t *in_data, int back, int one) {
  int i;

  if (!back) {
    t->late++;
    t->late_run++;
    if (t->late_run > t->late_run_max) t->late_run_max = t->late_run;
    return 2;
  }
  t->frames++;
  t->late_run = 0;
  for (i = 0; i < t->n; i++) memcpy(main_data + t->r[i].main_off, in_data + t->r[i].in_off, t->r[i].len);
  return one ? 1 : 2;
}
