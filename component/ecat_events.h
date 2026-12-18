//
//  The flight recorder: time-stamped events of the bus (link, AL states,
//  working counter, drive faults, DC sync, the stop guard, ...) in a ring
//  buffer, kept in a memory-mapped file in /dev/shm so that EtherCAT
//  Setup can read it while LinuxCNC runs and after it has stopped (or
//  crashed). The previous run's file is kept as <file>.prev.
//
//  Writing an event is a few stores into memory locked at load time: safe
//  in the servo thread. The file layout is read by ecatsetup/events.py;
//  keep the two in step (ECAT_EVENTS_VERSION).
//
//  Beside the events, a second ring keeps the master's own messages (its
//  log, such as "Slave seems not to support distributed clocks!"), which
//  the component receives through its log callback (lcec_main.c). Version
//  2 added it.
//

#ifndef _ECAT_EVENTS_H_
#define _ECAT_EVENTS_H_

#include <stdint.h>

#define ECAT_EVENTS_PATH "/dev/shm/ecat-events"
#define ECAT_EVENTS_MAGIC 0x56454345u  // "ECEV"
#define ECAT_EVENTS_VERSION 2
#define ECAT_EVENTS_N 4096             // records in the ring
#define ECAT_TEXTS_N 512               // the master's messages kept
#define ECAT_TEXT_LEN 216              // characters of a message kept
#define ECAT_TEXT_LEVEL_MAX 6          // messages up to this syslog level (6 info; 7 debug is left out)

// b of ECAT_EV_PARAM_WRITE
#define ECAT_PARAM_WRITTEN 0  // written to the slave
#define ECAT_PARAM_REFUSED 1  // the slave did not take it
#define ECAT_PARAM_MISFIT 2   // does not fit the setting: not written

// Event types; a and b as noted. slave is the slave's position, -1 for
// the master.
enum {
  ECAT_EV_START = 1,        // the component loaded; a: slaves in the file
  ECAT_EV_ACTIVATED = 2,    // the master was activated (cyclic operation starts)
  ECAT_EV_STOP = 3,         // the component unloads
  ECAT_EV_LINK = 10,        // a: link up (1) or down (0)
  ECAT_EV_MASTER_AL = 11,   // a: AL states of all slaves (bits 1 INIT, 2 PREOP, 4 SAFEOP, 8 OP), b: before
  ECAT_EV_RESPONDING = 12,  // a: slaves responding, b: before
  ECAT_EV_WC = 13,          // a: working counter state (0 zero, 1 incomplete, 2 complete), b: before
  ECAT_EV_SLAVE_AL = 20,    // a: the slave's AL state, b: before
  ECAT_EV_SLAVE_ONLINE = 21,  // a: online
  ECAT_EV_SLAVE_OP = 22,    // a: operational
  ECAT_EV_DC_SYNC = 23,     // a: DC sync check failed (1) or not (0)
  ECAT_EV_DRIVE_FAULT = 30,  // a: error code 0x603F, b: status word
  ECAT_EV_DRIVE_BLOCK = 31,  // the profile shut the drive down; a: fault-reason, b: axis
  ECAT_EV_DRIVE_CLEAR = 32,  // the drive's fault cleared; b: axis
  ECAT_EV_PARAM_WRITE = 33,  // a setting's HAL parameter changed while running; a: index << 8 | subindex, b: ECAT_PARAM_*
  ECAT_EV_GUARD = 40,       // a: stop guard state (0 idle, 1 taking down, 2 done), b: done: the slaves' AL states
  ECAT_EV_LATE = 41,        // the guard sent a cycle for a late servo thread; a: lateness us, b: suppressed since
  ECAT_EV_SHIFT = 42,       // the automatic SYNC0 shift changed; a: shift ns, b: turn-around cycles
  ECAT_EV_TAKE_DOWN = 43,   // take-down set (a 1: outputs zero, slaves to PREOP) or cleared (a 0)
  // long-term monitoring (ecat_monitor_core.h); a code is kind << 8 | port
  ECAT_EV_MON_DC = 50,      // a DC slave's period summary; a: largest |system time difference| ns, b: samples
  ECAT_EV_MON_DC_OVER = 51,  // a: |system time difference| ns beyond the limit, b: the limit ns
  ECAT_EV_MON_ONSET = 52,   // a counter grew after being quiet; a: code, b: growth
  ECAT_EV_MON_SUM = 53,     // a counter's growth in the period; a: code, b: growth
  ECAT_EV_MON_WC = 54,      // master: cycles in the period with the working counter a: zero, b: incomplete
  ECAT_EV_MON_START = 55,   // the monitoring started (after activation); a: bit 0 the master's frame statistics are read
  ECAT_EV_MON_WATCH = 56,   // what is monitored, after a period's summaries (and once soon after the start);
                            // slave: position or -1 (the master); a: slave: bit i the counter of index i
                            // (ecat_monitor_core.c code_of), bit 18 the DC clock; master: bit 0 the working
                            // counter, bit 1 the lost frames; b: the period's length in s (0: none ended yet)
};

typedef struct {
  uint64_t seq;      // index + 1 once written; 0 while being written
  uint64_t time_ns;  // wall clock (CLOCK_REALTIME)
  uint16_t type;
  int16_t slave;
  uint32_t a;
  uint32_t b;
  uint32_t pad;
} ecat_event_t;

// One of the master's messages.
typedef struct {
  uint64_t seq;       // index + 1 once written; 0 while being written
  uint64_t time_ns;   // wall clock (CLOCK_REALTIME)
  int32_t level;      // syslog level: 3 error, 4 warning, 5 notice, 6 info
  uint32_t pad;
  char text[ECAT_TEXT_LEN];  // without the trailing newline, NUL-terminated
} ecat_text_t;

typedef struct {
  uint32_t magic;
  uint32_t version;
  uint32_t n;            // ECAT_EVENTS_N
  uint32_t record_size;  // sizeof(ecat_event_t)
  uint64_t start_ns;     // when the component loaded
  uint64_t next;         // index of the next record (atomic)
  uint32_t period_ns;    // the servo period, once known
  uint32_t pid;
  char config[256];      // the configuration file
  ecat_event_t ev[ECAT_EVENTS_N];
  // version 2: the master's messages
  uint64_t text_next;    // index of the next message (atomic)
  uint32_t texts_n;      // ECAT_TEXTS_N
  uint32_t text_size;    // sizeof(ecat_text_t)
  ecat_text_t tx[ECAT_TEXTS_N];
} ecat_events_t;

/// Rate limit for frequent events: at most one per second, counting the
/// ones left out.
typedef struct {
  uint64_t last_ns;
  uint32_t suppressed;
} ecat_events_limit_t;

/// Open the recorder file at path (the old one becomes path.prev).
/// Returns NULL (with errno) if it cannot; the component runs without.
ecat_events_t *ecat_events_open(const char *path, const char *config);
void ecat_events_close(ecat_events_t *log);

/// Set up a recorder in memory the caller owns (for tests).
void ecat_events_init(ecat_events_t *log, const char *config);

/// Add an event. log may be NULL (no recorder).
void ecat_events_add(ecat_events_t *log, int type, int slave, uint32_t a, uint32_t b);

/// Add one of the master's messages (a trailing newline is dropped, a long
/// one cut). Safe in the servo thread. log may be NULL.
void ecat_events_text(ecat_events_t *log, int level, const char *text);

/// Add an event at most once a second; b becomes the number left out since.
void ecat_events_add_limited(ecat_events_t *log, ecat_events_limit_t *lim, int type, int slave, uint32_t a);

/// What was last recorded of the master and of a slave, to record changes.
typedef struct {
  int known;
  unsigned link_up, al_states, responding, wc_state;
} ecat_events_master_t;

typedef struct {
  int known;
  unsigned al_state, online, operational, dc_sync_failed;
} ecat_events_slave_t;

/// Record what changed in the master's state since last time.
void ecat_events_master(ecat_events_t *log, ecat_events_master_t *last, unsigned link_up, unsigned al_states,
    unsigned responding);
/// Record a change of the domain's working counter state.
void ecat_events_wc(ecat_events_t *log, ecat_events_master_t *last, unsigned wc_state);
/// Record what changed in a slave's state since last time.
void ecat_events_slave(ecat_events_t *log, ecat_events_slave_t *last, int position, unsigned al_state, unsigned online,
    unsigned operational, unsigned dc_sync_failed);

/// Wall clock in ns.
uint64_t ecat_events_now(void);

#endif
