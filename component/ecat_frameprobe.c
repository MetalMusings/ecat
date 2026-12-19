//
//  The frame probe's logic (ecat_frameprobe.h).
//

#include <string.h>

#include "ecat_frameprobe.h"

void ecat_fprobe_init(ecat_fprobe_shm_t *p, uint32_t period_ns) {
  memset(p, 0, sizeof(*p));
  p->magic = ECAT_FPROBE_MAGIC;
  p->version = ECAT_FPROBE_VERSION;
  p->period_ns = period_ns;
  p->delta_min = INT64_MAX;
  p->start_min = INT64_MAX;
}

void ecat_fprobe_frame(ecat_fprobe_shm_t *p, int ok, int64_t delta_ns, int64_t start_ns) {
  int64_t bin;

  if (start_ns < p->start_min) p->start_min = start_ns;
  if (start_ns > p->start_max) p->start_max = start_ns;
  if (!ok) {
    p->timeouts++;
    return;
  }
  p->frames++;
  p->delta_sum += delta_ns;
  if (delta_ns < p->delta_min) p->delta_min = delta_ns;
  if (delta_ns > p->delta_max) p->delta_max = delta_ns;
  bin = delta_ns < 0 ? 0 : delta_ns / ECAT_FPROBE_BIN_NS;
  p->hist[bin > ECAT_FPROBE_BINS ? ECAT_FPROBE_BINS : bin]++;
}

ecat_fprobe_drive_t *ecat_fprobe_add(ecat_fprobe_shm_t *p, int position, int8_t toggle) {
  ecat_fprobe_drive_t *d;

  if (p->drives >= ECAT_FPROBE_DRIVES) return NULL;
  d = &p->drive[p->drives++];
  memset(d, 0, sizeof(*d));
  d->position = position;
  d->mode_b = toggle;
  d->idle = ECAT_FPROBE_EVERY;
  return d;
}

static int8_t expected(const ecat_fprobe_drive_t *d) { return d->want ? d->want : d->mode_a; }

int8_t ecat_fprobe_command(ecat_fprobe_drive_t *d, int8_t profile_mode, uint16_t status, uint16_t control, int all_op) {
  // neither switched on nor operation enabled (the status word is two cycles old),
  // and the profile not asking to switch on (its control word: this cycle)
  int off = (status & 0x0006) == 0 && !(control & 0x0001) && all_op;

  d->quiet = (control & 0x0001) ? 0 : d->quiet < ECAT_FPROBE_QUIET ? d->quiet + 1 : d->quiet;
  d->mode_a = profile_mode;   // the profile writes its mode every cycle, before this
  if (d->mode_b == 0 || d->mode_b == d->mode_a) return 0;
  if (!off) {
    // never while the drive is on or being switched on, nor while slaves come up
    // (the profile's mode not yet its own): back to the profile's mode in this
    // very cycle, not measured
    d->want = 0;
    d->pending = 0;
    d->idle = ECAT_FPROBE_EVERY;
    return 0;
  }
  if (d->idle > 0) {
    d->idle--;
    return d->want;
  }
  if (d->quiet < ECAT_FPROBE_QUIET) return d->want;
  d->want = d->want ? 0 : d->mode_b;
  d->idle = d->want ? ECAT_FPROBE_HOLD : ECAT_FPROBE_EVERY;
  d->since = 0;
  d->pending = 3;
  d->toggled++;
  return d->want;
}

void ecat_fprobe_cycle(ecat_fprobe_drive_t *d) {
  int w;

  d->since++;
  // not seen within ECAT_FPROBE_ECHO_MAX cycles: counted as later or never
  for (w = 0; w < 2; w++) {
    if ((d->pending & (1u << w)) && d->since > ECAT_FPROBE_ECHO_MAX) {
      d->echo[w][ECAT_FPROBE_ECHO_MAX]++;
      d->pending &= ~(1u << w);
    }
  }
}

void ecat_fprobe_seen(ecat_fprobe_drive_t *d, int which, int8_t display) {
  uint32_t bit = 1u << which;

  if (!(d->pending & bit) || display != expected(d)) return;
  d->echo[which][d->since < ECAT_FPROBE_ECHO_MAX ? d->since : ECAT_FPROBE_ECHO_MAX]++;
  d->pending &= ~bit;
}

void ecat_fprobe_position(ecat_fprobe_drive_t *d, int which, int32_t value) {
  // have: bit 0 a probe value, bit 1 two of them (p_old valid), bit 2 a normal frame's value
  if (which == ECAT_FPROBE_PROBE) {
    d->p_old = d->p_new;
    d->p_new = value;
    d->have |= (d->have & 1) ? 3 : 1;
    return;
  }
  if ((d->have & 6) == 6 && value != d->m_last) {
    if (value == d->p_old) d->pos_ahead++;
    else if (d->m_last == d->p_old) d->pos_same++;
    else d->pos_other++;
  }
  d->m_last = value;
  d->have |= 4;
}
