//
//    Copyright (C) 2026 MetalMusings
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//
//    This program is distributed in the hope that it will be useful,
//    but WITHOUT ANY WARRANTY; without even the implied warranty of
//    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
//    GNU General Public License for more details.
//
/// @file
/// @brief A slave's own timing around SYNC0 (ecat_slavetime.h).

#include "ecat_slavetime.h"

#include <string.h>

void ecat_slavetime_init(ecat_slavetime_t *t) {
  memset(t, 0, sizeof(*t));
  t->in_time = -1;
  t->out_time = -1;
}

static uint32_t le32(const uint8_t *p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/// A latched local time as DC time (64 bits), within 2 s of now_dc.
static uint64_t to_dc(uint32_t local, uint32_t offset, uint64_t now_dc) {
  uint32_t sys = local + offset;
  return now_dc - (uint64_t)(int64_t)(int32_t)((uint32_t)now_dc - sys);
}

static uint64_t absdiff(uint64_t a, uint64_t b) { return a > b ? a - b : b - a; }

/// t - anchor modulo period, signed in (-period/2, period/2].
static int32_t from_sync0(uint64_t t, uint64_t anchor, int64_t period) {
  int64_t r;
  if (t >= anchor)
    r = (int64_t)((t - anchor) % (uint64_t)period);
  else
    r = (period - (int64_t)((anchor - t) % (uint64_t)period)) % period;
  if (r > period / 2) r -= period;
  return (int32_t)r;
}

int ecat_slavetime_sample(ecat_slavetime_t *t, int side, const uint8_t *ev, uint32_t offset, uint64_t now_dc,
                          uint64_t anchor, int64_t period) {
  ecat_st_side_t *s = &t->side[side];
  uint32_t ecat_raw = le32(ev + 0), start_raw = le32(ev + 8), done_raw = le32(ev + 12);
  uint64_t frame, start, done;

  if (period <= 0) return 0;
  done = to_dc(done_raw, offset, now_dc);
  // a new event of this cycle: not the one read last, not zero, not old
  if (done_raw == 0 || (s->have_last && done_raw == s->last) || absdiff(now_dc, done) > ECAT_ST_FRESH_NS) {
    if (++t->misses >= ECAT_ST_MISSES) t->unmeasurable = 1;
    s->last = done_raw;
    s->have_last = 1;
    return 0;
  }
  s->last = done_raw;
  s->have_last = 1;
  start = to_dc(start_raw, offset, now_dc);
  if (side == ECAT_ST_IN) {
    int32_t r = from_sync0(done, anchor, period);
    if (r < 0) r = 0;  // written before SYNC0: ready by then
    if (s->n == 0 || r > s->most) s->most = r;
  } else {
    int32_t r;
    frame = to_dc(ecat_raw, offset, now_dc);
    if (ecat_raw == 0 || done < start) {
      if (++t->misses >= ECAT_ST_MISSES) t->unmeasurable = 1;
      return 0;
    }
    if (start < frame) return 0;  // read before this frame came: the frame's read is still to come
    r = (int32_t)(int64_t)(done - frame);
    if (s->n == 0 || r > s->most) s->most = r;
    r = from_sync0(start, anchor, period);
    if (s->n == 0 || r < s->first) s->first = r;
  }
  t->misses = 0;
  if (++s->n < ECAT_ST_SAMPLES) return 1;

  if (side == ECAT_ST_IN) {
    if (s->most > t->in_time) t->in_time = s->most;
  } else {
    // every read began after SYNC0: the slave takes the outputs at SYNC0,
    // the frame needs only to be there before it; else it takes them as the
    // frame comes, and all of the read must be done before SYNC0
    int32_t need = s->first >= 0 ? 0 : s->most;
    t->out_by_sync0 = s->first >= 0;
    if (need > t->out_time) t->out_time = need;
  }
  s->n = 0;
  return 2;
}
