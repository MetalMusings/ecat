//
//  The frame probe (branch two-frames, a measurement): an extra frame at the
//  start of each servo cycle that only reads the drives' 0x6041/0x6061, to
//  measure
//
//  - delta: the time from sending a frame until it is back (the bus round
//    trip with the master's and the NIC's own time), the price of a second
//    frame per cycle;
//  - when a drive's inputs show a new command: the command (0x6060, the mode,
//    switched only while the drive is disabled) goes out in cycle k's frame;
//    its echo 0x6061 is looked for in the probe frame at the start of cycle
//    k+1 (a turn-around of one cycle is possible) and in the normal frame
//    read then (today's path: two cycles).
//
//  Switched on with ECAT_FRAME_PROBE in the environment of halrun: "1" for
//  delta only, "toggle=<mode>" to switch each disabled drive between its
//  mode and <mode> now and then. The results are in /dev/shm/ecat-frameprobe
//  (ecat_fprobe_shm_t), read by scripts/frame-probe-report.
//
//  This file is the logic only (the statistics and when to switch); the
//  frames are sent in lcec_main.c. Safe in the servo thread: arithmetic and
//  stores.
//

#ifndef _ECAT_FRAMEPROBE_H_
#define _ECAT_FRAMEPROBE_H_

#include <stdint.h>

#define ECAT_FPROBE_MAGIC 0x45465042u     // "BPFE"
#define ECAT_FPROBE_VERSION 2
#define ECAT_FPROBE_DRIVES 16
#define ECAT_FPROBE_BIN_NS 5000           // delta histogram: 5 us bins
#define ECAT_FPROBE_BINS 100              // ... up to 500 us
#define ECAT_FPROBE_ECHO_MAX 6            // echo cycles 1..5, and 6: later or never
#define ECAT_FPROBE_EVERY 400             // cycles between two switches of a drive's mode
#define ECAT_FPROBE_HOLD 40               // cycles a switched mode is held before switching back
#define ECAT_FPROBE_QUIET 20              // cycles the profile's control word must not have asked to switch on

enum { ECAT_FPROBE_PROBE = 0, ECAT_FPROBE_MAIN = 1 };

typedef struct {
  int32_t position;           // the slave's position; -1: unused
  int32_t toggled;            // switches done
  int8_t mode_a, mode_b;      // the profile's mode, the other one
  int8_t want;                // the mode now commanded (0: the profile's)
  int8_t pad;
  uint32_t quiet;             // cycles since the profile's control word last had switch on (bit 0)
  uint32_t since;             // cycles (reads) since the last switch
  uint32_t pending;           // bit 0 probe, bit 1 main: the echo not yet seen
  uint32_t idle;              // cycles left until the next switch
  uint32_t echo[2][ECAT_FPROBE_ECHO_MAX + 1];  // [probe/main][cycles] echoes seen
  // 0x6064 while it moves (needs motion): the normal frame's value one cycle
  // later equal to the probe frame's (ahead: the probe gains a cycle), equal
  // to it in the same cycle already (same: no gain), or neither (other)
  uint32_t pos_ahead, pos_same, pos_other;
  int32_t p_new, p_old, m_last;  // probe this/last cycle, normal frame last cycle
  int32_t have;                  // bit 0 probe, bit 1 main seen
} ecat_fprobe_drive_t;

typedef struct {
  uint32_t magic, version;
  uint32_t period_ns, shift_ns;    // the servo period, SYNC0's shift (last seen)
  uint64_t frames, timeouts;
  int64_t delta_min, delta_max, delta_sum;
  int64_t start_min, start_max;    // the probe's send after the thread's start
  uint32_t hist[ECAT_FPROBE_BINS + 1];
  int32_t drives;
  int32_t pad;
  ecat_fprobe_drive_t drive[ECAT_FPROBE_DRIVES];
} ecat_fprobe_shm_t;

void ecat_fprobe_init(ecat_fprobe_shm_t *p, uint32_t period_ns);
/// One probe frame: back after delta_ns (ok), or not in time (!ok); sent start_ns after the read began.
void ecat_fprobe_frame(ecat_fprobe_shm_t *p, int ok, int64_t delta_ns, int64_t start_ns);
/// A drive to switch (toggle: the other mode, 0 none).
ecat_fprobe_drive_t *ecat_fprobe_add(ecat_fprobe_shm_t *p, int position, int8_t toggle);
/// Before the send, every cycle: the mode to write over the profile's (its own
/// mode given), or 0: leave it. Switches only while disabled (status word: not
/// switched on, bits 1 and 2 clear, two cycles old) and the control word the
/// profile writes this cycle has not asked to switch on (bit 0) for
/// ECAT_FPROBE_QUIET cycles, and every slave is in OP (all_op); back to the
/// profile's mode in the same cycle otherwise (2026-12-19: the status word alone
/// lagged an enable by two cycles).
int8_t ecat_fprobe_command(ecat_fprobe_drive_t *d, int8_t profile_mode, uint16_t status, uint16_t control, int all_op);
/// After each frame read, every cycle: its 0x6061 (which: ECAT_FPROBE_PROBE or _MAIN).
void ecat_fprobe_seen(ecat_fprobe_drive_t *d, int which, int8_t display);
/// After each frame read, every cycle: its 0x6064 (the probe frame's first).
void ecat_fprobe_position(ecat_fprobe_drive_t *d, int which, int32_t value);
/// Once a cycle, at the start of the read: a cycle passed.
void ecat_fprobe_cycle(ecat_fprobe_drive_t *d);

#endif
