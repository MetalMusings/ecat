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
//    You should have received a copy of the GNU General Public License
//    along with this program; if not, write to the Free Software
//    Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.
//

/// @file
/// @brief Automatic globalShiftTime, see lcec_autoshift.h.

#include "lcec_autoshift.h"

void lcec_autoshift_init(lcec_autoshift_t *a, uint32_t period, uint32_t shift) {
  a->period = period;
  a->margin = lcec_autoshift_default_margin(period);
  a->input_margin = lcec_autoshift_default_margin(period);
  a->send_min = 0;
  a->send_max = 0;
  a->measured = 0;
  a->state = LCEC_AUTOSHIFT_WAIT;
  a->fits = 0;
  a->pos = shift;
  a->shift = shift;
  a->outliers = 0;
  a->out_ns = 0;
  a->out_min = 0;
  a->out_max = 0;
  a->ignored = 0;
  a->one = 0;
  a->read_min = 0;
  a->read_max = 0;
  a->have_read = 0;
}

/// The window for one cycle (two frames): SYNC0 after every write's frame,
/// and early enough for the inputs before the next read's frame.
static int window_one(const lcec_autoshift_t *a, int64_t *lo, int64_t *hi) {
  if (!a->have_read) return 0;   // set only with a->one
  *lo = a->send_max + a->margin;
  *hi = a->period + a->read_min - a->input_margin;
  return 1;
}

/// The window for two cycles: SYNC0 after every frame, and early enough
/// for the inputs before the next one.
static void window_two(const lcec_autoshift_t *a, int64_t *lo, int64_t *hi) {
  *lo = a->send_max + a->margin;
  *hi = a->period + a->send_min - a->input_margin;
}

/// The window for three cycles: SYNC0 before every frame, and every frame
/// before the next SYNC0.
static void window_three(const lcec_autoshift_t *a, int64_t *lo, int64_t *hi) {
  *lo = a->send_max + a->margin - a->period;
  *hi = a->send_min - a->margin;
}

static void choose(lcec_autoshift_t *a) {
  int64_t lo, hi, s;

  if (window_one(a, &lo, &hi) && lo <= hi) {
    a->state = LCEC_AUTOSHIFT_ONE;
    a->fits = 1;
  } else if (window_two(a, &lo, &hi), lo <= hi) {
    a->state = LCEC_AUTOSHIFT_TWO;
    a->fits = 1;
  } else {
    window_three(a, &lo, &hi);
    a->state = LCEC_AUTOSHIFT_THREE;
    // when even this is empty, the frames spread over (nearly) the whole
    // period: the middle is still the best that can be done
    a->fits = lo <= hi;
  }
  a->pos = lo + (hi - lo) / 2;
  s = a->pos % a->period;
  if (s < 0) s += a->period;
  a->shift = (uint32_t)s;
}

/// Whether the chosen position still keeps half the margins to the frames
/// seen so far.
static int still_good(const lcec_autoshift_t *a) {
  int64_t lo = 0, hi = 0;

  if (!a->fits) return 1;  // nothing better to choose until the spread shrinks
  if (a->state == LCEC_AUTOSHIFT_ONE) {
    window_one(a, &lo, &hi);
    lo -= a->margin / 2;
    hi += a->input_margin / 2;
  } else if (a->state == LCEC_AUTOSHIFT_TWO) {
    window_two(a, &lo, &hi);
    lo -= a->margin / 2;
    hi += a->input_margin / 2;
  } else {
    window_three(a, &lo, &hi);
    lo -= a->margin / 2;
    hi += a->margin / 2;
  }
  return a->pos >= lo && a->pos <= hi;
}

int lcec_autoshift_margins(lcec_autoshift_t *a, int64_t margin, int64_t input_margin) {
  lcec_autoshift_t t;
  int64_t lo = 0, hi = 0;
  int inside;

  if (margin == a->margin && input_margin == a->input_margin) return 0;
  a->margin = margin;
  a->input_margin = input_margin;
  if (a->state == LCEC_AUTOSHIFT_WAIT || a->state == LCEC_AUTOSHIFT_MEASURE) return 0;
  if (a->state == LCEC_AUTOSHIFT_ONE)
    window_one(a, &lo, &hi);
  else if (a->state == LCEC_AUTOSHIFT_TWO)
    window_two(a, &lo, &hi);
  else
    window_three(a, &lo, &hi);
  inside = lo <= hi && a->pos >= lo && a->pos <= hi;
  t = *a;
  choose(&t);
  if (inside && lcec_autoshift_cycles(t.state) >= lcec_autoshift_cycles(a->state)) return 0;
  *a = t;
  a->outliers = 0;
  return 1;
}

int lcec_autoshift_update(lcec_autoshift_t *a, int ready, int32_t send_offset) {
  return lcec_autoshift_update_read(a, ready, send_offset, LCEC_AUTOSHIFT_NO_READ);
}

int lcec_autoshift_update_read(lcec_autoshift_t *a, int ready, int32_t send_offset, int32_t read_offset) {
  int64_t s = send_offset, r = read_offset;
  int read = read_offset != LCEC_AUTOSHIFT_NO_READ && a->one;

  switch (a->state) {
    case LCEC_AUTOSHIFT_WAIT:
      if (ready) {
        a->state = LCEC_AUTOSHIFT_MEASURE;
        a->send_min = s;
        a->send_max = s;
        a->measured = a->period;
        a->have_read = 0;
        if (read) {
          a->read_min = a->read_max = r;
          a->have_read = 1;
        }
      }
      return 0;
    case LCEC_AUTOSHIFT_MEASURE:
      if (s < a->send_min) a->send_min = s;
      if (s > a->send_max) a->send_max = s;
      if (read && !a->have_read) {
        a->read_min = a->read_max = r;
        a->have_read = 1;
      } else if (read) {
        if (r < a->read_min) a->read_min = r;
        if (r > a->read_max) a->read_max = r;
      }
      a->measured += a->period;
      if (a->measured < LCEC_AUTOSHIFT_MEASURE_NS) return 0;
      choose(a);
      return 1;
    default: {
      lcec_autoshift_t t;
      if (a->outliers) {
        a->out_ns += a->period;
        if (a->out_ns > LCEC_AUTOSHIFT_OUTLIER_NS) a->outliers = 0;  // they did not repeat
      }
      // a later input frame only moves it further from SYNC0: only an earlier one counts
      if (read && !a->have_read) {
        a->read_min = a->read_max = r;
        a->have_read = 1;
      }
      if (read && r > a->read_max) a->read_max = r;
      if (s >= a->send_min && s <= a->send_max && (!read || r >= a->read_min)) return 0;
      // what was measured, with this frame
      t = *a;
      if (s < t.send_min) t.send_min = s;
      if (s > t.send_max) t.send_max = s;
      if (read && r < t.read_min) t.read_min = r;
      if (still_good(&t)) {
        a->send_min = t.send_min;
        a->send_max = t.send_max;
        a->read_min = t.read_min;
        return 0;
      }
      // a frame that calls for a new choice: only when such frames repeat
      if (!a->outliers) {
        a->out_ns = 0;
        a->out_min = s;
        a->out_max = s;
      }
      a->outliers++;
      if (s < a->out_min) a->out_min = s;
      if (s > a->out_max) a->out_max = s;
      if (a->outliers < LCEC_AUTOSHIFT_OUTLIERS) {
        a->ignored++;
        return 0;
      }
      if (a->out_min < a->send_min) a->send_min = a->out_min;
      if (a->out_max > a->send_max) a->send_max = a->out_max;
      if (read && r < a->read_min) a->read_min = r;
      a->outliers = 0;
      choose(a);
      return 1;
    }
  }
}

int32_t lcec_sync0_lead(uint64_t sync0_anchor, uint64_t frame_dc, int64_t period) {
  int64_t since, lead;
  if (period <= 0) return 0;
  // time since the last SYNC0 before the frame, 0 <= since < period
  since = (int64_t)((frame_dc - sync0_anchor) % (uint64_t)period);
  if (frame_dc < sync0_anchor) since = (period - (int64_t)((sync0_anchor - frame_dc) % (uint64_t)period)) % period;
  lead = period - since;
  if (lead > period / 2) lead -= period;
  return (int32_t)lead;
}
