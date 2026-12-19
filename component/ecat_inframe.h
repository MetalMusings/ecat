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
/// @brief Two frames a cycle (master.dc.turnaround-cycles: 1).
///
/// With one frame a cycle, sent at the end of the write, the inputs read at
/// the start of the next cycle were taken by the slaves before that frame's
/// outputs took effect at SYNC0: the answer to an output comes two cycles
/// later. With turnaround-cycles: 1 the read sends a second frame first, with
/// every slave's input sync managers only (a domain of its own), and waits for
/// it: SYNC0 lies between the two frames (lcec_autoshift.h), so these inputs
/// answer the outputs of the cycle before.
///
/// The input frame's bytes are copied over the same sync managers' bytes in
/// the main domain, so that every read function finds them where it always
/// did. When the input frame is not back in time, the main frame's inputs are
/// kept: one cycle older (input age 2, as with one frame); that is no error.
/// Measured on the bus 2026-12-19 (the frame probe): 37 us there and back for
/// four slaves, 0.2 % later than 62 us at 250 us.
///
/// No HAL or master dependencies, for the unit tests.

#ifndef _ECAT_INFRAME_H_
#define _ECAT_INFRAME_H_

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ECAT_INFRAME_RANGES 128   ///< input sync managers over all slaves

typedef struct {
  uint32_t main_off, in_off, len;   ///< a sync manager's bytes in both domains
} ecat_inframe_range_t;

typedef struct {
  int n;
  ecat_inframe_range_t r[ECAT_INFRAME_RANGES];
  uint64_t frames;     ///< input frames taken
  uint64_t late;       ///< not back in time (or incomplete): the main frame's inputs kept
  uint32_t late_run;   ///< late ones in a row now
  uint32_t late_run_max;
} ecat_inframe_t;

void ecat_inframe_init(ecat_inframe_t *t);

/// A sync manager's start in a domain from one of its entries: the entry's
/// byte offset and bit position as the master gave them, and the bits in the
/// sync manager before the entry. -1 when they do not fit together.
long ecat_inframe_sm_start(unsigned int offset, unsigned int bit_position, unsigned long bits_before);

/// A sync manager in both domains; -1 when full or the length is 0.
int ecat_inframe_add(ecat_inframe_t *t, uint32_t main_off, uint32_t in_off, uint32_t len);

/// Once a cycle, after the main domain's process: back is whether the input
/// frame came back complete, one whether SYNC0 sits between the frames (the
/// autoshift's one-cycle state). Copies the input frame's bytes over the main
/// domain's when back. Returns the input age: 1 with both, else 2.
int ecat_inframe_take(ecat_inframe_t *t, uint8_t *main_data, const uint8_t *in_data, int back, int one);

#ifdef __cplusplus
}
#endif

#endif
