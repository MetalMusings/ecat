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
/// @brief A slave's own timing around SYNC0, measured by its ESC.
///
/// The margins the automatic SYNC0 shift keeps (lcec_autoshift.h) stand for
/// what the slaves need: time after SYNC0 until their inputs are in the sync
/// manager, and time between the frame and SYNC0 to take the outputs. The
/// objects that should say so (0x1C32:06, 0x1C33:06) are often wrong (an
/// ECT60 gives 1 ns) or missing, so they are measured.
///
/// The ESC's DC unit latches the time of sync manager events when the sync
/// manager's Activate register (0x0806 + 8n) asks for it: bit 6 the frame's
/// buffer change, bit 7 the PDI's (the slave's processor's) buffer start and
/// change. The times are in 0x09F0 (ECAT buffer change), 0x09F8 (PDI buffer
/// start) and 0x09FC (PDI buffer change), in local time (0x0920 is the
/// offset to system time), and hold the last event of any sync manager that
/// latches: one side is measured at a time.
///
/// - Inputs (SM3, bit 7): the PDI's buffer change after SYNC0 is when the
///   inputs are ready; the next frame must read them after it.
/// - Outputs (SM2, bits 6 and 7): a slave that takes the outputs as the
///   frame comes (its PDI read begins before SYNC0) needs the frame its PDI
///   change - frame time before SYNC0; one whose reads all begin after SYNC0
///   takes them at SYNC0 and needs the frame only before it. (Whether a read
///   is timed from the frame or from SYNC0 cannot be told from the spread:
///   the frame keeps nearly the same place against SYNC0.)
///
/// Measured on 3 Rtelligent ECT60 at 250 us (2026-12-21): inputs ready 39.0
/// us after SYNC0; output reads begin 17 us (at times 37 us) after the frame
/// and end 35..45 us after it.
///
/// No HAL or RTAPI dependencies, so that it can be unit tested.
#ifndef _ECAT_SLAVETIME_H_
#define _ECAT_SLAVETIME_H_

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ECAT_ST_SAMPLES 16          ///< samples of a side before its result
#define ECAT_ST_FRESH_NS 100000000  ///< an event older than this is not this cycle's
#define ECAT_ST_MISSES 32           ///< samples in a row without a fresh event: not measurable

enum { ECAT_ST_IN = 0, ECAT_ST_OUT = 1 };

/// The Activate register bits a side sets (on the sync manager of the side).
static inline uint8_t ecat_slavetime_latch_bits(int side) { return side == ECAT_ST_IN ? 0x80 : 0xC0; }

typedef struct {
  int n;
  int32_t most;     ///< in: the latest PDI change after SYNC0; out: the longest from the frame to the PDI change
  int32_t first;    ///< out: the earliest PDI start from SYNC0 (signed)
  uint32_t last;    ///< the last PDI change event read (raw), to see a new one
  int have_last;
} ecat_st_side_t;

typedef struct {
  ecat_st_side_t side[2];
  int32_t in_time;     ///< ns after SYNC0 until the inputs are ready, the most seen; -1: not measured
  int32_t out_time;    ///< ns before SYNC0 the frame must come, the most seen; -1: not measured
  int out_by_sync0;    ///< the outputs are taken at SYNC0 (every read began after it), not as the frame comes
  int misses;          ///< samples in a row without a fresh event
  int unmeasurable;    ///< ECAT_ST_MISSES reached: the ESC does not latch the events
} ecat_slavetime_t;

void ecat_slavetime_init(ecat_slavetime_t *t);

/// One reading of 0x09F0..0x09FF (ev, 16 bytes) while `side` latches.
/// offset: 0x0920 (low 32 bits); now_dc: DC time of about now; anchor: a
/// SYNC0 of the slave (DC time); period: the SYNC0 cycle. Returns 0 when the
/// reading has no new event, 1 when it counted, 2 when it completed the side
/// (t->in_time or t->out_time set; the side starts again).
int ecat_slavetime_sample(ecat_slavetime_t *t, int side, const uint8_t *ev, uint32_t offset, uint64_t now_dc,
                          uint64_t anchor, int64_t period);

/// The margin for a measured time: the time, a tenth more, and 5 us.
static inline int64_t ecat_slavetime_margin(int32_t time) { return (int64_t)time + time / 10 + 5000; }

#ifdef __cplusplus
}
#endif

#endif
