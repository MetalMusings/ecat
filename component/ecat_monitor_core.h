//
//  Long-term monitoring of the bus while LinuxCNC runs: what the master does
//  not watch by itself, read at a low rate and recorded in the flight
//  recorder (ecat_events.h) so that it can be looked at after hours:
//
//  - a DC slave's system time difference (0x092C): how well its clock
//    follows the reference clock (the master checks it once, before SYNC0
//    starts);
//  - the port error counters (0x0300-0x0313: rx, phy, lost link) and the
//    chip's processing and PDI error counters (0x030C, 0x030D);
//  - the watchdog counters (0x0442 process data, 0x0443 PDI);
//  - the slave's own synchronisation counters (ETG.1020 0x1C32:0B SM events
//    missed, 0x1C32:0C cycle time too small);
//  - the cycles whose working counter was not complete, and the frames the
//    master lost (sent, never came back: ecrt_master_frame_stats(), master
//    1.7).
//
//  This file is the logic only: it takes the values read and the time, and
//  writes events. Reading them (register and SDO requests) is in
//  lcec_main.c. Everything here is a few arithmetic operations and stores:
//  safe in the servo thread.
//
//  What is recorded, per slave (codes in ecat_mon_code()):
//  - ECAT_EV_MON_ONSET when a counter grows after ECAT_MON_QUIET_S without
//    growth: the time a fault started (to compare with the torch, the
//    spindle, ...);
//  - ECAT_EV_MON_SUM every ECAT_MON_PERIOD_S for each counter that grew in
//    the period, with the total;
//  - ECAT_EV_MON_DC every period for each monitored DC slave: the largest
//    |difference| and the number of samples;
//  - ECAT_EV_MON_DC_OVER when the difference is beyond the limit, at most
//    once a minute per slave;
//  - ECAT_EV_MON_WC (master) every period with lost cycles;
//  - for the master (slave -1), ECAT_MON_FRAMES_LOST as ONSET and SUM.
//

#ifndef _ECAT_MONITOR_CORE_H_
#define _ECAT_MONITOR_CORE_H_

#include <stdint.h>

#include "ecat_events.h"

#define ECAT_MON_PERIOD_S 600         // summaries every 10 minutes
#define ECAT_MON_QUIET_S 60           // a counter quiet this long, then growing: an onset
#define ECAT_MON_DC_LIMIT_NS 1000     // |system time difference| worth an event at once
#define ECAT_MON_DC_OVER_EVERY_S 60   // at most one such event a minute per slave
#define ECAT_MON_ANNOUNCE_S 10        // ECAT_EV_MON_WATCH this long after the start: what is monitored
#define ECAT_MON_WATCH_DC (1u << 18)  // the DC clock's bit in ECAT_EV_MON_WATCH

// What a counter counts; the code in the events is kind << 8 | port.
enum {
  ECAT_MON_RX = 1,           // 0x0300 + 2 * port: invalid frames received
  ECAT_MON_PHY = 2,          // 0x0301 + 2 * port: physical layer (RX error) errors
  ECAT_MON_LOST = 3,         // 0x0310 + port: link lost
  ECAT_MON_PROCESSING = 4,   // 0x030C: frames the chip could not process
  ECAT_MON_PDI = 5,          // 0x030D: errors on the PDI (the bus to the slave's processor)
  ECAT_MON_PD_WATCHDOG = 6,  // 0x0442: process data watchdog expired (counted in OP only)
  ECAT_MON_PDI_WATCHDOG = 7, // 0x0443: PDI watchdog expired (the processor stopped answering)
  ECAT_MON_SM_MISSED = 8,    // 0x1C32:0B: SM events missed
  ECAT_MON_TOO_SMALL = 9,    // 0x1C32:0C: cycle time too small
  ECAT_MON_FRAMES_LOST = 10, // the master's frames sent that never came back (slave -1)
};
#define ECAT_MON_COUNTERS 18   // rx, phy, lost on 4 ports, and the six others

typedef struct {
  int position;
  int dc;                      // read 0x092C (a DC slave that is not the reference clock)
  // the values last read, for the growth (8-bit counters wrap at 255: they stop there)
  int have[ECAT_MON_COUNTERS];
  uint32_t last[ECAT_MON_COUNTERS];
  uint64_t grew_ns[ECAT_MON_COUNTERS];   // when it last grew; 0: never
  uint32_t sum[ECAT_MON_COUNTERS];       // growth in this period
  uint32_t total;              // all growth since loading (the error-count pin)
  // DC
  int32_t dc_diff;             // last difference in ns (signed)
  uint32_t dc_max;             // largest |difference| in this period
  uint32_t dc_max_all;         // ... since loading
  uint32_t dc_samples;         // samples in this period
  uint64_t dc_over_ns;         // last ECAT_EV_MON_DC_OVER
  uint64_t period_ns;          // start of this period
  uint64_t start_ns;           // the monitoring's start
  uint32_t seen;               // the counters read at least once (bit i: index i), ECAT_MON_WATCH_DC
  int announced;               // the first ECAT_EV_MON_WATCH written
  int ports_known;             // 0x0110 read at least once
  uint8_t ports;               // the ports with communication seen (bit p: port p)
} ecat_mon_slave_t;

typedef struct {
  uint32_t wc_zero, wc_incomplete;          // cycles in this period
  uint32_t wc_bad_all;                      // ... not complete since activation
  uint64_t period_ns;
  // frames lost (tx - rx of the master's statistics)
  int have_lost;
  uint64_t last_lost;
  uint64_t lost_grew_ns;
  uint32_t lost_sum;                        // in this period
  uint32_t lost_all;                        // since activation
  uint64_t start_ns;
  uint32_t seen;                            // bit 0 the working counter counted, bit 1 the lost frames
  int announced;
} ecat_mon_master_t;

/// The single-miss rule. A slave must get valid process data at least every
/// second cycle: one cycle whose working counter is not complete, after a
/// complete one, is held (the profiles go on with the last valid inputs,
/// which the master leaves in the domain when a frame is not matched). A
/// second one in a row is bus loss, as before. Such a cycle is a frame that
/// came back after the next cycle's read: the servo thread ran too long at
/// times for its period (docs/development.md "A late frame"). It is to be
/// fixed, not normal: each is counted and reported.
#define ECAT_HOLD_REPORT_S 60   ///< at most one message a minute after the first

typedef struct {
  int complete_last;            ///< the last cycle's working counter was complete
  int held;                     ///< this cycle is held
  uint32_t held_all;            ///< cycles held since loading
  uint32_t unreported;          ///< ... not yet in a message
  uint64_t reported_ns;         ///< the last message; 0: none yet
} ecat_hold_t;

/// Every cycle, after the receive: wc_state as ecat_mon_wc; all_op: every
/// slave of the file in OP. Returns 1 when this cycle is held.
int ecat_hold_cycle(ecat_hold_t *h, unsigned wc_state, int all_op);
/// Whether to tell the operator now: the number of held cycles to report
/// (and they count as reported), or 0. The first at once, then at most once
/// in ECAT_HOLD_REPORT_S.
uint32_t ecat_hold_report(ecat_hold_t *h, uint64_t now_ns);

/// ecat.0.ready: the bus as the machine needs it. True while the link is up,
/// every slave of the file is in OP, no two cycles in a row went without valid
/// process data (bus loss; a single one is held, as above) and no slave's DC
/// sync check timed out. A drive's own fault is not a cause: it reaches motion
/// through amp-fault-in, and a drive that needs a fault reset gets it only when
/// enabled, which ready false would prevent.
enum {
  ECAT_READY_OK = 0,
  ECAT_READY_LINK,          ///< the link is down
  ECAT_READY_NOT_OP,        ///< a slave of the file is not in OP
  ECAT_READY_BUS_LOST,      ///< two cycles in a row without valid process data
  ECAT_READY_DC,            ///< a slave's DC sync check timed out
};

typedef struct {
  int ready;                ///< this cycle
  int cause;                ///< ECAT_READY_*: why not ready (OK when ready)
  int incomplete;           ///< cycles in a row whose working counter was not complete
} ecat_ready_t;

/// Every cycle, after the receive. Returns 1 when ready fell this cycle (it was
/// true the cycle before): the caller then reports r->cause, once. Before the
/// first time ready is true nothing is reported (the start).
int ecat_ready_cycle(ecat_ready_t *r, int link_up, int all_op, unsigned wc_state, int dc_sync_failed);

/// A warning for the operator: a counter that grows while the bus is ready
/// (late input frames, errors on the bus). The first growth is told at once,
/// then at most once in ECAT_HOLD_REPORT_S, with the growth since the last
/// message. While not active (ecat.0.ready false: its own cause was told) the
/// growth is not kept for later.
typedef struct {
  uint64_t base;                ///< the counter at the last message (or rebase)
  uint64_t reported_ns;         ///< the last message; 0: none yet
  int started;                  ///< base taken
} ecat_warn_t;

/// The growth to tell now, or 0. The first call takes the counter as it is.
uint64_t ecat_warn_due(ecat_warn_t *w, uint64_t total, uint64_t now_ns, int active);

/// For a message about counters of several slaves: the index of the one that
/// grew most since base[] (base[] set to now[] for all), -1 when none grew;
/// *others: how many more grew.
int ecat_warn_pick(const uint32_t *now, uint32_t *base, int n, int *others);

/// The code of a counter: kind << 8 | port (port 0 for those of the chip).
static inline uint32_t ecat_mon_code(int kind, int port) { return ((uint32_t)kind << 8) | (uint32_t)port; }

void ecat_mon_slave_init(ecat_mon_slave_t *s, int position, int dc, uint64_t now_ns);
void ecat_mon_master_init(ecat_mon_master_t *m, uint64_t now_ns);

/// 0x0300-0x0313 as read (20 bytes).
void ecat_mon_errors(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, const uint8_t *r);
/// 0x0110 (ESC DL status) as read: the ports with communication (bits 9, 11, 13, 15). A port
/// never seen with communication is left out of what is monitored, unless its counters grew.
void ecat_mon_ports(ecat_mon_slave_t *s, uint16_t dl_status);
/// What is monitored (ECAT_EV_MON_WATCH's a).
uint32_t ecat_mon_watched(const ecat_mon_slave_t *s);
/// 0x0440-0x0443 as read (4 bytes); the process data watchdog counts only in OP.
void ecat_mon_watchdogs(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, const uint8_t *r, int op);
/// 0x092C as read (sign and magnitude: bit 31 set when the local copy is behind).
/// Counted only in OP: before that the master is still bringing the clocks
/// together (milliseconds apart right after activation).
void ecat_mon_dc(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, uint32_t raw, int op);
/// 0x1C32:0B (kind ECAT_MON_SM_MISSED) or :0C (ECAT_MON_TOO_SMALL), 16 bits.
void ecat_mon_sync(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, int kind, uint16_t value);
/// End a period that is over: the summaries and ECAT_EV_MON_WATCH. Call it now and then
/// (once a second); it also writes the first ECAT_EV_MON_WATCH, ECAT_MON_ANNOUNCE_S after the start.
void ecat_mon_slave_period(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns);
/// At the stop: the period begun, ended now (its summaries and ECAT_EV_MON_WATCH).
void ecat_mon_slave_flush(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns);

/// Every cycle: the domain's working counter state (0 zero, 1 incomplete, 2 complete).
void ecat_mon_wc(ecat_mon_master_t *m, unsigned wc_state);
void ecat_mon_master_period(ecat_events_t *log, ecat_mon_master_t *m, uint64_t now_ns);
void ecat_mon_master_flush(ecat_events_t *log, ecat_mon_master_t *m, uint64_t now_ns);
/// The master's frame counts since it started (sent, received), once a second
/// after a receive: the difference grows by the frames lost.
void ecat_mon_frames(ecat_events_t *log, ecat_mon_master_t *m, uint64_t now_ns, uint64_t tx, uint64_t rx);

#endif
