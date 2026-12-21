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
/// @brief Automatic globalShiftTime (globalShiftTime="auto").
///
/// The turn-around time, from an output written in one servo cycle to the
/// slave's answer read back, is two cycles when SYNC0 falls after the
/// cycle's frame has reached the slaves, and three when SYNC0 falls before
/// it (the outputs then wait for the next SYNC0). When the frame is sent
/// close to SYNC0, the count varies from cycle to cycle, and that is what
/// upsets drives and loops.
///
/// SYNC0 sits globalShiftTime after the nominal start of the servo thread
/// period, and the frame is sent send-offset after it (both plus the same
/// transmit delay). This code watches send-offset and places SYNC0 where
/// the turn-around is always two cycles:
///
///   send_max + margin <= shift <= period + send_min - input_margin
///
/// (after every frame, and early enough that the slaves' inputs are ready
/// before the next frame passes). When that window is empty it places
/// SYNC0 where it is always three cycles, before every frame:
///
///   send_max + margin - period <= shift <= send_min - margin
///
/// In both it takes the middle of the window, as far as possible from
/// both edges. It measures for a while after the bus is up, then keeps
/// watching: a send-offset outside what was measured that leaves less
/// than half the margins makes it choose again, but only when such
/// frames repeat (LCEC_AUTOSHIFT_OUTLIERS within LCEC_AUTOSHIFT_OUTLIER_NS).
/// A single late frame is a servo cycle that ran long once: moving SYNC0
/// gains nothing for it, and the choice stayed at three cycles for the rest
/// of the run (QtPlasma, 2026-12-04).
///
/// With two frames a cycle (master.dc.turnaround-cycles: 1, ecat_inframe.h)
/// the read sends a frame with the inputs read_offset after the nominal start
/// too. SYNC0 then goes between the write's frame and the next read's,
///
///   send_max + margin <= shift <= period + read_min - input_margin
///
/// so that the read's inputs answer the outputs of the cycle before (one
/// cycle). When that window is empty it is chosen as without the input frame.
///
/// This file has no HAL or RTAPI dependencies, so that it can be unit
/// tested.

#ifndef _LCEC_AUTOSHIFT_H_
#define _LCEC_AUTOSHIFT_H_

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define LCEC_AUTOSHIFT_MARGIN_DEFAULT 50000         ///< ns between a frame and SYNC0
#define LCEC_AUTOSHIFT_INPUT_MARGIN_DEFAULT 50000   ///< ns from SYNC0 until the inputs are ready
#define LCEC_AUTOSHIFT_MEASURE_NS 2000000000LL      ///< time to measure before the first choice
#define LCEC_AUTOSHIFT_MARGIN_FRACTION 6            ///< at short periods the margins are period / this
#define LCEC_AUTOSHIFT_OUTLIERS 3                   ///< frames that call for a new choice before one is made ...
#define LCEC_AUTOSHIFT_OUTLIER_NS 10000000000LL     ///< ... within this time from the first of them

/// The margins the choice starts from for a servo period: 50 us, and no more
/// than a sixth of the period. Both margins together took 100 us of a 125 us
/// period, leaving 25 us for the spread of the frames' send time; a single late
/// frame then put SYNC0 in the three-cycle position (a Rtelligent ECT60 bus,
/// docs/development.md "The servo period"). From 300 us up it is 50 us as it was.
static inline int64_t lcec_autoshift_default_margin(int64_t period) {
  int64_t m = period / LCEC_AUTOSHIFT_MARGIN_FRACTION;
  return m < LCEC_AUTOSHIFT_MARGIN_DEFAULT ? m : LCEC_AUTOSHIFT_MARGIN_DEFAULT;
}

/// States; lcec_autoshift_cycles() gives the turnaround-cycles pin's value.
enum {
  LCEC_AUTOSHIFT_WAIT = 0,  ///< waiting for the bus (all slaves in OP, DC phased)
  LCEC_AUTOSHIFT_MEASURE = 1,
  LCEC_AUTOSHIFT_TWO = 2,    ///< always two cycles
  LCEC_AUTOSHIFT_THREE = 3,  ///< always three cycles
  LCEC_AUTOSHIFT_ONE = 4,    ///< always one cycle (two frames a cycle)
};

#define LCEC_AUTOSHIFT_NO_READ INT32_MIN   ///< no input frame this cycle

/// The cycles from an output to its answer in a state: 1, 2 or 3; 0 before the choice.
static inline int lcec_autoshift_cycles(int state) {
  return state == LCEC_AUTOSHIFT_ONE ? 1 : state >= LCEC_AUTOSHIFT_TWO ? state : 0;
}

typedef struct {
  int64_t period;      ///< servo thread period (ns)
  int64_t margin;      ///< ns kept between a frame and SYNC0
  int64_t input_margin;///< ns kept between SYNC0 and the next frame (two cycles only)
  int64_t send_min;    ///< smallest send-offset seen (ns)
  int64_t send_max;    ///< largest send-offset seen (ns)
  long long measured;  ///< ns measured so far
  int state;           ///< LCEC_AUTOSHIFT_*
  int fits;            ///< the chosen window was not empty
  int64_t pos;         ///< SYNC0 from the nominal thread start, may be outside 0..period
  uint32_t shift;      ///< pos as a globalShiftTime, 0 <= shift < period
  int outliers;        ///< frames that called for a new choice, since out_ns started
  long long out_ns;    ///< ns since the first of them
  int64_t out_min;     ///< their smallest send-offset
  int64_t out_max;     ///< their largest
  uint32_t ignored;    ///< such frames that made no new choice, since loading
  int one;             ///< two frames a cycle: one cycle is aimed for
  int64_t read_min;    ///< smallest read-offset of the input frame seen (ns)
  int64_t read_max;    ///< largest
  int have_read;       ///< read_min/read_max hold a value
} lcec_autoshift_t;

/// Start: shift is the globalShiftTime to use until the first choice.
void lcec_autoshift_init(lcec_autoshift_t *a, uint32_t period, uint32_t shift);

/// One servo cycle. ready: all slaves in OP and the DC phase settled.
/// Returns 1 when a new shift was chosen (a->shift, a->state).
int lcec_autoshift_update(lcec_autoshift_t *a, int ready, int32_t send_offset);

/// The same with two frames a cycle (a->one): read_offset is when this cycle's
/// input frame was sent, from the nominal start (LCEC_AUTOSHIFT_NO_READ: none).
int lcec_autoshift_update_read(lcec_autoshift_t *a, int ready, int32_t send_offset, int32_t read_offset);

/// New margins (measured from the slaves, or the pins changed). After the
/// first choice, a new one is made when the chosen place is outside the window
/// the margins give, or when they let fewer cycles fit (one instead of two);
/// otherwise SYNC0 stays. Returns 1 when a new shift was chosen.
int lcec_autoshift_margins(lcec_autoshift_t *a, int64_t margin, int64_t input_margin);

/// The main frame's lead on SYNC0 (ns): from when it passed the reference
/// clock (frame_dc, its DC time in 64 bits) to the next SYNC0, the SYNC0s
/// being sync0_anchor + n * period in DC time. Signed, in (-period/2,
/// period/2]: a negative lead is a frame that passed after a SYNC0.
int32_t lcec_sync0_lead(uint64_t sync0_anchor, uint64_t frame_dc, int64_t period);

#ifdef __cplusplus
}
#endif

#endif
