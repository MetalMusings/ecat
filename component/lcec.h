//
//    Copyright (C) 2011 Sascha Ittner <sascha.ittner@modusoft.de>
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
//    Foundation, Inc., 51 Franklin St, Fifth Floor, Boston, MA  02110-1301 USA
//

/// @file
/// @brief Header file for LinuxCNC-Ethercat

#ifndef _LCEC_H_
#define _LCEC_H_

#ifdef __cplusplus
extern "C" {
#endif

#include "ecrt.h"
#include "ecat_hal.h"
#include "lcec_conf.h"
#include "lcec_autoshift.h"
#include "ecat_events.h"
#include "ecat_sdoparam.h"
#include "ecat_monitor_core.h"
#include "ecat_slavetime.h"
#include "ecat_inframe.h"

/// HAL component name, the same as the module file (ecat.so) and the prefix of
/// the component's own pins and functions (ecat.read-all, ecat.0.all-op).
/// Slave pins are named <slave name>.<pin>, see docs/ecatsetup.md.
#define LCEC_COMP_NAME LCEC_MODULE_NAME
#include "lcec_rtapi.h"
#include "rtapi_ctype.h"
#include "rtapi_math.h"
#include "rtapi_string.h"

#ifdef __cplusplus
}
#endif

// list macros
#define LCEC_LIST_APPEND(first, last, item) \
  do {                                      \
    (item)->prev = (last);                  \
    if ((item)->prev != NULL) {             \
      (item)->prev->next = (item);          \
    } else {                                \
      (first) = (item);                     \
    }                                       \
    (last) = (item);                        \
  } while (0);

#define LCEC_MSG_PFX "ecat: "

// init macro; this will make GCC run calls to AddTypes() before
// main() is called.  This is used to register new slave types
// dynamically without needing a giant list in lcec_main.c.
#define ADD_TYPES(types)                                          \
  static void AddTypes##types(void) __attribute__((constructor)); \
  static void AddTypes##types(void) { lcec_addtypes(types, __FILE__); }

// vendor ids, please keep sorted.
#define LCEC_BECKHOFF_VID   0x00000002
#define LCEC_OMRON_VID      0x00000083
#define LCEC_STOEBER_VID    0x000000b9
#define LCEC_SMC_VID        0x00000114
#define LCEC_DELTA_VID      0x000001dd
#define LCEC_ABET_VID       0x0000079A
#define LCEC_MODUSOFT_VID   0x00000907
#define LCEC_RTELLIGENT_VID 0x00000a88

// State update period (ns)
#define LCEC_STATE_UPDATE_PERIOD 1000000000LL
#define LCEC_UNUSED_MAX 64  ///< slaves marked `unused: true`, per master

// The stop guard (userspace master): see lcec_guard_tick() in lcec_main.c.
#define LCEC_GUARD_IDLE 0     ///< the servo thread runs the bus
#define LCEC_GUARD_TAKING 1   ///< the servo thread stopped; the guard takes the slaves to PREOP
#define LCEC_GUARD_DONE 2     ///< the slaves are in PREOP, or the guard gave up
#define LCEC_GUARD_STOP_CYCLES 10    ///< cycles in a row without the servo thread before the guard stops the bus
#define LCEC_GUARD_TIMEOUT 1000000000LL  ///< longest take-over (ns)
#define LCEC_GUARD_DRAIN_MAX_NS 500000LL  ///< longest wait for the guard's last frame (ns)

// IDN builder
#define LCEC_IDN_TYPE_P 0x8000
#define LCEC_IDN_TYPE_S 0x0000

#define LCEC_IDN(type, set, block) (type | ((set & 0x07) << 12) | (block & 0x0fff))

#define LCEC_FSOE_CMD_LEN    1
#define LCEC_FSOE_CRC_LEN    2
#define LCEC_FSOE_CONNID_LEN 2

#define LCEC_FSOE_SIZE(ch_count, data_len) (LCEC_FSOE_CMD_LEN + ch_count * (data_len + LCEC_FSOE_CRC_LEN) + LCEC_FSOE_CONNID_LEN)

#define LCEC_MAX_PDO_REG_COUNT   256  ///< The maximum number of calls to lcec_pdo_init() for a single driver.
#define LCEC_MAX_PDO_ENTRY_COUNT 128  ///< The maximum number of PDO entries in a PDO in a sync.
#define LCEC_MAX_PDO_INFO_COUNT  16   ///< The maximum number of PDOs in a sync.
#define LCEC_MAX_SYNC_COUNT      4    ///< The maximum number of syncs.

// Memory allocation macros.  These differ from malloc in a couple
// substantial ways.  First, they check for NULL and call exit(1), so
// there's no point in comparing their return value to NULL.  If
// memory allocation fails, then we're broken and there's no point in
// going on.  Next, they always 0 the allocated memory, so there's no
// point in calling memset() on the result.  Finally, they take a
// *type*, not a size_t, and cast the result into a pointer-to-type,
// so compiling this as C++ doesn't cause untold numbers of errors.

/// Allocate memory for an `expr`.  This zeros out the allocated memory automatically, and exits if malloc fails.
#define LCEC_HAL_ALLOCATE(expr) ((__typeof__(expr) *)lcec_hal_malloc(sizeof(expr), __FILE__, __func__, __LINE__))

/// Allocate memory for a string of `len` bytes.  This zeros out the allocated memory automatically, and exits if malloc fails.
#define LCEC_HAL_ALLOCATE_STRING(len) ((char *)lcec_hal_malloc(len, __FILE__, __func__, __LINE__))

/// Allocate memory for an array of `count` `expr`s.  This zeros out the allocated memory automatically, and exits if malloc fails.
#define LCEC_HAL_ALLOCATE_ARRAY(expr, count) ((__typeof__(expr) *)lcec_hal_malloc(sizeof(expr) * count, __FILE__, __func__, __LINE__))

/// Allocate memory for an `expr`.  This zeros out the allocated memory automatically, and exits if malloc fails.
#define LCEC_ALLOCATE(expr) ((__typeof__(expr) *)lcec_malloc(sizeof(expr), __FILE__, __func__, __LINE__))

/// Allocate memory for a string of `len` bytes.  This zeros out the allocated memory automatically, and exits if malloc fails.
#define LCEC_ALLOCATE_STRING(len) ((char *)lcec_malloc(len, __FILE__, __func__, __LINE__))

/// Allocate memory for an array of `count` `expr`s.  This zeros out the allocated memory automatically, and exits if malloc fails.
#define LCEC_ALLOCATE_ARRAY(expr, count) ((__typeof__(expr) *)lcec_malloc(sizeof(expr) * count, __FILE__, __func__, __LINE__))

typedef struct lcec_master lcec_master_t;
typedef struct lcec_slave lcec_slave_t;

typedef int (*lcec_slave_preinit_t)(lcec_slave_t *slave);
typedef int (*lcec_slave_init_t)(int comp_id, lcec_slave_t *slave);
typedef void (*lcec_slave_cleanup_t)(lcec_slave_t *slave);
typedef void (*lcec_slave_rw_t)(lcec_slave_t *slave, long period);

typedef enum {
  MODPARAM_TYPE_BIT,    ///< Modparam value is a single bit.
  MODPARAM_TYPE_U32,    ///< Modparam value is an unsigned 32-bit int.
  MODPARAM_TYPE_S32,    ///< Modparam value is a signed 32-bit int.
  MODPARAM_TYPE_FLOAT,  ///< Modparam value is a float.
  MODPARAM_TYPE_STRING  ///< Modparam value is a string.
} lcec_modparam_type_t;

typedef struct {
  const char *name;            ///< the name that appears in the XML.
  int id;                      ///< Numeric ID, should be unique per device driver.
  lcec_modparam_type_t type;   ///< The type (bit, int, float, string) of this modParam.
  const char *config_value;    ///< The default value (as a string), for use in lcec_configgen.
  const char *config_comment;  ///< A comment to added to the output in lcec_configgen.
} lcec_modparam_desc_t;

typedef struct {
  const char *name;            ///< the name that appears in the XML.
  const char *config_value;    ///< The default value (as a string), for use in lcec_configgen.
  const char *config_comment;  ///< A comment to added to the output in lcec_configgen.
} lcec_modparam_doc_t;

/// @brief Definition of a device that LinuxCNC-Ethercat supports.
typedef struct {
  const char *name;                       ///< The device's name ("EL1008")
  uint32_t vid;                           ///< The EtherCAT vendor ID
  uint32_t pid;                           ///< The EtherCAT product ID
  int is_fsoe_logic;                      ///< Does this device use Safety-over-EtherCAT?
  lcec_slave_preinit_t proc_preinit;      ///< pre-init function, if any
  lcec_slave_init_t proc_init;            ///< init function.  Sets up the device.
  const lcec_modparam_desc_t *modparams;  ///< XML modparams, if any
  uint64_t flags;                         ///< Flags, passed through to `proc_init` as `slave->flags`.
  const char *sourcefile;                 ///< Source filename, autopopulated.
} lcec_typelist_t;

/// @brief Linked list for holding device type definitions.
typedef struct lcec_typelinkedlist {
  const lcec_typelist_t *type;       ///< The type definition.
  struct lcec_typelinkedlist *next;  ///< Pointer to the next `lcec_typelinkedlist` in the linked list.
} lcec_typelinkedlist_t;

typedef struct {
  int slave_data_len;   ///< Length of slave data.
  int master_data_len;  ///< Length of master data.
  int data_channels;    ///< Number of data channels.
} LCEC_CONF_FSOE_T;

typedef struct lcec_master_data {
  hal_uint_t slaves_responding;
  hal_bool_t state_init;
  hal_bool_t state_preop;
  hal_bool_t state_safeop;
  hal_bool_t state_op;
  hal_bool_t link_up;
  hal_bool_t all_op;
  hal_bool_t dc_sync_failed;       ///< A slave's DC sync check timed out (the master's, or ecat's own).
  hal_bool_t ready;                ///< The bus as the machine needs it (ecat_ready_cycle): for motion.enable.
  hal_bool_t take_down;            ///< In: zero all outputs and take the slaves to PREOP (orderly stop).
  hal_sint_t guard_state;          ///< The stop guard: 0 the servo thread runs, 1 taking the slaves to PREOP, 2 done.
  hal_uint_t guard_cycles;         ///< Cycles the stop guard sent because the servo thread was late or stopped.
#ifdef RTAPI_TASK_PLL_SUPPORT
  hal_sint_t pll_err;
  hal_sint_t pll_out;
  hal_uint_t pll_step;
  hal_uint_t pll_max_err;
  hal_uint_t pll_reset_cnt;
  hal_uint_t dc_phase_max_err;
  hal_bool_t dc_phased;            // DC phase synchronization status
  hal_sint_t send_offset;          ///< Time from nominal thread start to the app time sample before sending (ns).
  hal_sint_t send_offset_max;        ///< Max of send_offset while DC is running; write 0 to reset.
  hal_uint_t shift_time;           ///< The globalShiftTime in use (ns).
  hal_sint_t turnaround_cycles;    ///< globalShiftTime="auto": 0 waiting or measuring, 1, 2 or 3 cycles.
  hal_sint_t turnaround_requested;  ///< master.dc.turnaround-cycles asked for: 1 (two frames a cycle) or 2.
  hal_sint_t read_offset;          ///< Time from nominal thread start to the start of the read (ns).
  hal_sint_t read_offset_min;      ///< Min of read_offset while DC is running; write 0 to reset.
  hal_sint_t sync0_lead;           ///< The main frame's lead on SYNC0 at the reference clock (ns, lcec_sync0_lead).
  hal_sint_t sync0_lead_min;       ///< Min of sync0_lead while phased and all in OP; write 0 to reset.
  hal_uint_t auto_shift_margin;     ///< globalShiftTime="auto": ns kept between a frame and SYNC0.
  hal_uint_t auto_shift_input_margin; ///< globalShiftTime="auto": ns from SYNC0 until the slaves' inputs are ready.
#endif
  hal_uint_t wc_bad_cycles;         ///< Long-term monitoring: cycles in OP whose working counter was not complete.
  hal_sint_t input_age;             ///< this cycle's inputs: cycles since the output they answer (1 or 2).
#ifdef EC_HAVE_FRAME_STATS
  hal_uint_t frames_lost;           ///< ... frames the master sent that never came back, since activation.
#endif
  hal_uint_t input_frames_late;     ///< turnaround-cycles 1: input frames not back in time (the older inputs used).
  hal_uint_t input_frame_wait;      ///< turnaround-cycles 1: ns the read waits for its input frame at most.
} lcec_master_data_t;

typedef struct lcec_slave_state {
  hal_bool_t online;        ///< Is device online?  Equivalent to the `.slave-online` HAL pin.
  hal_bool_t operational;   ///< Is device operational?  Equivalent to the `.slave-oper` HAL pin.
  hal_bool_t state_init;    ///< Is the device in state `INIT`?  Equivalant to the `.slave-state-init` HAL pin.
  hal_bool_t state_preop;   ///< Is the device in state `PREOP`?  Equivalant to the `.slave-state-preop` HAL pin.
  hal_bool_t state_safeop;  ///< Is the device in state `SAFEOP`?  Equivalant to the `.slave-state-safeop` HAL pin.
  hal_bool_t state_op;      ///< Is the device in state `OP`?  Equivalant to the `.slave-state-op` HAL pin.
  hal_bool_t dc_sync_failed;  ///< The slave's DC sync check timed out; SYNC0 runs on an unsynchronized clock.
  hal_sint_t dc_diff;       ///< Long-term monitoring: the last system time difference (0x092C), ns.
  hal_uint_t dc_diff_max;   ///< ... its largest absolute value since loading, ns.
  hal_uint_t error_count;   ///< ... growth of the monitored error counters since loading.
  hal_sint_t inputs_after_sync0;   ///< ns after SYNC0 until the slave's inputs are ready, measured; -1: not measured
  hal_sint_t outputs_before_sync0; ///< ns before SYNC0 the frame must pass it for its outputs, measured; -1: not measured
} lcec_slave_state_t;

typedef struct lcec_master {
  lcec_master_t *prev;              ///< Next master.
  lcec_master_t *next;              ///< Previous master.
  int index;                        ///< Index of this mater.
  char name[LCEC_CONF_STR_MAXLEN];  ///< Name of master.
  char interface[LCEC_CONF_STR_MAXLEN];  ///< Network interface for the userspace master; empty if not given.
  char transport[LCEC_CONF_STR_MAXLEN];  ///< Transport for the userspace master; empty if not given.
  int start_check;                       ///< Stop at load when the bus differs from the configuration.
  int irq_cpu;                           ///< Userspace master: CPU for the NIC interrupts, -1 to leave them.
  int cpu;                               ///< Userspace master: CPU for the master's threads, -1 to leave them.
  ec_master_t *master;              ///< EtherCAT master structure.
  unsigned long mutex;              ///< Mutex for locking operations.
  ec_pdo_entry_reg_t *pdo_entry_regs;
  ec_domain_t *domain;
  ec_domain_state_t domain_state;  ///< Domain state, updated every cycle.
  uint8_t *process_data;
  int process_data_len;
  lcec_slave_t *first_slave;
  lcec_slave_t *last_slave;
  /// Slaves in the file marked `unused: true`: on the bus, not configured
  /// and left alone. Only the start check looks at them.
  struct {
    int position;
    uint32_t vid, pid, revision;
    char device[LCEC_CONF_STR_MAXLEN];
    char name[LCEC_CONF_STR_MAXLEN];
  } unused[LCEC_UNUSED_MAX];
  int n_unused;
  lcec_master_data_t *hal_data;
  uint64_t app_time_base;
  uint32_t app_time_period;
  long period_last;
  int sync_ref_cnt;
  int sync_ref_cycles;
  int sync_to_ref_clock;
  int sync_sent;                    ///< The slaves' clock sync datagram went out once: the reference clock time can be asked.
  uint32_t global_shift_time;       ///< SYNC0 offset from the nominal servo thread start (ns).
  int auto_shift;                   ///< globalShiftTime="auto": global_shift_time is chosen at run time.
  int turnaround;                   ///< master.dc.turnaround-cycles: 2, or 1 (an input frame at each read).
  int input_age;                    ///< cycles from an output to the inputs read this cycle that answer it: 1 or 2.
  int all_op;                       ///< Every slave of the configuration is in OP (the all-op pin).
  int dc_sync_failed;               ///< A slave's DC sync check timed out (see ec_slave_config_state_t).
  int taking_down;                  ///< take-down was set in the last cycle.
  long long last_cycle;             ///< Userspace master: rtapi_get_time() at the end of the last write (atomic).
  int guard_task;                   ///< Userspace master: the stop guard's RTAPI task, or -1.
  int guard_state;                  ///< Userspace master: LCEC_GUARD_* (atomic).
  int guard_started;                ///< Userspace master: the stop guard's task was started.
  long long guard_start;            ///< When the stop guard took over (ns).
  int guard_missed;                 ///< Cycles in a row the stop guard sent for the servo thread.
  int guard_pending;                ///< A state the take-down asks for, made by the guard task (0: none; atomic).
  long long state_update_timer;
  ec_master_state_t ms;
  int activated;                    // Flag: master has been activated (0=not yet, 1=activated)
  int sdoparam_failed;              ///< a setting's parameter did not fit it: the master is not activated
  int activate_requested;           ///< Userspace master: the servo thread has handed activation to the helper thread.
  void *activator;                  ///< Helper thread that runs ecrt_master_activate() outside the servo thread.
  int kernel_fd;                    ///< Kernel master: /dev/EtherCATn for the slaves' requested states (stop guard), or -1.
#ifdef RTAPI_TASK_PLL_SUPPORT
  uint64_t app_start_time;          ///< First app time given to IgH; it anchors the SYNC0 grid (start = app_start_time + n*cycle + shift).
  uint64_t app_time_last;           ///< App time used for the previous cycle's frame.
  long long send_offset_last;       ///< Previous cycle: time from nominal thread start to the app time sample (ns).
  int64_t dc_app_offset;            ///< Unwrapped 64-bit offset between DC reference clock time and app time.
  int dc_app_offset_valid;          ///< dc_app_offset has been initialized.
  int dc_time_valid_last;
  lcec_autoshift_t autoshift;       ///< globalShiftTime="auto"
  int64_t margins_set[2];           ///< the auto-shift margins ecat last put in their pins (output, input)
#endif
  ecat_events_t *events;            ///< The flight recorder, or NULL (ecat_events.h).
  ecat_events_master_t ev_last;     ///< What the recorder last saw of the master.
  ecat_mon_master_t mon;            ///< Long-term monitoring (ecat_monitor_core.h).
  ecat_hold_t hold;                 ///< The single-miss rule (ecat_monitor_core.h).
  ecat_ready_t ready;               ///< The ready pin's rule (ecat_monitor_core.h).
  int mon_started;                  ///< mon set up after activation
  int ref_clock_index;              ///< Position of the DC reference clock chosen, -1: none
  uint64_t mon_frames_ns;           ///< when the master's frame statistics were last read
  ecat_events_limit_t ev_late;      ///< Rate limit of ECAT_EV_LATE.
  int ev_guard_last;                ///< The stop guard's state the recorder last saw.
  ec_domain_t *in_domain;           ///< turnaround-cycles 1: the input frame's domain (ecat_inframe.h), or NULL.
  uint8_t *in_data;                 ///< ... its data, after activation
  ecat_inframe_t *inframe;          ///< ... its sync managers in both domains
  int32_t read_offset;              ///< ... when this cycle's input frame was sent, from the nominal start; LCEC_AUTOSHIFT_NO_READ
  int32_t began_offset;             ///< when this cycle's read began, from the nominal start; LCEC_AUTOSHIFT_NO_READ
} lcec_master_t;

typedef struct lcec_pdo_entry_reg {
  int current;
  int max;
  ec_pdo_entry_reg_t *pdo_entry_regs;
} lcec_pdo_entry_reg_t;

/// @brief Slave Distributed Clock configuration.
typedef struct {
  uint16_t assignActivate;
  uint32_t sync0Cycle;
  int32_t sync0Shift;
  uint32_t sync1Cycle;
  int32_t sync1Shift;
} lcec_slave_dc_t;

/// @brief Slave Watchdog configuration.
typedef struct {
  uint16_t divider;
  uint16_t intervals;
} lcec_slave_watchdog_t;

/// @brief Slave SDO configuration.
typedef struct {
  uint16_t index;
  int16_t subindex;
  size_t length;
  uint8_t data[];
} lcec_slave_sdoconf_t;

/// A setting from a HAL parameter (param= in [ETHERCAT]; ecat_sdoparam.h).
typedef struct {
  lcec_slave_sdoconf_t *sdo;           ///< its record: the bytes are written from the parameter before queueing
  uint8_t kind;                        ///< ECAT_SDOPARAM_*
  uint8_t from_slave;                  ///< no value in the file: starts with the slave's own (read at load)
  uint8_t skip;                        ///< from_slave, unchanged by the HAL files: nothing written at start
  char name[LCEC_CONF_STR_MAXLEN];     ///< the parameter's name after the slave's
  hal_bool_t b;                        ///< the parameter, one of these by kind
  hal_sint_t si;
  hal_uint_t ui;
  hal_real_t r;
  uint8_t used[8];                     ///< the bytes written at start
  ec_sdo_request_t *req;               ///< writes a change while LinuxCNC runs (NULL: the master had none)
  ecat_sdolive_t live;                 ///< when to write it (ecat_sdoparam.h)
  int was_op;                          ///< the slave was operational at the last look
  int seen_op;                         ///< ... at some look since the start
  int misfit;                          ///< the value does not fit the setting: said once
} ecat_sdoparam_slot_t;

/// @brief Slave IDN configuration.
typedef struct {
  uint8_t drive;
  uint16_t idn;
  ec_al_state_t state;
  size_t length;
  uint8_t data[];
} lcec_slave_idnconf_t;

/// @brief ModParam definition.
typedef struct {
  int id;                          /// The integer ID from the modparam definition.  Use this as the key for comparison.
  const char *name;                /// The actual name used in the XML file.  Only use for error messages.
  LCEC_CONF_MODPARAM_VAL_T value;  /// The value set in `<modparam name="..." value="..."/>`
} lcec_slave_modparam_t;

/// @brief EtherCAT slave.
typedef struct lcec_slave {
  lcec_slave_t *prev;                        ///< Next slave
  lcec_slave_t *next;                        ///< Previous slave
  lcec_master_t *master;                     ///< Master for this slave
  int index;                                 ///< Index of this slave.
  char name[LCEC_CONF_STR_MAXLEN];           ///< Slave name.
  uint32_t vid;                              ///< Slave's vendor ID
  uint32_t pid;                              ///< Slave's EtherCAT PID/device ID.
  uint32_t revision;                         ///< Revision the configuration was made with; 0 if not given.
  char device[LCEC_CONF_STR_MAXLEN];         ///< The device name in the configuration.
  ec_sync_info_t *sync_info;                 ///< Sync Manager configuration.
  ec_slave_config_t *config;                 ///< Configuration data.
  ec_slave_config_state_t state;             ///< Slave state.
  lcec_slave_dc_t *dc_conf;                  ///< Distributed Clock configuration.
  LCEC_CONF_EOE_T *eoe_conf;                 ///< EoE settings (EOE lines), NULL if none.
  LCEC_CONF_STATE_TIMEOUTS_T *state_timeouts;  ///< state change timeouts (state-timeouts-ms), NULL if none.
  LCEC_CONF_SDO_CYCLE_T *cycle_sdos[4];       ///< init-cmds from: cycle-time, written once the period is known
  int n_cycle_sdos;
  lcec_slave_watchdog_t *wd_conf;            ///< Watchdog configuration.
  lcec_slave_preinit_t proc_preinit;         ///< Callback for pre-init, if any.
  lcec_slave_init_t proc_init;               ///< Callback for initializing device.
  lcec_slave_cleanup_t proc_cleanup;         ///< Calback for cleaning up the device.
  lcec_slave_rw_t proc_read;                 ///< Callback for reading from the device.
  lcec_slave_rw_t proc_write;                ///< Callback for writing to the device.
  lcec_slave_state_t *hal_state_data;        ///< HAL state data.
  void *hal_data;                            ///< HAL data, device driver specific.
  int generic_pdo_entry_count;               ///< The number of generic PDO entries.
  ec_pdo_entry_info_t *generic_pdo_entries;  ///< Generic PDO entries.
  ec_pdo_info_t *generic_pdos;               ///< Generic PDOs.
  ec_sync_info_t *generic_sync_managers;     ///< Generic sync managers.
  lcec_slave_sdoconf_t *sdo_config;          ///< SDO config.
  ecat_sdoparam_slot_t *sdo_params;          ///< settings from HAL parameters (ECAT_SDOPARAM_MAX), NULL without
  int n_sdo_params;                          ///< with any, all the slave's SDOs are queued at the first cycle
  lcec_slave_idnconf_t *idn_config;          ///< IDN config.
  lcec_slave_modparam_t *modparams;          ///< modParams.
  const LCEC_CONF_FSOE_T *fsoeConf;          ///< Safety config.
  int is_fsoe_logic;                         ///< Device supports FSoE safety logic.
  unsigned int *fsoe_slave_offset;           ///< FSoE slave offset.
  unsigned int *fsoe_master_offset;          ///< FSoE master offset.
  uint64_t flags;                            ///< Flags, as defined by the driver itself.
  lcec_pdo_entry_reg_t *regs;
  void *profile_data;                        ///< Data of the slave's profile (ecat), if any.
  void *encoder_data;                        ///< Data of the slave's encoder channels (ecat), if any.
  void *serial_data;                         ///< Data of the slave's serial channels (ecat), if any.
  ecat_events_slave_t ev_last;               ///< What the flight recorder last saw of the slave.
  ecat_mon_slave_t mon;                      ///< Long-term monitoring (ecat_monitor_core.h).
  int dc_sync_failed;                        ///< The DC sync check timed out: the master's, or without it ecat's own (dcsync).
  ecat_dcsync_t dcsync;                      ///< ... ecat's own, from the monitor's reads of 0x092C (ecat_monitor_core.h)
  ec_reg_request_t *mon_reg;                 ///< ... its register reads, or NULL
  ec_sdo_request_t *mon_sdo[2];              ///< ... 0x1C32:0B and :0C, or NULL (not asked again after an abort)
  int mon_step;                              ///< ... where the round is
  uint64_t mon_round_ns;                     ///< ... when the last round started
  unsigned mon_rounds;
  int in_frame;                              ///< turnaround-cycles 1: every input sync manager in the input frame
  ec_reg_request_t *st_reg;                  ///< Its timing around SYNC0 (ecat_slavetime.h): register reads, or NULL
  ecat_slavetime_t st;
  int st_sm[2];                              ///< ... the input and output sync manager, -1: none
  int st_step;
  int st_side;                               ///< ... ECAT_ST_IN or ECAT_ST_OUT
  uint8_t st_activate;                       ///< ... the Activate register before the latch bits
  uint32_t st_offset;                        ///< ... its system time offset (0x0920)
  uint64_t st_next_ns;                       ///< ... when the next side starts
} lcec_slave_t;

/// Record an event of a slave in its master's flight recorder (ecat_events.h).
void lcec_event(lcec_slave_t *slave, int type, uint32_t a, uint32_t b);

/// @brief HAL pin description.
typedef struct {
  hal_type_t type;    ///< HAL type of this pin (`HAL_BOOL`, `HAL_REAL`, `HAL_SINT`, or `HAL_UINT`).
  hal_pdir_t dir;  ///< Direction for this pin (`HAL_IN`, `HAL_OUT`, or `HAL_IO`).
  int offset;         ///< Offset for this pin's data in `hal_data`.
  const char *fmt;    ///< Format string for generating pin names via sprintf().
} lcec_pindesc_t;

/// @brief HAL pin description.
typedef struct {
  hal_type_t type;      ///< HAL type of this pin (`HAL_BOOL`, `HAL_REAL`, `HAL_SINT`, or `HAL_UINT`).
  hal_pdir_t dir;  ///< Direction for this pin (`HAL_IN`, `HAL_OUT`, or `HAL_IO`).
  int offset;           ///< Offset for this pin's data in `hal_data`.
  const char *fmt;      ///< Format string for generating pin names via sprintf().
} lcec_paramdesc_t;

/// @brief Sync manager configuration.
typedef struct {
  lcec_slave_t *slave;                            ///< For debugging messages
  int sync_count;                                 ///< Number of syncs.
  ec_sync_info_t *curr_sync;                      ///< Current sync.
  ec_sync_info_t syncs[LCEC_MAX_SYNC_COUNT + 1];  ///< Sync definitions.

  int pdo_info_count;                                    ///< Number of PDO infos.
  ec_pdo_info_t *curr_pdo_info;                          ///< Current PDO info.
  ec_pdo_info_t pdo_infos[LCEC_MAX_PDO_INFO_COUNT + 1];  ///< PDO info definitions.

  int pdo_entry_count;                                            ///< Total number of PDO entries for slave.
  ec_pdo_entry_info_t *curr_pdo_entry;                            ///< Current PDO entry.
  ec_pdo_entry_info_t pdo_entries[LCEC_MAX_PDO_ENTRY_COUNT + 1];  ///< PDO entry definitions.

  int autoflow;         ///< If true, then adding new PDO entries will automatically start a new PDO at `pdo_entry_limit`
  int pdo_entry_limit;  ///< Device limit on the number of PDO entries per PDO
  int pdo_limit;        ///< Device limit on the number of PDOs per sync.
  int pdo_increment;    ///< Number to increment PDO number when overflowing.
} lcec_syncs_t;

/// @brief Lookup table mapping string to int
typedef struct {
  const char *key;
  const int value;
} lcec_lookuptable_int_t;

/// @brief Lookup table mapping string to double
typedef struct {
  const char *key;
  const double value;
} lcec_lookuptable_double_t;

lcec_slave_t *lcec_slave_by_index(lcec_master_t *master, int index) __attribute__((nonnull));

int lcec_read_sdo(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint8_t *target, size_t size);
int lcec_read_sdo8(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint8_t *result);
int lcec_read_sdo8_pin_U32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, volatile uint32_t *result);
int lcec_read_sdo8_pin_S32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, volatile int32_t *result);
int lcec_read_sdo16(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint16_t *result);
int lcec_read_sdo16_pin_U32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, volatile uint32_t *result);
int lcec_read_sdo16_pin_S32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, volatile int32_t *result);
int lcec_read_sdo32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint32_t *result);
int lcec_read_sdo32_pin_U32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, volatile uint32_t *result);
int lcec_read_sdo32_pin_S32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, volatile int32_t *result);
int lcec_read_idn(lcec_slave_t *slave, uint8_t drive_no, uint16_t idn, uint8_t *target, size_t size);
int lcec_write_sdo(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint8_t *value, size_t size);
int lcec_write_sdo8(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint8_t value);
int lcec_write_sdo16(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint16_t value);
int lcec_write_sdo32(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint32_t value);
int lcec_write_sdo8_modparam(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint8_t value, const char *mpname);
int lcec_write_sdo16_modparam(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint16_t value, const char *mpname);
int lcec_write_sdo32_modparam(lcec_slave_t *slave, uint16_t index, uint8_t subindex, uint32_t value, const char *mpname);

int lcec_pin_newf(hal_type_t type, hal_pdir_t dir, void **data_ptr_addr, const char *fmt, ...);
int lcec_pin_newf_list(void *base, const lcec_pindesc_t *list, ...);
int lcec_param_newf(hal_type_t type, hal_pdir_t dir, void *data_addr, const char *fmt, ...);
int lcec_param_newf_list(void *base, const lcec_paramdesc_t *list, ...);

void copy_fsoe_data(lcec_slave_t *slave, unsigned int slave_offset, unsigned int master_offset) __attribute__((nonnull));
void lcec_syncs_init(lcec_slave_t *slave, lcec_syncs_t *syncs) __attribute__((nonnull));
void lcec_syncs_enable_autoflow(lcec_slave_t *slave, lcec_syncs_t *syncs, int pdo_limit, int pdo_entry_limit, int pdo_increment);
void lcec_syncs_add_sync(lcec_syncs_t *syncs, ec_direction_t dir, ec_watchdog_mode_t watchdog_mode);
void lcec_syncs_add_pdo_info(lcec_syncs_t *syncs, uint16_t index);
void lcec_syncs_add_pdo_entry(lcec_syncs_t *syncs, uint16_t index, uint8_t subindex, uint8_t bit_length);

const lcec_typelist_t *lcec_findslavetype(const char *name) __attribute__((nonnull));
void lcec_addtype(lcec_typelist_t *type, const char *sourcefile) __attribute__((nonnull));
void lcec_addtypes(lcec_typelist_t types[], const char *sourcefile) __attribute__((nonnull));

int lcec_lookupint(const lcec_lookuptable_int_t *table, const char *key, int default_value) __attribute__((nonnull));
int lcec_lookupint_i(const lcec_lookuptable_int_t *table, const char *key, int default_value) __attribute__((nonnull));
double lcec_lookupdouble(const lcec_lookuptable_double_t *table, const char *key, double default_value) __attribute__((nonnull));
double lcec_lookupdouble_i(const lcec_lookuptable_double_t *table, const char *key, double default_value) __attribute__((nonnull));

LCEC_CONF_MODPARAM_VAL_T *lcec_modparam_get(lcec_slave_t *slave, int id) __attribute__((nonnull));
int lcec_modparam_desc_len(const lcec_modparam_desc_t *mp);
lcec_modparam_desc_t *lcec_modparam_desc_concat(lcec_modparam_desc_t const *a, lcec_modparam_desc_t const *b);
lcec_modparam_desc_t *lcec_modparam_desc_merge_docs(lcec_modparam_desc_t const *a, lcec_modparam_doc_t const *b);

lcec_pdo_entry_reg_t *lcec_allocate_pdo_entry_reg(int size);
int lcec_pdo_init(lcec_slave_t *slave, uint16_t idx, uint16_t sidx, unsigned int *os, unsigned int *bp);
int lcec_pdo_entry_reg_len(lcec_pdo_entry_reg_t *reg);
int lcec_append_pdo_entry_reg(lcec_pdo_entry_reg_t *dest, lcec_pdo_entry_reg_t *src);

void *lcec_hal_malloc(size_t size, const char *file, const char *func, int line);
void *lcec_malloc(size_t size, const char *file, const char *func, int line);

/// Whether the slave's process data of this cycle can be used: the working
/// counter complete, or a single cycle held by the single-miss rule (the
/// last valid inputs are still in the domain), and the slave in OP.
static inline int lcec_pd_valid(const lcec_slave_t *slave) {
  return (slave->master->domain_state.wc_state == EC_WC_COMPLETE || slave->master->hold.held) && slave->state.operational;
}

#endif
