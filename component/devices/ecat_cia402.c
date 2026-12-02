//
//    ecat: the cia402 profile, for CiA 402 (ETG.6010) drives.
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
/// @brief The cia402 profile: the CiA 402 state machine and scaled pins.
///
/// The profile owns the drive's control and status words, modes of
/// operation, target and actual position and velocity, and error code.
/// Their entries are `use: profile` in ethercat.yaml; the slave's other
/// entries get ordinary pins from the generic driver.
///
/// The pins follow the cia402 HAL component (hal-cia402), so that a HAL
/// file that used lcec and cia402 needs few changes.
///
/// Safety, in every cycle of the servo thread:
/// - The drive is enabled only while `enable` is true, and only in the mode
///   from the configuration (if the drive reports its mode).
/// - Until the drive is in "Operation enabled", the target position is the
///   actual position (CSP) or the target velocity 0 (CSV), so it does not
///   move when it is enabled.
/// - If the drive faults, leaves "Operation enabled" by itself, does not
///   get there within `enable-timeout-ms`, the bus stops exchanging data,
///   the master's DC sync check for the drive timed out (its SYNC0 runs on
///   an unsynchronized clock), the `watchdog` pin stops changing, or the
///   command is not a finite
///   number (NaN or infinite), the drive is shut down and
///   `drv-fault` is set. It stays shut down until `enable` goes false;
///   `fault-reason` says why.
///
/// Profile velocity (PV), for a drive that is not a joint, such as a
/// spindle: the drive ramps to `velocity-cmd` itself. When the drive is to
/// stop running (enable false, or a shutdown), it is first halted
/// (control word bit 8) with its own deceleration, and switched off when
/// it reports zero speed or after `stop-timeout-ms`, instead of coasting.
///
/// Profile position (PP), for positioning that is not a joint: the drive
/// moves to `pp-target` on a rising edge of `pp-start`, with the set-point
/// handshake done here.
///
/// Changing modes (`opmode-cmd`, among the file's `mode` and `modes`): a
/// running drive is stopped first (halted in PV and PP), then 0x6060 is
/// written and 0x6061 must follow within a second, and the new mode starts
/// from the actual values: CSP follows `pos-cmd` only once it is within
/// SYNC_COUNTS of the actual position, CSV only once `velocity-cmd` is 0.
///
/// Homing by the drive's own method (HM), when the file allows mode `hm`:
/// a rising edge of `index-enable` (from LinuxCNC's motion, homing on an
/// index pulse) or of `home` switches the drive to HM, starts it, waits for
/// "homing attained" and "target reached", and switches it back with the
/// target at the actual position. In PV and PP the drive is halted first,
/// as for a mode change, and after homing CSP follows `pos-cmd` again only
/// once it is within SYNC_COUNTS of the new position. Started by `index-enable`, `pos-fb`
/// follows `pos-cmd` while the drive homes, so that motion sees no
/// following error, and `index-enable` is cleared at the end: `pos-fb`
/// then jumps to the drive's new position, as an encoder's count does at
/// its index. A homing error or timeout shuts the drive down.
///
/// A gantry (`home-group`): drives with the same group number, not 0, are
/// the sides of one axis that LinuxCNC homes together (one negative
/// HOME_SEQUENCE). Their homing is coupled as LinuxCNC couples a sequence's
/// joints, as far as it can be while each drive moves on its own: a side in
/// HM waits until all are (at most PEER_WAIT_NS), so that they start in the
/// same cycle or the next; a side whose homing fails, or that is shut down
/// or disabled while it homes, stops the others' homing (`fault-reason` 15);
/// and with `home-max-twist` the sides are stopped when they are further
/// apart than that, each counted from where its homing began (`home-moved`,
/// signed, in machine units; `fault-reason` 14). The sides are searched
/// among the master's slaves, so they may be axes of one drive or of
/// several. What LinuxCNC does and this cannot: slow the other sides down
/// when the first finds its switch.
///
/// Zero at start (`cia402.zero-at-start`): positions count from where the
/// drive stands when the bus first reaches OP, for drives that keep their
/// position from an earlier run. The drive's position at that moment is
/// kept in `pos-zero` (counts) and taken off `pos-fb` and added to the
/// drive's target, so `pos-fb` starts at 0; nothing is written to the
/// drive. `drv-actual-position` and `drv-target-position` stay the drive's
/// own counts. Homing by the drive sets `pos-zero` back to 0, since the
/// drive's position is then the homed one.
///
/// Feedforward in CSP (`cia402.feedforward`, with 0x60B1 velocity offset
/// and/or 0x60B2 torque offset in the process data): the profile works out
/// the command's velocity and acceleration from `pos-cmd`, cycle by cycle
/// (the step since the last cycle, over the period), and writes
/// `ff-velocity-gain` x velocity x `velo-scale` to 0x60B1 and
/// `ff-torque-per-accel` x acceleration (% of rated torque, in per mille,
/// within +-`ff-torque-max`) to 0x60B2, so that the drive's loop need not
/// lag to find them. They come from the same stream as the target, so they
/// are always in step with it. Both are 0 unless the drive follows
/// `pos-cmd` in CSP in "Operation enabled"; the first cycle of following
/// (after enabling, a mode change or homing) starts from velocity 0, and
/// the second from acceleration 0, so they never kick. The drive must be
/// told to use them (a vendor setting).

#include "ecat_cia402.h"

#include <errno.h>
#include <math.h>
#include <stdint.h>

#include "lcec_generic.h"

// CiA 402 objects
#define OBJ_ERROR_CODE 0x603F
#define OBJ_CONTROLWORD 0x6040
#define OBJ_STATUSWORD 0x6041
#define OBJ_MODES 0x6060
#define OBJ_MODES_DISPLAY 0x6061
#define OBJ_ACTUAL_POSITION 0x6064
#define OBJ_ACTUAL_VELOCITY 0x606C
#define OBJ_TARGET_POSITION 0x607A
#define OBJ_TARGET_VELOCITY 0x60FF
#define OBJ_PROFILE_VELOCITY 0x6081
#define OBJ_VELOCITY_OFFSET 0x60B1
#define OBJ_TORQUE_OFFSET 0x60B2

#define MODE_PP 1
#define MODE_PV 3
#define MODE_CSP 8
#define MODE_CSV 9
#define MODE_HOMING 6
#define MODE_BIT(m) (1u << (m))

// Control words (ETG.6010 table 3)
#define CW_DISABLE_VOLTAGE 0x0000
#define CW_SHUTDOWN 0x0006
#define CW_SWITCH_ON 0x0007
#define CW_ENABLE_OPERATION 0x000F
#define CW_FAULT_RESET 0x0080
#define CW_HALT 0x0100
#define SW_SPEED_ZERO 0x1000  // in PV
// The status word answers a new control word or target this many cycles
// later, so a status bit is not taken as the answer before. Two cycles when
// SYNC0 falls after the frame has reached the drive (the frame of cycle n
// is used at SYNC0 in cycle n, and the answer comes with the frame of cycle
// n + 1, read in cycle n + 2); master.dc.sync0-shift-ns: auto places SYNC0
// so (ecat.0.turnaround-cycles = 2). Three cycles means a configuration
// error, such as SYNC0 before the frame: then status bits can be taken
// one cycle too early.
//
// To be confirmed in use (2026-11-09): two cycles is a choice, measured
// only with 0x6061 on ECT60 drives. A drive may need longer to update
// status bits such as "target reached" or "speed zero" (a slower internal
// cycle). If use shows that, allow or use more: a per-drive parameter, or
// a larger value here.
#define STATUS_CYCLES 2
#define CW_NEW_SET_POINT 0x0010       // PP
#define CW_CHANGE_IMMEDIATELY 0x0020  // PP
#define CW_RELATIVE 0x0040            // PP
#define SW_SET_POINT_ACK 0x1000       // in PP
#define PP_START_CYCLES 6             // PP: cycles after the acknowledge to wait for target reached to clear
#define PP_RETRIES 2                  // PP: set-points given again when the drive does not start
// After a mode change into CSP, pos-cmd is followed once it is this close
// to the actual position, in counts
#define SYNC_COUNTS 10

// States, from the status word; the value of the cia-state pin.
enum {
  ST_UNKNOWN = -1,
  ST_NOT_READY = 0,
  ST_SWITCH_ON_DISABLED,
  ST_READY_TO_SWITCH_ON,
  ST_SWITCHED_ON,
  ST_OPERATION_ENABLED,
  ST_QUICK_STOP_ACTIVE,
  ST_FAULT_REACTION_ACTIVE,
  ST_FAULT,
};

// Why the drive was shut down; the value of the fault-reason pin.
enum {
  WHY_NONE = 0,
  WHY_DRIVE_FAULT,       // the drive is in Fault
  WHY_BUS,               // no valid process data (working counter, slave not OP)
  WHY_ENABLE_TIMEOUT,    // "Operation enabled" not reached in time
  WHY_LEFT_ENABLED,      // the drive left "Operation enabled" by itself
  WHY_WATCHDOG,          // the watchdog pin stopped changing
  WHY_WRONG_MODE,        // the drive does not report the mode, or a mode change failed
  WHY_BAD_COMMAND,       // pos-cmd or velocity-cmd is not a finite number
  WHY_HOMING_ERROR,      // the drive reports a homing error
  WHY_HOMING_TIMEOUT,    // homing not done within home-timeout-ms
  WHY_PP_TIMEOUT,        // a PP move not done within pp-timeout-ms
  WHY_DC_SYNC,           // the master's DC sync check timed out: SYNC0 on an unsynchronized clock
  WHY_HOMING_TRAVEL,     // the drive moved more than home-max-travel while homing
  WHY_FOLLOWING_ERROR,   // CSP: |pos-cmd - pos-fb| above ferror-max (the workbench's check)
  WHY_HOMING_TWIST,      // home-group: the sides moved apart by more than home-max-twist while homing
  WHY_HOMING_PEER,       // home-group: another side's homing failed, or it did not start
};

// Profile position (PP): the set-point handshake.
enum {
  PP_IDLE = 0,  // no move since enable
  PP_SET,       // new set-point (bit 4) given, waiting for acknowledge (bit 12)
  PP_RETRY,     // the drive acknowledged but did not start: waiting for the acknowledge to go
  PP_MOVING,    // acknowledged; waiting for target reached
  PP_DONE,      // at the target
};

// Changing modes (opmode-cmd).
enum {
  MC_RUN = 0,  // in the active mode
  MC_STOP,     // stopping the drive in the old mode
  MC_SWITCH,   // the new mode written, waiting for 0x6061 to follow
};

// Homing, by the drive's method (HM).
enum {
  HS_IDLE = 0,
  HS_STOP,     // PV, PP: halted, waiting for the drive to stand still
  HS_TO_HM,    // 0x6060 = 6 written, waiting for 0x6061 to follow
  HS_HOMING,   // started (control word bit 4), waiting for the result
  HS_BACK,     // back to the cyclic mode, waiting for 0x6061 to follow
  HS_AGAIN,    // home-enable-again: down to "Switched on", then enabled again
};

#define MODE_CHANGE_NS 1000000000LL  // a mode change must be done within this
#define HOMING_SETTLE_NS 20000000LL  // see the homing result no earlier, unless homing was seen
#define PEER_WAIT_NS 2000000000LL    // home-group: how long a side in HM waits for the others to start
#define MAX_PEERS 8                  // home-group: the other sides counted
#define SW_TARGET_REACHED 0x0400
#define SW_HOMING_ATTAINED 0x1000
#define SW_HOMING_ERROR 0x2000
#define CW_HOMING_START 0x0010

#define FAULT_RESET_NS 100000000LL  // how long fault reset is held at most

typedef struct {
  unsigned int os, bp;
  int mapped;
} obj_t;

typedef struct {
  // in
  hal_bool_t enable;
  hal_real_t pos_cmd;
  hal_real_t velocity_cmd;
  hal_bool_t fault_reset;
  hal_uint_t watchdog;
  // out
  hal_real_t pos_fb;
  hal_real_t velocity_fb;
  hal_bool_t drv_fault;
  hal_sint_t fault_reason;
  hal_sint_t cia_state;
  hal_uint_t statusword;
  hal_uint_t controlword;
  hal_sint_t opmode;
  hal_sint_t opmode_display;
  hal_uint_t error_code;
  hal_sint_t drv_actual_position;
  hal_sint_t drv_actual_velocity;
  hal_sint_t drv_target_position;
  hal_sint_t drv_target_velocity;
  hal_bool_t stat_switchon_ready;
  hal_bool_t stat_switched_on;
  hal_bool_t stat_op_enabled;
  hal_bool_t stat_fault;
  hal_bool_t stat_voltage_enabled;
  hal_bool_t stat_quick_stop;
  hal_bool_t stat_switchon_disabled;
  hal_bool_t stat_warning;
  hal_bool_t stat_remote;
  hal_bool_t stat_target_reached;
  hal_bool_t opmode_no_mode;
  hal_bool_t opmode_homing;
  hal_bool_t opmode_cyclic_position;
  hal_bool_t opmode_cyclic_velocity;
  // homing, only with mode hm
  hal_bool_t index_enable;
  hal_bool_t home;
  hal_bool_t stat_homing;
  hal_bool_t stat_homed;
  hal_bool_t home_error;
  hal_real_t pos_actual;     // the drive's position, also while pos-fb follows pos-cmd
  hal_real_t home_travel;    // distance covered in this homing, machine units
  hal_real_t home_moved;     // where the drive is from where this homing began, machine units (signed)
  // PV only
  hal_bool_t at_speed;
  hal_bool_t zero_speed;
  // PP only
  hal_real_t pp_target;
  hal_real_t pp_velocity;
  hal_bool_t pp_start;
  hal_bool_t pp_relative;
  hal_bool_t pp_halt;
  hal_bool_t pp_done;
  // with more than one mode
  hal_sint_t opmode_cmd;
  // with zero-at-start
  hal_sint_t pos_zero;
  // feedforward, with 0x60B1 / 0x60B2 in the process data
  hal_real_t velocity_ff;   // machine units/s written (before velo-scale)
  hal_real_t torque_ff;     // % of rated torque written
  hal_real_t ff_velocity_gain;
  hal_real_t ff_torque_per_accel;
  hal_real_t ff_torque_max;
  // parameters
  hal_real_t pos_scale;
  hal_real_t velo_scale;
  hal_bool_t auto_fault_reset;
  hal_uint_t enable_timeout_ms;
  hal_uint_t watchdog_ms;
  hal_sint_t mode;  // read only: 8 CSP, 9 CSV
  hal_real_t ferror_max;  // CSP: shut down when |pos-cmd - pos-fb| is larger; 0: off
  hal_uint_t home_timeout_ms;
  hal_real_t home_max_travel;  // 0: no limit
  hal_bool_t home_hold;
  hal_uint_t home_group;     // drives with the same number (not 0) are the sides of one axis: they home together
  hal_real_t home_max_twist; // home-group: the most the sides may move apart while homing; 0: no limit
  hal_uint_t home_again_ms;  // home-enable-again: time enabled again, target held, before homing is done  // homing by `home` runs only while it stays true (a homing module's request)
  hal_uint_t stop_timeout_ms;
  hal_uint_t pp_timeout_ms;
  hal_bool_t pp_immediate;   // PP: "change set immediately" (bit 5) with every set-point; the ECT60 acknowledges and then does not move with it

  // process data
  obj_t error_code_o, controlword_o, statusword_o, modes_o, modes_display_o;
  obj_t actual_position_o, actual_velocity_o, target_position_o, target_velocity_o, profile_velocity_o;
  obj_t velocity_offset_o, torque_offset_o;

  // state
  int state;
  int bus_ok;
  int enable_old;
  int fault_reset_old;
  int blocked;          // shut down until enable goes false
  int was_enabled;      // the drive reached "Operation enabled" for this enable
  long long enable_ns;  // time since enable, until "Operation enabled"
  long long reset_ns;   // fault reset in progress, time left
  int reset_start;      // first cycle of a fault reset: bit 7 low
  rtapi_uint watchdog_old;
  long long watchdog_ns;
  unsigned int allowed; // the modes the file allows, bit n for mode n
  int active;           // the mode in use
  int mc;               // MC_*
  int mc_to;            // the mode being changed to
  long long mc_ns;
  int mc_cycles;
  int sync;             // after a mode change: not following the command yet
  int holding;          // CSP, running but not following pos-cmd: hold is the target
  int32_t hold;         // the position taken once when holding began, counts
  int can_home;         // mode hm is allowed
  int hs;               // HS_*
  long long hs_ns;      // time in this homing step
  int hs_seen;          // the drive was seen homing (not yet attained and reached)
  int hs_index;         // started by index-enable
  int hs_ok;            // the drive reported homing attained (stat-homed once it follows again)
  int hs_cycles;        // cycles in HS_STOP
  int32_t hs_last;      // the drive's position last cycle, counts (home-travel)
  int enable_again;     // cia402.home-enable-again
  int again_down;       // HS_AGAIN: still going down to "Ready to switch on", or waiting there
  int again_ready;      // HS_AGAIN: enabled again, holding for home-again-ms
  double home_speed;    // cia402.home-speed, counts/s; 0: not known
  int index_old, home_old;
  int hm_ready;         // home-group: in HM, waiting for the other sides to be so too
  int hs_failed;        // this homing failed (the other sides of its home-group are told once)
  int peer_failed;      // home-group: another side's homing failed
  lcec_slave_t *slave;  // home-group: the master's slaves are searched for the other sides
  long long stop_ns;    // PV, PP: time halting before switching off
  int stop_cycles;      // PV, PP: cycles halting
  int pp;               // PP_*
  long long pp_ns;      // PP: time of this move
  int pp_start_old;
  int pp_retries;       // PP: set-points given again because the drive did not start
  int pp_wait;          // PP: cycles left for target reached to clear after the acknowledge
  int pp_started;       // PP: the drive showed that it took the set-point
  int pp_pending;       // PP: a start not yet given to the drive
  int32_t pp_set;       // PP: the set-point given, counts
  uint32_t pp_vel;      // PP: its profile velocity
  int pp_rel;           // PP: relative
  int pp_halt_wait;     // PP: cycles until target reached answers the end of a halt
  int32_t pv_target;    // PV: the target velocity written last
  int zero_at_start;    // cia402.zero-at-start
  int zeroed;           // pos-zero has been taken
  int axis;             // the axis's number in the slave (cia402.axes)
  int ev_fault;         // the flight recorder has the drive's fault
  int ev_reason;        // the fault-reason the recorder has
  int32_t zero;         // counts taken off the drive's position
  int pv_wait;          // PV: cycles until "target reached" answers it
  int ff_cycles;        // feedforward: cycles following pos-cmd so far (0, 1, 2+)
  double ff_pos, ff_vel;  // feedforward: pos-cmd and velocity of the cycle before
  double ff_v0, ff_t0, ff_tmax;  // the file's feedforward values (modparams)
} cia402_t;

static const lcec_pindesc_t pins[] = {
    {HAL_BOOL, HAL_IN, offsetof(cia402_t, enable), "%s.enable"},
    {HAL_REAL, HAL_IN, offsetof(cia402_t, pos_cmd), "%s.pos-cmd"},
    {HAL_REAL, HAL_IN, offsetof(cia402_t, velocity_cmd), "%s.velocity-cmd"},
    {HAL_BOOL, HAL_IN, offsetof(cia402_t, fault_reset), "%s.fault-reset"},
    {HAL_UINT, HAL_IN, offsetof(cia402_t, watchdog), "%s.watchdog"},
    {HAL_REAL, HAL_OUT, offsetof(cia402_t, pos_fb), "%s.pos-fb"},
    {HAL_REAL, HAL_OUT, offsetof(cia402_t, velocity_fb), "%s.velocity-fb"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, drv_fault), "%s.drv-fault"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, fault_reason), "%s.fault-reason"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, cia_state), "%s.cia-state"},
    {HAL_UINT, HAL_OUT, offsetof(cia402_t, statusword), "%s.statusword"},
    {HAL_UINT, HAL_OUT, offsetof(cia402_t, controlword), "%s.controlword"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, opmode), "%s.opmode"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, opmode_display), "%s.opmode-display"},
    {HAL_UINT, HAL_OUT, offsetof(cia402_t, error_code), "%s.error-code"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, drv_actual_position), "%s.drv-actual-position"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, drv_actual_velocity), "%s.drv-actual-velocity"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, drv_target_position), "%s.drv-target-position"},
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, drv_target_velocity), "%s.drv-target-velocity"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_switchon_ready), "%s.stat-switchon-ready"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_switched_on), "%s.stat-switched-on"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_op_enabled), "%s.stat-op-enabled"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_fault), "%s.stat-fault"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_voltage_enabled), "%s.stat-voltage-enabled"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_quick_stop), "%s.stat-quick-stop"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_switchon_disabled), "%s.stat-switchon-disabled"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_warning), "%s.stat-warning"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_remote), "%s.stat-remote"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_target_reached), "%s.stat-target-reached"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, opmode_no_mode), "%s.opmode-no-mode"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, opmode_homing), "%s.opmode-homing"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, opmode_cyclic_position), "%s.opmode-cyclic-position"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, opmode_cyclic_velocity), "%s.opmode-cyclic-velocity"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_pindesc_t homing_pins[] = {
    {HAL_BOOL, HAL_IO, offsetof(cia402_t, index_enable), "%s.index-enable"},
    {HAL_BOOL, HAL_IN, offsetof(cia402_t, home), "%s.home"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_homing), "%s.stat-homing"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, stat_homed), "%s.stat-homed"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, home_error), "%s.home-error"},
    {HAL_REAL, HAL_OUT, offsetof(cia402_t, pos_actual), "%s.pos-actual"},
    {HAL_REAL, HAL_OUT, offsetof(cia402_t, home_travel), "%s.home-travel"},
    {HAL_REAL, HAL_OUT, offsetof(cia402_t, home_moved), "%s.home-moved"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_paramdesc_t homing_params[] = {
    {HAL_UINT, HAL_RW, offsetof(cia402_t, home_timeout_ms), "%s.home-timeout-ms"},
    {HAL_REAL, HAL_RW, offsetof(cia402_t, home_max_travel), "%s.home-max-travel"},
    {HAL_BOOL, HAL_RW, offsetof(cia402_t, home_hold), "%s.home-hold"},
    {HAL_UINT, HAL_RW, offsetof(cia402_t, home_again_ms), "%s.home-again-ms"},
    {HAL_UINT, HAL_RW, offsetof(cia402_t, home_group), "%s.home-group"},
    {HAL_REAL, HAL_RW, offsetof(cia402_t, home_max_twist), "%s.home-max-twist"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_pindesc_t pv_pins[] = {
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, at_speed), "%s.at-speed"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, zero_speed), "%s.zero-speed"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_pindesc_t pp_pins[] = {
    {HAL_REAL, HAL_IN, offsetof(cia402_t, pp_target), "%s.pp-target"},
    {HAL_BOOL, HAL_IN, offsetof(cia402_t, pp_start), "%s.pp-start"},
    {HAL_BOOL, HAL_IN, offsetof(cia402_t, pp_relative), "%s.pp-relative"},
    {HAL_BOOL, HAL_IN, offsetof(cia402_t, pp_halt), "%s.pp-halt"},
    {HAL_BOOL, HAL_OUT, offsetof(cia402_t, pp_done), "%s.pp-done"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

// only with 0x6081 in the process data
static const lcec_pindesc_t pp_velocity_pins[] = {
    {HAL_REAL, HAL_IN, offsetof(cia402_t, pp_velocity), "%s.pp-velocity"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_pindesc_t zero_pins[] = {
    {HAL_SINT, HAL_OUT, offsetof(cia402_t, pos_zero), "%s.pos-zero"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_pindesc_t mode_pins[] = {
    {HAL_SINT, HAL_IN, offsetof(cia402_t, opmode_cmd), "%s.opmode-cmd"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_pindesc_t ff_velocity_pins[] = {
    {HAL_REAL, HAL_OUT, offsetof(cia402_t, velocity_ff), "%s.velocity-ff"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_paramdesc_t ff_velocity_params[] = {
    {HAL_REAL, HAL_RW, offsetof(cia402_t, ff_velocity_gain), "%s.ff-velocity-gain"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_pindesc_t ff_torque_pins[] = {
    {HAL_REAL, HAL_OUT, offsetof(cia402_t, torque_ff), "%s.torque-ff"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_paramdesc_t ff_torque_params[] = {
    {HAL_REAL, HAL_RW, offsetof(cia402_t, ff_torque_per_accel), "%s.ff-torque-per-accel"},
    {HAL_REAL, HAL_RW, offsetof(cia402_t, ff_torque_max), "%s.ff-torque-max"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_paramdesc_t stop_params[] = {
    {HAL_UINT, HAL_RW, offsetof(cia402_t, stop_timeout_ms), "%s.stop-timeout-ms"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_paramdesc_t pp_params[] = {
    {HAL_UINT, HAL_RW, offsetof(cia402_t, pp_timeout_ms), "%s.pp-timeout-ms"},
    {HAL_BOOL, HAL_RW, offsetof(cia402_t, pp_immediate), "%s.pp-immediate"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static const lcec_paramdesc_t params[] = {
    {HAL_REAL, HAL_RW, offsetof(cia402_t, pos_scale), "%s.pos-scale"},
    {HAL_REAL, HAL_RW, offsetof(cia402_t, velo_scale), "%s.velo-scale"},
    {HAL_BOOL, HAL_RW, offsetof(cia402_t, auto_fault_reset), "%s.auto-fault-reset"},
    {HAL_UINT, HAL_RW, offsetof(cia402_t, enable_timeout_ms), "%s.enable-timeout-ms"},
    {HAL_UINT, HAL_RW, offsetof(cia402_t, watchdog_ms), "%s.watchdog-ms"},
    {HAL_SINT, HAL_RO, offsetof(cia402_t, mode), "%s.mode"},
    {HAL_REAL, HAL_RW, offsetof(cia402_t, ferror_max), "%s.ferror-max"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static void cia402_read(lcec_slave_t *slave, long period);
static void cia402_write(lcec_slave_t *slave, long period);

/// A drive's axes: one, or several (cia402.axes), each with its own
/// objects (index + n * 0x800), pins and state.
typedef struct {
  int n;
  cia402_t *axis[ECAT_CIA402_MAX_AXES];
} cia402_dev_t;

/// Find an object in the slave's process data and register it.
static int find(lcec_slave_t *slave, uint16_t index, obj_t *o) {
  const ec_sync_info_t *sm;
  unsigned int i, j;

  for (sm = slave->generic_sync_managers; sm != NULL && sm->index != 0xff; sm++) {
    for (i = 0; i < sm->n_pdos; i++) {
      for (j = 0; j < sm->pdos[i].n_entries; j++) {
        if (sm->pdos[i].entries[j].index == index && sm->pdos[i].entries[j].subindex == 0) {
          o->mapped = 1;
          return lcec_pdo_init(slave, index, 0, &o->os, &o->bp);
        }
      }
    }
  }
  o->mapped = 0;
  return 0;
}

/// Set up one axis: its objects at index + off, its pins with the prefix.
static int axis_init(lcec_slave_t *slave, cia402_t *d, const char *name, uint16_t off, int mode, unsigned int others) {
  int err;

  if (find(slave, OBJ_ERROR_CODE + off, &d->error_code_o) || find(slave, OBJ_CONTROLWORD + off, &d->controlword_o) ||
      find(slave, OBJ_STATUSWORD + off, &d->statusword_o) || find(slave, OBJ_MODES + off, &d->modes_o) ||
      find(slave, OBJ_MODES_DISPLAY + off, &d->modes_display_o) ||
      find(slave, OBJ_ACTUAL_POSITION + off, &d->actual_position_o) ||
      find(slave, OBJ_ACTUAL_VELOCITY + off, &d->actual_velocity_o) ||
      find(slave, OBJ_TARGET_POSITION + off, &d->target_position_o) ||
      find(slave, OBJ_TARGET_VELOCITY + off, &d->target_velocity_o) ||
      find(slave, OBJ_PROFILE_VELOCITY + off, &d->profile_velocity_o) ||
      find(slave, OBJ_VELOCITY_OFFSET + off, &d->velocity_offset_o) ||
      find(slave, OBJ_TORQUE_OFFSET + off, &d->torque_offset_o)) {
    return -EIO;
  }
  // ecat_config.c has checked these; a safety net
  if (!d->controlword_o.mapped || !d->statusword_o.mapped) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: cia402 needs 0x%04X and 0x%04X in the process data\n", name,
        OBJ_CONTROLWORD + off, OBJ_STATUSWORD + off);
    return -EINVAL;
  }
  // ecat_config.c has checked these too
  if (mode != MODE_CSP && mode != MODE_CSV && mode != MODE_PV && mode != MODE_PP) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: cia402 mode %d is not supported\n", name, mode);
    return -EINVAL;
  }
  if (others & ~(MODE_BIT(MODE_PP) | MODE_BIT(MODE_PV) | MODE_BIT(MODE_HOMING) | MODE_BIT(MODE_CSP) | MODE_BIT(MODE_CSV))) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: cia402 modes 0x%x are not supported\n", name, others);
    return -EINVAL;
  }
  d->allowed = MODE_BIT(mode) | others;
  d->can_home = (d->allowed & MODE_BIT(MODE_HOMING)) != 0;
  if ((d->allowed & (MODE_BIT(MODE_PV) | MODE_BIT(MODE_CSV))) && !d->target_velocity_o.mapped) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: PV and CSV need 0x60FF in the process data\n", name);
    return -EINVAL;
  }
  if ((d->allowed & (MODE_BIT(MODE_PP) | MODE_BIT(MODE_CSP))) &&
      (!d->target_position_o.mapped || !d->actual_position_o.mapped)) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: PP and CSP need 0x607A and 0x6064 in the process data\n", name);
    return -EINVAL;
  }
  // changing modes needs the mode and its display; ecat_config.c has checked this too
  if (others && (!d->modes_o.mapped || !d->modes_display_o.mapped)) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: changing modes needs 0x6060 and 0x6061 in the process data\n", name);
    return -EINVAL;
  }
  // 0x6060 not in the process data (such as StepperOnline A6's default PDOs
  // 0x1701/0x1B01): the mode is a setting of the slave (0x6060 in its
  // settings, written by the master in PREOP whenever it configures the
  // slave, as an ESI InitCmd is), which ecat_config.c has checked against
  // cia402.mode. Nothing is written here.

  if ((err = lcec_pin_newf_list(d, pins, name)) != 0) return err;
  if ((err = lcec_param_newf_list(d, params, name)) != 0) return err;
  if (d->can_home) {
    if ((err = lcec_pin_newf_list(d, homing_pins, name)) != 0) return err;
    if ((err = lcec_param_newf_list(d, homing_params, name)) != 0) return err;
  }
  if (d->allowed & MODE_BIT(MODE_PV)) {
    if ((err = lcec_pin_newf_list(d, pv_pins, name)) != 0) return err;
  }
  if (d->allowed & MODE_BIT(MODE_PP)) {
    if ((err = lcec_pin_newf_list(d, pp_pins, name)) != 0) return err;
    if (d->profile_velocity_o.mapped && (err = lcec_pin_newf_list(d, pp_velocity_pins, name)) != 0) return err;
    if ((err = lcec_param_newf_list(d, pp_params, name)) != 0) return err;
  }
  if (d->allowed & (MODE_BIT(MODE_PV) | MODE_BIT(MODE_PP))) {
    if ((err = lcec_param_newf_list(d, stop_params, name)) != 0) return err;
  }
  if (d->allowed & ~MODE_BIT(MODE_HOMING) & ~MODE_BIT(mode)) {
    if ((err = lcec_pin_newf_list(d, mode_pins, name)) != 0) return err;
  }
  if (d->zero_at_start && (err = lcec_pin_newf_list(d, zero_pins, name)) != 0) return err;
  if (d->velocity_offset_o.mapped) {
    if ((err = lcec_pin_newf_list(d, ff_velocity_pins, name)) != 0) return err;
    if ((err = lcec_param_newf_list(d, ff_velocity_params, name)) != 0) return err;
  }
  if (d->torque_offset_o.mapped) {
    if ((err = lcec_pin_newf_list(d, ff_torque_pins, name)) != 0) return err;
    if ((err = lcec_param_newf_list(d, ff_torque_params, name)) != 0) return err;
  }

  // after the parameters are made, which zeroes them
  hal_set_sint(d->mode, mode);
  d->active = mode;
  // (some of them exist only for the modes that need them)
  if (d->home_timeout_ms) hal_set_uint(d->home_timeout_ms, 60000);
  if (d->home_again_ms) hal_set_uint(d->home_again_ms, 200);
  if (d->stop_timeout_ms) hal_set_uint(d->stop_timeout_ms, 10000);
  if (d->pp_timeout_ms) hal_set_uint(d->pp_timeout_ms, 60000);
  hal_set_real(d->pos_scale, 1.0);
  hal_set_real(d->velo_scale, 1.0);
  hal_set_bool(d->auto_fault_reset, 1);
  hal_set_uint(d->enable_timeout_ms, 2000);
  hal_set_uint(d->watchdog_ms, 0);
  hal_set_real(d->ferror_max, 0.0);
  if (d->ff_velocity_gain) hal_set_real(d->ff_velocity_gain, d->ff_v0);
  if (d->ff_torque_per_accel) hal_set_real(d->ff_torque_per_accel, d->ff_t0);
  if (d->ff_torque_max) hal_set_real(d->ff_torque_max, d->ff_tmax);
  d->state = ST_UNKNOWN;
  return 0;
}

int ecat_cia402_init(int comp_id, lcec_slave_t *slave) {
  lcec_slave_modparam_t *p;
  cia402_dev_t *dev;
  const char *names[ECAT_CIA402_MAX_AXES];
  int err, a, n = 0, mode = MODE_CSP, zero = 0, again = 0;
  double home_speed = 0.0;
  unsigned int others = 0;
  double ff_v = 0.0, ff_t = 0.0, ff_tmax = ECAT_CIA402_FF_TORQUE_MAX_DEFAULT;

  if ((err = lcec_generic_init(comp_id, slave)) != 0) return err;

  for (p = slave->modparams; p != NULL && p->id != -1; p++) {
    if (p->id == ECAT_MP_CIA402_MODES) others = p->value.u32;
    if (p->id == ECAT_MP_CIA402_MODE) mode = p->value.u32;
    if (p->id == ECAT_MP_CIA402_ZERO_AT_START) zero = p->value.u32 != 0;
    if (p->id == ECAT_MP_CIA402_HOME_ENABLE_AGAIN) again = p->value.u32 != 0;
    if (p->id == ECAT_MP_CIA402_HOME_SPEED) home_speed = p->value.u32;
    if (p->id == ECAT_MP_CIA402_FF_VELOCITY) ff_v = p->value.flt;
    if (p->id == ECAT_MP_CIA402_FF_TORQUE) ff_t = p->value.flt;
    if (p->id == ECAT_MP_CIA402_FF_TORQUE_MAX) ff_tmax = p->value.flt;
    if (p->id == ECAT_MP_CIA402_AXIS) {
      // ecat_config.c has checked the count
      if (n >= ECAT_CIA402_MAX_AXES) {
        rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: more than %d axes\n", slave->name, ECAT_CIA402_MAX_AXES);
        return -EINVAL;
      }
      names[n++] = p->value.str;
    }
  }
  if (n == 0) names[n++] = slave->name;  // one axis, named after the slave

  dev = LCEC_HAL_ALLOCATE(cia402_dev_t);
  slave->profile_data = dev;
  slave->proc_read = cia402_read;
  slave->proc_write = cia402_write;
  for (a = 0; a < n; a++) {
    cia402_t *d = LCEC_HAL_ALLOCATE(cia402_t);
    d->zero_at_start = zero;
    d->enable_again = again;
    d->home_speed = home_speed;
    d->axis = a;
    d->slave = slave;
    d->ff_v0 = ff_v;
    d->ff_t0 = ff_t;
    d->ff_tmax = ff_tmax;
    if ((err = axis_init(slave, d, names[a], (uint16_t)(a * ECAT_CIA402_AXIS_OFFSET), mode, others)) != 0) return err;
    dev->axis[dev->n++] = d;
  }
  return 0;
}

static int decode_state(uint16_t sw) {
  if ((sw & 0x4F) == 0x00) return ST_NOT_READY;
  if ((sw & 0x4F) == 0x40) return ST_SWITCH_ON_DISABLED;
  if ((sw & 0x6F) == 0x21) return ST_READY_TO_SWITCH_ON;
  if ((sw & 0x6F) == 0x23) return ST_SWITCHED_ON;
  if ((sw & 0x6F) == 0x27) return ST_OPERATION_ENABLED;
  if ((sw & 0x6F) == 0x07) return ST_QUICK_STOP_ACTIVE;
  if ((sw & 0x4F) == 0x0F) return ST_FAULT_REACTION_ACTIVE;
  if ((sw & 0x4F) == 0x08) return ST_FAULT;
  return ST_UNKNOWN;
}

static int32_t clamp_s32(double v) {
  if (!(v > -2147483648.0)) return INT32_MIN;  // also NaN
  if (v > 2147483647.0) return INT32_MAX;
  return (int32_t)lrint(v);
}

// Parameters that exist only for some modes (homing, PV, PP): 0 if there is none,
// as when they were plain values that nothing set.
static rtapi_uint opt_uint(hal_uint_t p) { return p ? hal_get_uint(p) : 0; }
static rtapi_bool opt_bool(hal_bool_t p) { return p ? hal_get_bool(p) : 0; }
static double opt_real(hal_real_t p) { return p ? hal_get_real(p) : 0; }
static double scale_or_one(double s) { return (s > -1e-20 && s < 1e-20) ? 1.0 : s; }

// Positions with pos-zero: wrapping as the drive's 32-bit counter does.
static int32_t from_drive(cia402_t *d, int32_t counts) { return (int32_t)((uint32_t)counts - (uint32_t)d->zero); }
static int32_t to_drive(cia402_t *d, int32_t counts) { return (int32_t)((uint32_t)counts + (uint32_t)d->zero); }

static void axis_read(lcec_slave_t *slave, cia402_t *d) {
  uint8_t *pd = slave->master->process_data;
  uint16_t sw;
  int8_t md = 0;

  d->bus_ok = slave->master->domain_state.wc_state == EC_WC_COMPLETE && slave->state.operational;
  sw = EC_READ_U16(&pd[d->statusword_o.os]);
  d->state = d->bus_ok ? decode_state(sw) : ST_UNKNOWN;

  hal_set_uint(d->statusword, sw);
  hal_set_sint(d->cia_state, d->state);
  hal_set_bool(d->stat_switchon_ready, (sw >> 0) & 1);
  hal_set_bool(d->stat_switched_on, (sw >> 1) & 1);
  hal_set_bool(d->stat_op_enabled, (sw >> 2) & 1);
  hal_set_bool(d->stat_fault, (sw >> 3) & 1);
  hal_set_bool(d->stat_voltage_enabled, (sw >> 4) & 1);
  hal_set_bool(d->stat_quick_stop, (sw >> 5) & 1);
  hal_set_bool(d->stat_switchon_disabled, (sw >> 6) & 1);
  hal_set_bool(d->stat_warning, (sw >> 7) & 1);
  hal_set_bool(d->stat_remote, (sw >> 9) & 1);

  if (d->modes_display_o.mapped) {
    md = EC_READ_S8(&pd[d->modes_display_o.os]);
    hal_set_sint(d->opmode_display, md);
  }
  hal_set_bool(d->opmode_no_mode, md == 0);
  hal_set_bool(d->opmode_homing, md == MODE_HOMING);
  hal_set_bool(d->opmode_cyclic_position, md == MODE_CSP);
  hal_set_bool(d->opmode_cyclic_velocity, md == MODE_CSV);
  hal_set_bool(d->stat_target_reached, (md == MODE_CSP || md == MODE_CSV || md == MODE_PV || md == MODE_PP) && ((sw >> 10) & 1));
  if (d->zero_speed != NULL) {
    int pv = d->state == ST_OPERATION_ENABLED && d->active == MODE_PV && (!d->modes_display_o.mapped || md == MODE_PV);
    hal_set_bool(d->zero_speed, pv && (sw & SW_SPEED_ZERO));
    // at-speed only while running at the command, see cia402_write
    if (!pv) hal_set_bool(d->at_speed, 0);
  }

  if (d->error_code_o.mapped) hal_set_uint(d->error_code, EC_READ_U16(&pd[d->error_code_o.os]));
  if (d->actual_position_o.mapped) {
    hal_set_sint(d->drv_actual_position, EC_READ_S32(&pd[d->actual_position_o.os]));
    if (d->zero_at_start && !d->zeroed && d->bus_ok) {
      d->zero = hal_get_sint(d->drv_actual_position);
      d->zeroed = 1;
    }
    // with zero-at-start, 0 until the position is taken
    hal_set_real(d->pos_fb, d->zero_at_start && !d->zeroed ? 0 : from_drive(d, hal_get_sint(d->drv_actual_position)) / scale_or_one(hal_get_real(d->pos_scale)));
    if (d->pos_zero != NULL) hal_set_sint(d->pos_zero, d->zero);
  }
  if (d->pos_actual != NULL) hal_set_real(d->pos_actual, hal_get_real(d->pos_fb));
  // homing for motion: no following error until index-enable is cleared
  if (d->hs != HS_IDLE && d->hs_index) hal_set_real(d->pos_fb, hal_get_real(d->pos_cmd));
  if (d->actual_velocity_o.mapped) {
    hal_set_sint(d->drv_actual_velocity, EC_READ_S32(&pd[d->actual_velocity_o.os]));
    hal_set_real(d->velocity_fb, hal_get_sint(d->drv_actual_velocity) / scale_or_one(hal_get_real(d->velo_scale)));
  }

  // the flight recorder: the drive's faults, and the profile shutting it down
  {
    int faulted = d->state == ST_FAULT || d->state == ST_FAULT_REACTION_ACTIVE;
    if (faulted && !d->ev_fault) lcec_event(slave, ECAT_EV_DRIVE_FAULT, hal_get_uint(d->error_code), sw);
    if (!faulted && d->ev_fault && d->bus_ok) lcec_event(slave, ECAT_EV_DRIVE_CLEAR, 0, d->axis);
    if (faulted || d->bus_ok) d->ev_fault = faulted;
    if (hal_get_sint(d->fault_reason) != d->ev_reason) {
      if (hal_get_sint(d->fault_reason)) lcec_event(slave, ECAT_EV_DRIVE_BLOCK, hal_get_sint(d->fault_reason), d->axis);
      d->ev_reason = hal_get_sint(d->fault_reason);
    }
  }
}

static void cia402_read(lcec_slave_t *slave, long period) {
  cia402_dev_t *dev = slave->profile_data;
  int a;

  lcec_generic_read(slave, period);
  for (a = 0; a < dev->n; a++) axis_read(slave, dev->axis[a]);
}

/// PV, PP: whether the drive stands still (zero speed in PV, target
/// reached, which while halted means standing still, in PP); other modes
/// hold their targets and count as still.
static int standing_still(cia402_t *d) {
  uint16_t sw = hal_get_uint(d->statusword);
  return d->active == MODE_PV ? (sw & SW_SPEED_ZERO) != 0 : d->active == MODE_PP ? (sw & SW_TARGET_REACHED) != 0 : 1;
}

static void block(cia402_t *d, int why) {
  if (!d->blocked) {
    d->blocked = 1;
    hal_set_sint(d->fault_reason, why);
  }
}

/// Homing: the distance the drive covers (home-travel), and the limit on
/// it (home-max-travel). Both ways count. A step the drive cannot have
/// moved in one cycle is it setting its position at home, not a move, and
/// is left out: with home-speed, a step of more than twice what that speed
/// covers in a cycle (and 2 counts); without it, a step of more than half
/// the limit. Returns 1 when the limit is passed.
static int homing_travel(cia402_t *d, long period) {
  int32_t now = hal_get_sint(d->drv_actual_position);
  double max = opt_real(d->home_max_travel), twist = opt_real(d->home_max_twist);
  int32_t diff = (int32_t)((uint32_t)now - (uint32_t)d->hs_last);
  double counts = fabs((double)diff);
  double scale = scale_or_one(hal_get_real(d->pos_scale));
  double step = counts / fabs(scale);

  d->hs_last = now;
  if (d->home_speed > 0 ? counts > 2.0 * d->home_speed * (double)period * 1e-9 + 2.0
                        : ((max > 0 && step > max / 2) || (twist > 0 && step > twist / 2))) {
    return 0;
  }
  hal_set_real(d->home_travel, hal_get_real(d->home_travel) + step);
  // home-moved: signed and in machine units, so that the sides of a gantry
  // (one of them perhaps with a negative pos-scale) compare
  hal_set_real(d->home_moved, hal_get_real(d->home_moved) + diff / scale);
  return max > 0 && hal_get_real(d->home_travel) > max;
}

/// The other sides of this axis's home-group (the drives of a gantry's
/// joints, which LinuxCNC homes together: the same negative HOME_SEQUENCE),
/// among the master's slaves. Returns how many; none without a group.
static int home_peers(cia402_t *d, cia402_t **out) {
  rtapi_uint g = opt_uint(d->home_group);
  lcec_slave_t *s;
  int n = 0, a;

  if (g == 0) return 0;
  for (s = d->slave->master->first_slave; s != NULL; s = s->next) {
    cia402_dev_t *dev;
    if (s->proc_read != cia402_read || s->profile_data == NULL) continue;
    dev = s->profile_data;
    for (a = 0; a < dev->n; a++) {
      cia402_t *p = dev->axis[a];
      if (p != d && p->can_home && opt_uint(p->home_group) == g && n < MAX_PEERS) out[n++] = p;
    }
  }
  return n;
}

/// Homing of one side of a home-group failed or was abandoned: the other
/// sides are told once, and stop their homing too (as LinuxCNC aborts every
/// joint of a sequence).
static void homing_lost(cia402_t *d) {
  cia402_t *peers[MAX_PEERS];
  int i, n;

  if (d->hs_failed) return;
  d->hs_failed = 1;
  n = home_peers(d, peers);
  for (i = 0; i < n; i++) peers[i]->peer_failed = 1;
}

/// home-group: whether the sides are further apart than home-max-twist,
/// each measured from where its homing began (home-moved). A side that is
/// done keeps its home-moved, so a side that goes on alone is stopped too.
static int homing_twisted(cia402_t *d, cia402_t **peers, int n) {
  double max = opt_real(d->home_max_twist);
  int i;

  if (max <= 0) return 0;
  for (i = 0; i < n; i++) {
    if (fabs(hal_get_real(d->home_moved) - hal_get_real(peers[i]->home_moved)) > max) return 1;
  }
  return 0;
}

/// Homing failed (a homing error, home-timeout-ms, home-max-travel).
/// Started by a homing module (home with home-hold), only the homing is
/// stopped: home-error tells the module, which ends LinuxCNC's homing, and
/// the drive goes back to its mode, enabled. Otherwise the drive is shut
/// down: motion, waiting on index-enable, learns of it only by the fault.
static void homing_failed(cia402_t *d, int why) {
  hal_set_bool(d->home_error, 1);
  homing_lost(d);
  if (!d->hs_index && opt_bool(d->home_hold)) {
    d->hs = HS_BACK;
    d->hs_ns = 0;
    d->hs_ok = 0;
  } else {
    block(d, why);
  }
}

/// Homing has ended, in the mode it began in: index-enable is cleared and
/// the drive follows its command again, from its new position. stat-homed
/// comes now, not at "homing attained": a homing module (HOMEMOD) starts
/// its final move on it, and the drive must follow by then.
static void homing_done(cia402_t *d) {
  d->hs = HS_IDLE;
  if (d->hs_ok) hal_set_bool(d->stat_homed, 1);
  d->hs_ok = 0;
  if (d->hs_index) hal_set_bool(d->index_enable, 0);
  d->index_old = 0;
  // the drive's position is the homed one now
  d->zero = 0;
  // the position has changed: CSP must not jump to an old command
  if (d->active == MODE_CSP) d->sync = 1;
}

/// Homing: start, follow and end it; called while the drive may run.
/// Returns the control word bits to add.
static uint16_t homing(cia402_t *d, int run, uint16_t sw, long period) {
  int index = hal_get_bool(d->index_enable), home = hal_get_bool(d->home);
  int index_edge = index && !d->index_old;
  int home_edge = home && !d->home_old;
  uint16_t bits = 0;
  int gave_up, n, i;
  cia402_t *peers[MAX_PEERS];

  d->index_old = index;
  d->home_old = home;
  if (!run || (d->state != ST_OPERATION_ENABLED &&
               !(d->hs == HS_AGAIN && (d->state == ST_SWITCHED_ON || d->state == ST_READY_TO_SWITCH_ON)))) {
    // disabled or shut down: homing is abandoned, the mode goes back
    if (d->hs != HS_IDLE) homing_lost(d);
    d->hs = HS_IDLE;
    d->hm_ready = 0;
    d->hs_ok = 0;
    hal_set_bool(d->stat_homing, 0);
    return 0;
  }
  d->hs_ns += period;
  if ((d->hs == HS_TO_HM || d->hs == HS_HOMING || d->hs == HS_BACK) && homing_travel(d, period)) {
    homing_failed(d, WHY_HOMING_TRAVEL);
  }
  // the starter gave up: motion cleared index-enable, or with home-hold
  // a homing module dropped home (it aborted)
  gave_up = d->hs_index ? !index : (opt_bool(d->home_hold) && !home);
  n = home_peers(d, peers);
  // home-group: another side failed; or, once the sides have all started,
  // they moved too far apart
  if (!d->blocked && d->hs != HS_IDLE && !d->hs_failed) {
    if (d->peer_failed) {
      homing_failed(d, WHY_HOMING_PEER);
    } else if (d->hs >= HS_HOMING && homing_twisted(d, peers, n)) {
      homing_failed(d, WHY_HOMING_TWIST);
    }
  }
  if (!d->blocked) switch (d->hs) {
    case HS_IDLE:
      if (index_edge || home_edge) {
        // a running PV or PP drive is halted first
        d->hs = (d->active == MODE_PV || d->active == MODE_PP) ? HS_STOP : HS_TO_HM;
        d->hs_ns = 0;
        d->hs_cycles = 0;
        d->hs_index = index_edge;
        d->hs_ok = 0;
        hal_set_bool(d->stat_homed, 0);
        hal_set_bool(d->home_error, 0);
        hal_set_real(d->home_travel, 0);
        hal_set_real(d->home_moved, 0);
        d->hs_last = hal_get_sint(d->drv_actual_position);
        d->hs_failed = 0;
        d->peer_failed = 0;
        d->hm_ready = 0;
      }
      if (d->hs != HS_STOP) break;
      // fall through
    case HS_STOP:
      // the status word answers the halt only after STATUS_CYCLES
      d->hs_cycles++;
      bits = CW_HALT;
      if (gave_up) {
        d->hs = HS_IDLE;  // the starter gave up; the mode was not changed
        bits = 0;
      } else if (d->hs_cycles > STATUS_CYCLES && standing_still(d)) {
        d->hs = HS_TO_HM;
        d->hs_ns = 0;
        d->hs_last = hal_get_sint(d->drv_actual_position);  // travel counts from here
      } else if (opt_uint(d->stop_timeout_ms) != 0 && d->hs_ns > (long long)opt_uint(d->stop_timeout_ms) * 1000000LL) {
        block(d, WHY_WRONG_MODE);
      }
      break;
    case HS_TO_HM:
      if (gave_up) {
        d->hs = HS_BACK;  // the starter gave up
        d->hs_ns = 0;
      } else if (hal_get_sint(d->opmode_display) == MODE_HOMING) {
        // home-group: the sides start together, once each is in HM (or
        // has started this cycle), as LinuxCNC starts a sequence's joints
        int all = 1;
        d->hm_ready = 1;
        for (i = 0; i < n; i++) all = all && (peers[i]->hm_ready || peers[i]->hs == HS_HOMING);
        if (all) {
          d->hs = HS_HOMING;
          d->hs_ns = 0;
          d->hs_seen = 0;
          bits = CW_HOMING_START;
        } else if (d->hs_ns > PEER_WAIT_NS) {
          homing_failed(d, WHY_HOMING_PEER);
        }
      } else if (d->hs_ns > MODE_CHANGE_NS) {
        block(d, WHY_WRONG_MODE);
      }
      break;
    case HS_HOMING:
      bits = CW_HOMING_START;
      if (gave_up) {
        d->hs = HS_BACK;  // the starter gave up; bit 4 low interrupts homing
        d->hs_ns = 0;
        bits = 0;
      } else if (sw & SW_HOMING_ERROR) {
        homing_failed(d, WHY_HOMING_ERROR);
        bits = 0;
      } else if ((sw & (SW_HOMING_ATTAINED | SW_TARGET_REACHED)) != (SW_HOMING_ATTAINED | SW_TARGET_REACHED)) {
        d->hs_seen = 1;
        if (opt_uint(d->home_timeout_ms) != 0 && d->hs_ns > (long long)opt_uint(d->home_timeout_ms) * 1000000LL) {
          homing_failed(d, WHY_HOMING_TIMEOUT);
          bits = 0;
        }
      } else if (d->hs_seen || d->hs_ns >= HOMING_SETTLE_NS) {
        // attained and reached: a drive that keeps these bits from an
        // earlier homing gets HOMING_SETTLE_NS to clear them
        d->hs_ok = 1;
        d->hs = HS_BACK;
        d->hs_ns = 0;
        bits = 0;
      }
      break;
    case HS_BACK:
      if (hal_get_sint(d->opmode_display) == d->active) {
        if (d->enable_again) {
          // the drive is to be enabled again before it follows: down to
          // "Ready to switch on" (axis_write's control word), up again,
          // and home-again-ms enabled with the target held
          d->hs = HS_AGAIN;
          d->hs_ns = 0;
          d->again_down = 1;
          d->again_ready = 0;
        } else {
          homing_done(d);
        }
      } else if (d->hs_ns > MODE_CHANGE_NS) {
        block(d, WHY_WRONG_MODE);
      }
      break;
    case HS_AGAIN:
      // Down to "Ready to switch on" (as machine off), up again, then
      // enabled with the target held for home-again-ms before homing is
      // done: an ECT60 enabled again after torque homing kept an offset of
      // 27 and 47 counts between its target and where it stood when the
      // final move followed at once (2026-11-25).
      if (d->again_down && d->state == ST_READY_TO_SWITCH_ON) {
        d->again_down = 0;  // the control word enables it again
        d->hs_ns = 0;
      } else if (!d->again_down && d->state == ST_OPERATION_ENABLED) {
        if (!d->again_ready) {
          d->again_ready = 1;
          d->hs_ns = 0;
        } else if (d->hs_ns >= (long long)opt_uint(d->home_again_ms) * 1000000LL) {
          d->again_ready = 0;
          homing_done(d);
        }
      } else if (d->hs_ns > MODE_CHANGE_NS) {
        block(d, WHY_ENABLE_TIMEOUT);
      }
      break;
  }
  if (d->hs != HS_TO_HM) d->hm_ready = 0;
  if (d->blocked) {
    // shut down by homing: the mode goes back in this cycle
    if (d->hs != HS_IDLE) homing_lost(d);
    d->hs = HS_IDLE;
    d->hs_ok = 0;
    bits = 0;
  }
  hal_set_bool(d->stat_homing, d->hs != HS_IDLE);
  return bits;
}

/// PP: the set-point handshake. Returns the control word bits to add.
static uint16_t pp_move(cia402_t *d, int run, uint16_t sw, long period) {
  int start = hal_get_bool(d->pp_start);
  int start_edge = start && !d->pp_start_old;
  int ack = (sw & SW_SET_POINT_ACK) != 0;
  int in_pp = !d->modes_display_o.mapped || hal_get_sint(d->opmode_display) == MODE_PP;
  uint16_t bits = 0;

  d->pp_start_old = start;
  if (!run || d->state != ST_OPERATION_ENABLED || d->hs != HS_IDLE) {
    d->pp = PP_IDLE;
    d->pp_pending = 0;
    hal_set_bool(d->pp_done, 0);
    return 0;
  }
  if (start_edge) d->pp_pending = 1;
  if (hal_get_bool(d->pp_halt)) {
    bits |= CW_HALT;
    d->pp_halt_wait = STATUS_CYCLES;
  } else if (d->pp_halt_wait > 0) {
    d->pp_halt_wait--;
  }
  // a new move: on a rising edge of pp-start, as soon as the drive is ready
  // for a set-point (acknowledge low); it replaces a move in progress
  if (d->pp_pending && in_pp && !ack && d->pp != PP_SET) {
    d->pp_pending = 0;
    d->pp_rel = hal_get_bool(d->pp_relative);
    d->pp_set = clamp_s32(hal_get_real(d->pp_target) * scale_or_one(hal_get_real(d->pos_scale)));
    if (!d->pp_rel) d->pp_set = to_drive(d, d->pp_set);
    d->pp_vel = d->pp_velocity != NULL ? (uint32_t)clamp_s32(fabs(hal_get_real(d->pp_velocity)) * scale_or_one(hal_get_real(d->velo_scale))) : 0;
    d->pp = PP_SET;
    d->pp_retries = 0;
    d->pp_ns = 0;
    hal_set_bool(d->pp_done, 0);
  }
  switch (d->pp) {
    case PP_SET:
      if (ack) {
        d->pp = PP_MOVING;  // bit 4 low: the drive drops the acknowledge
        // a drive that took the set-point clears target reached with the
        // acknowledge, or a few cycles later
        d->pp_started = !(sw & SW_TARGET_REACHED);
        d->pp_wait = PP_START_CYCLES;
      } else {
        bits |= CW_NEW_SET_POINT;
      }
      break;
    case PP_RETRY:
      if (!ack) d->pp = PP_SET;
      break;
    case PP_MOVING:
      // after the acknowledge, "target reached" answers this set-point;
      // while halted it means standing still, not at the target
      if (!d->pp_started && !hal_get_bool(d->pp_halt)) {
        if (!(sw & SW_TARGET_REACHED)) {
          d->pp_started = 1;
        } else if (--d->pp_wait <= 0) {
          // The ECT60 sometimes acknowledges a set-point and does not start (target
          // reached stays set); the same set-point given again is taken.
          if (d->pp_retries < PP_RETRIES) {
            d->pp_retries++;
            d->pp = PP_RETRY;
          } else {
            d->pp_started = 1;  // a move too short for the drive to show
          }
        }
      }
      if (d->pp == PP_MOVING && d->pp_started && !ack && (sw & SW_TARGET_REACHED) && !hal_get_bool(d->pp_halt) && d->pp_halt_wait == 0) {
        d->pp = PP_DONE;
        hal_set_bool(d->pp_done, 1);
      }
      break;
  }
  if (d->pp == PP_SET || d->pp == PP_RETRY || d->pp == PP_MOVING) {
    bits |= (opt_bool(d->pp_immediate) ? CW_CHANGE_IMMEDIATELY : 0) | (d->pp_rel ? CW_RELATIVE : 0);
    if (!hal_get_bool(d->pp_halt)) d->pp_ns += period;
    if (opt_uint(d->pp_timeout_ms) != 0 && d->pp_ns > (long long)opt_uint(d->pp_timeout_ms) * 1000000LL) block(d, WHY_PP_TIMEOUT);
  }
  if (d->blocked) {
    d->pp = PP_IDLE;
    bits = 0;
  }
  return bits;
}

/// Changing modes on opmode-cmd. Returns the control word bits to add.
static uint16_t mode_change(cia402_t *d, int run, int enable, long period) {
  // the pin has 64 bits: a value that is no mode (also not after a cast to int) is a bad command
  int64_t cmd = hal_get_sint(d->opmode_cmd);
  int64_t want64 = cmd == 0 ? hal_get_sint(d->mode) : cmd;
  int want = (want64 > 0 && want64 < 32) ? (int)want64 : -1;

  if (want <= 0 || want >= 32 || want == MODE_HOMING || !(d->allowed & MODE_BIT(want))) {
    // not a mode of the file: like any other bad command
    if (enable) block(d, WHY_BAD_COMMAND);
    d->mc = MC_RUN;
    return 0;
  }
  if (d->hs != HS_IDLE) return 0;  // homing changes modes itself
  if (d->state != ST_OPERATION_ENABLED) {
    // not enabled: nothing moves, change at once (enabling waits for 0x6061)
    d->active = want;
    d->mc = MC_RUN;
    return 0;
  }
  d->mc_ns += period;
  switch (d->mc) {
    case MC_RUN:
      if (want == d->active) return 0;
      d->mc = MC_STOP;
      d->mc_to = want;
      d->mc_ns = 0;
      d->mc_cycles = 0;
      // fall through
    case MC_STOP:
      d->mc_to = want;
      if (want == d->active) {
        d->mc = MC_RUN;  // asked back before the change
        return 0;
      }
      d->mc_cycles++;
      // in CSP and CSV the targets are held from the first cycle
      if (d->mc_cycles > STATUS_CYCLES && standing_still(d)) {
        d->mc = MC_SWITCH;
        d->mc_ns = 0;
      } else if (opt_uint(d->stop_timeout_ms) != 0 && d->mc_ns > (long long)opt_uint(d->stop_timeout_ms) * 1000000LL) {
        block(d, WHY_WRONG_MODE);
      }
      break;
    case MC_SWITCH:
      if (hal_get_sint(d->opmode_display) == d->mc_to) {
        d->active = d->mc_to;
        d->mc = MC_RUN;
        d->sync = 1;  // PP needs a new pp-start anyway
      } else if (d->mc_ns > MODE_CHANGE_NS) {
        block(d, WHY_WRONG_MODE);
      }
      break;
  }
  if (d->blocked) {
    d->mc = MC_RUN;
    return 0;
  }
  return (d->mc == MC_STOP && (d->active == MODE_PV || d->active == MODE_PP)) ? CW_HALT : 0;
}

static void axis_write(lcec_slave_t *slave, cia402_t *d, long period) {
  uint8_t *pd = slave->master->process_data;
  int enable = hal_get_bool(d->enable);
  int enable_edge = enable && !d->enable_old;
  int reset_edge = hal_get_bool(d->fault_reset) && !d->fault_reset_old;
  int faulted = d->state == ST_FAULT || d->state == ST_FAULT_REACTION_ACTIVE;
  int homing_now = d->hs != HS_IDLE;
#ifdef EC_HAVE_DC_SYNC_FAILED
  int dc_failed = slave->state.dc_sync_failed;
#else
  int dc_failed = 0;
#endif
  int mode_ok = !d->modes_display_o.mapped || hal_get_sint(d->opmode_display) == d->active || homing_now;
  double cmd = (d->active == MODE_CSV || d->active == MODE_PV) ? hal_get_real(d->velocity_cmd)
                : d->active == MODE_PP                         ? hal_get_real(d->pp_target)
                                                               : hal_get_real(d->pos_cmd);
  int halt = 0;
  int run;
  uint16_t cw, hbits = 0, pbits = 0, mbits = 0;

  d->enable_old = enable;
  d->fault_reset_old = hal_get_bool(d->fault_reset);

  // watchdog: the pin must change within watchdog-ms
  if (hal_get_uint(d->watchdog_ms) == 0 || hal_get_uint(d->watchdog) != d->watchdog_old) {
    d->watchdog_ns = 0;
  } else if (d->watchdog_ns < (long long)hal_get_uint(d->watchdog_ms) * 1000000LL) {
    d->watchdog_ns += period;
  }
  d->watchdog_old = hal_get_uint(d->watchdog);

  // fault reset: on the fault-reset pin, or on enable with auto-fault-reset
  if (faulted && (reset_edge || (enable_edge && hal_get_bool(d->auto_fault_reset)))) {
    d->reset_ns = FAULT_RESET_NS;
    d->reset_start = 1;
  }
  if (!faulted) d->reset_ns = 0;

  if (!enable) {
    d->blocked = 0;
    d->was_enabled = 0;
    d->enable_ns = 0;
    hal_set_sint(d->fault_reason, WHY_NONE);
  } else if (!d->blocked) {
    if (!d->bus_ok) {
      block(d, WHY_BUS);
    } else if (dc_failed) {
      // the drive's SYNC0 does not follow the other slaves and the servo
      // thread: not run at all
      block(d, WHY_DC_SYNC);
    } else if (hal_get_uint(d->watchdog_ms) != 0 && d->watchdog_ns >= (long long)hal_get_uint(d->watchdog_ms) * 1000000LL) {
      block(d, WHY_WATCHDOG);
    } else if (!isfinite(cmd) || (d->pp_velocity != NULL && !isfinite(hal_get_real(d->pp_velocity)))) {
      // never clamped into a target: that would be a jump to the end of
      // the range
      block(d, WHY_BAD_COMMAND);
    } else if (faulted && d->reset_ns <= 0) {
      block(d, WHY_DRIVE_FAULT);
    } else if (d->active == MODE_CSP && d->state == ST_OPERATION_ENABLED && d->was_enabled && !homing_now &&
               d->mc == MC_RUN && !d->sync && hal_get_real(d->ferror_max) > 0 &&
               fabs(cmd - hal_get_real(d->pos_fb)) > hal_get_real(d->ferror_max)) {
      // a coarse check that the drive follows at all (the workbench sets it;
      // LinuxCNC has its own FERROR and leaves it 0)
      block(d, WHY_FOLLOWING_ERROR);
    } else if (d->was_enabled && d->state != ST_OPERATION_ENABLED && d->hs != HS_AGAIN) {
      block(d, faulted ? WHY_DRIVE_FAULT : WHY_LEFT_ENABLED);
    } else if (d->state != ST_OPERATION_ENABLED && d->hs != HS_AGAIN) {
      d->enable_ns += period;
      if (hal_get_uint(d->enable_timeout_ms) != 0 && d->enable_ns > (long long)hal_get_uint(d->enable_timeout_ms) * 1000000LL) {
        block(d, mode_ok ? WHY_ENABLE_TIMEOUT : WHY_WRONG_MODE);
      }
    }
  }
  run = enable && !d->blocked;
  if (d->opmode_cmd != NULL) {
    mbits = mode_change(d, run, enable, period);
    run = enable && !d->blocked;  // a mode change may have failed
  }
  if (d->can_home) {
    uint16_t sw = hal_get_uint(d->statusword);
    hbits = homing(d, run && d->mc == MC_RUN, sw, period);
    run = enable && !d->blocked;  // homing may have shut it down
  }

  if (d->pp_start != NULL) {
    pbits = pp_move(d, run && d->active == MODE_PP && d->mc == MC_RUN, hal_get_uint(d->statusword), period);
    run = enable && !d->blocked;  // a move may have timed out
  }

  // PV and PP: a moving drive is halted before it is switched off, until
  // it reports zero speed (PV) or target reached, which while halted means
  // standing still (PP); the status word is taken as the answer only after
  // STATUS_CYCLES
  if ((d->active == MODE_PV || d->active == MODE_PP) && !run && d->state == ST_OPERATION_ENABLED) {
    d->stop_ns += period;
    d->stop_cycles++;
    halt = (d->stop_cycles <= STATUS_CYCLES || !standing_still(d)) && d->stop_ns <= (long long)opt_uint(d->stop_timeout_ms) * 1000000LL;
  } else {
    d->stop_ns = 0;
    d->stop_cycles = 0;
  }

  // control word
  switch (d->state) {
    case ST_FAULT:
      // the drive resets on a rising edge of bit 7
      cw = (d->reset_ns > 0 && !d->reset_start) ? CW_FAULT_RESET : CW_DISABLE_VOLTAGE;
      d->reset_start = 0;
      break;
    case ST_FAULT_REACTION_ACTIVE:
    case ST_NOT_READY:
    case ST_QUICK_STOP_ACTIVE:
    case ST_UNKNOWN:
      cw = CW_DISABLE_VOLTAGE;
      break;
    case ST_SWITCH_ON_DISABLED:
      cw = CW_SHUTDOWN;
      break;
    case ST_READY_TO_SWITCH_ON:
      // home-enable-again: stays there while it settles
      cw = (run && !(d->hs == HS_AGAIN && d->again_down)) ? CW_SWITCH_ON : CW_SHUTDOWN;
      break;
    case ST_SWITCHED_ON:
      cw = (run && d->hs == HS_AGAIN && d->again_down) ? CW_SHUTDOWN
           : (run && mode_ok) ? CW_ENABLE_OPERATION : run ? CW_SWITCH_ON : CW_SHUTDOWN;
      break;
    case ST_OPERATION_ENABLED:
      // home-enable-again: "Shutdown", down to "Ready to switch on"
      cw = (run && d->hs == HS_AGAIN && d->again_down) ? CW_SHUTDOWN
           : run ? (CW_ENABLE_OPERATION | hbits | pbits | mbits) : halt ? (CW_ENABLE_OPERATION | CW_HALT) : CW_SHUTDOWN;
      break;
    default:
      cw = CW_DISABLE_VOLTAGE;
  }
  if (d->reset_ns > 0) d->reset_ns -= period;
  if (run && d->state == ST_OPERATION_ENABLED) d->was_enabled = 1;

  hal_set_bool(d->drv_fault, enable && d->blocked);
  hal_set_uint(d->controlword, cw);
  EC_WRITE_U16(&pd[d->controlword_o.os], cw);
  if (d->modes_o.mapped) {
    int8_t m = (d->hs == HS_TO_HM || d->hs == HS_HOMING) ? MODE_HOMING : d->mc == MC_SWITCH ? d->mc_to : d->active;
    EC_WRITE_S8(&pd[d->modes_o.os], m);
    hal_set_sint(d->opmode, m);
  }

  // Targets: follow the commands only in "Operation enabled", for this
  // enable; otherwise hold the actual position or stand still.
  run = run && d->state == ST_OPERATION_ENABLED && d->hs == HS_IDLE && !homing_now && d->mc == MC_RUN;
  if (!run && !enable) d->sync = 0;
  if (run && d->sync) {
    // after a mode change: start from the actual values, without a jump
    if (d->active == MODE_CSP) {
      long long dist = (long long)clamp_s32(hal_get_real(d->pos_cmd) * scale_or_one(hal_get_real(d->pos_scale))) - from_drive(d, hal_get_sint(d->drv_actual_position));
      if (dist >= -SYNC_COUNTS && dist <= SYNC_COUNTS) d->sync = 0;
    } else if (d->active == MODE_CSV) {
      if (clamp_s32(hal_get_real(d->velocity_cmd) * scale_or_one(hal_get_real(d->velo_scale))) == 0) d->sync = 0;
    } else {
      d->sync = 0;
    }
  }
  run = run && !d->sync;
  if (d->target_position_o.mapped) {
    // A drive in "Operation enabled" and in CSP that is not to follow
    // pos-cmd (waiting for it after a mode change or homing, stopping for
    // a mode change) holds the position taken once, when holding began.
    // Writing the actual position every cycle would let a drive that is
    // still moving, or that feeds the target's velocity forward, run on
    // at that speed: its target would move with it.
    int in_csp = (!homing_now && (d->mc == MC_SWITCH ? d->mc_to : d->active) == MODE_CSP) &&
                 (!d->modes_display_o.mapped || hal_get_sint(d->opmode_display) == MODE_CSP);
    int hold_here = !run && d->state == ST_OPERATION_ENABLED && in_csp;
    if (!hold_here) d->holding = 0;
    if (run && d->active == MODE_CSP) {
      hal_set_sint(d->drv_target_position, to_drive(d, clamp_s32(hal_get_real(d->pos_cmd) * scale_or_one(hal_get_real(d->pos_scale)))));
    } else if (run && d->active == MODE_PP && d->pp != PP_IDLE) {
      hal_set_sint(d->drv_target_position, d->pp_set);
    } else if (hold_here) {
      if (!d->holding) {
        d->holding = 1;
        d->hold = hal_get_sint(d->drv_actual_position);
      }
      hal_set_sint(d->drv_target_position, d->hold);
    } else {
      hal_set_sint(d->drv_target_position, hal_get_sint(d->drv_actual_position));
    }
    EC_WRITE_S32(&pd[d->target_position_o.os], hal_get_sint(d->drv_target_position));
  }
  // feedforward: from pos-cmd, only while the drive follows it in CSP
  if (d->velocity_offset_o.mapped || d->torque_offset_o.mapped) {
    double vel = 0.0, acc = 0.0, dt = period > 0 ? period * 1e-9 : 1e-3;
    if (run && d->active == MODE_CSP) {
      double p = hal_get_real(d->pos_cmd);
      if (d->ff_cycles > 0) vel = (p - d->ff_pos) / dt;
      if (d->ff_cycles > 1) acc = (vel - d->ff_vel) / dt;
      d->ff_pos = p;
      d->ff_vel = vel;
      if (d->ff_cycles < 2) d->ff_cycles++;
    } else {
      d->ff_cycles = 0;
    }
    if (d->velocity_offset_o.mapped) {
      double g = hal_get_real(d->ff_velocity_gain);
      double v = isfinite(g) ? g * vel : 0.0;
      hal_set_real(d->velocity_ff, v);
      EC_WRITE_S32(&pd[d->velocity_offset_o.os], clamp_s32(v * scale_or_one(hal_get_real(d->velo_scale))));
    }
    if (d->torque_offset_o.mapped) {
      double k = hal_get_real(d->ff_torque_per_accel), lim = fabs(hal_get_real(d->ff_torque_max));
      double t = isfinite(k) ? k * acc : 0.0;
      if (!isfinite(lim) || lim > 300.0) lim = 300.0;
      if (t > lim) t = lim;
      if (t < -lim) t = -lim;
      hal_set_real(d->torque_ff, t);
      EC_WRITE_S16(&pd[d->torque_offset_o.os], (int16_t)lrint(t * 10.0));
    }
  }

  if (d->target_velocity_o.mapped) {
    if (run && (d->active == MODE_CSV || d->active == MODE_PV)) {
      hal_set_sint(d->drv_target_velocity, clamp_s32(hal_get_real(d->velocity_cmd) * scale_or_one(hal_get_real(d->velo_scale))));
    } else {
      hal_set_sint(d->drv_target_velocity, 0);
    }
    EC_WRITE_S32(&pd[d->target_velocity_o.os], hal_get_sint(d->drv_target_velocity));
  }

  if (d->profile_velocity_o.mapped) {
    EC_WRITE_U32(&pd[d->profile_velocity_o.os], (run && d->active == MODE_PP) ? d->pp_vel : 0);
  }

  if (d->at_speed != NULL) {
    if (hal_get_sint(d->drv_target_velocity) != d->pv_target) {
      d->pv_target = hal_get_sint(d->drv_target_velocity);
      d->pv_wait = STATUS_CYCLES;
    } else if (d->pv_wait > 0) {
      d->pv_wait--;
    }
    hal_set_bool(d->at_speed, run && d->active == MODE_PV && d->pv_wait == 0 && (hal_get_uint(d->statusword) & SW_TARGET_REACHED) &&
                   (!d->modes_display_o.mapped || hal_get_sint(d->opmode_display) == MODE_PV));
  }
}

static void cia402_write(lcec_slave_t *slave, long period) {
  cia402_dev_t *dev = slave->profile_data;
  int a;

  for (a = 0; a < dev->n; a++) axis_write(slave, dev->axis[a], period);
  lcec_generic_write(slave, period);
}
