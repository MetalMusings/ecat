//
//    Copyright (C) 2012 Sascha Ittner <sascha.ittner@modusoft.de>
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
/// @brief Initialization code for LinuxCNC-Ethercat

#ifndef __KERNEL__
#include <arpa/inet.h>
#include <execinfo.h>
#include <signal.h>
#include <stdio.h>
#endif

#include "devices/lcec_generic.h"
#include "devices/ecat_cia402.h"
#include "devices/ecat_encoder.h"
#include "devices/ecat_serial.h"
#include "devices/ecat_serial_bridge.h"
#include "ecat_config.h"
#include "ecat_startcheck.h"
#include "ecat_syncs.h"
#include "ecat_irqprio.h"

static void lcec_guard_event(struct lcec_master *master, int state, unsigned al_states);

// slaves the start check compares at most
#define LCEC_START_CHECK_MAX 512

// Exported by the userspace master from linuxcnc-ethercat-uspace 1.1. Weak,
// so that ecat still loads with an older master; the start check then only
// checks for the kernel master.
#pragma weak ecrt_master
#pragma weak ecrt_master_get_slave
// In the userspace master 1.6 (fork: ecrt_master_get_sync_manager & co.); without
// them a slave's own PDO mapping (configure-pdos: false) is not compared at start.
#pragma weak ecrt_master_get_sync_manager
#pragma weak ecrt_master_get_pdo
#pragma weak ecrt_master_get_pdo_entry
// In the userspace master 1.7; without it (an ecat.so built against 1.7, run
// with 1.6) the frames lost are not counted and frames-lost stays 0.
#ifdef EC_HAVE_FRAME_STATS
#pragma weak ecrt_master_frame_stats
#endif
// Declared by every master, implemented in the userspace master from 1.9;
// without it the master assumes a cycle of 4 ms (see lcec_activator_main).
#pragma weak ecrt_master_set_send_interval
// In the userspace master 1.10: the master raises the card's interrupt threads when it pins them
// and puts them back when it stops; without it ecat raises them itself and they stay raised.
#ifdef EC_HAVE_IRQ_THREAD_PRIORITY
#pragma weak ecrt_lib_set_irq_thread_priority
#endif
#include "lcec.h"
#include "ecat_sdoparam.h"
#include "rtapi_app.h"
#include "ecat_pinalias.h"
#include "ecat_terms.h"
#include "ecat_frameprobe.h"
//#include <linuxcnc/rtapi_mutex.h>

MODULE_LICENSE("GPL")
MODULE_AUTHOR("Sascha Ittner <sascha.ittner@modusoft.de>")
MODULE_DESCRIPTION("Driver for EtherCAT devices")

/// @brief The INI file with the configuration in [ETHERCAT]:
/// loadrt ecat config=$(INI_FILE_NAME)
static char *config = "";
RTAPI_MP_STRING(config, "INI file with the configuration in [ETHERCAT]");

/// The stop guard (see lcec_guard_tick()), with either master: it changes
/// the slaves' requested state (lcec_guard_request()).
#define LCEC_HAVE_GUARD
static void lcec_start_guard(lcec_master_t *master);

/// @brief Global HAL Pins
static const lcec_pindesc_t master_global_pins[] = {
    {HAL_UINT, HAL_OUT, offsetof(lcec_master_data_t, slaves_responding), "%s.slaves-responding"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, state_init), "%s.state-init"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, state_preop), "%s.state-preop"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, state_safeop), "%s.state-safeop"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, state_op), "%s.state-op"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, link_up), "%s.link-up"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, all_op), "%s.all-op"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, dc_sync_failed), "%s.dc-sync-failed"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, ready), "%s.ready"},
    {HAL_BOOL, HAL_IN, offsetof(lcec_master_data_t, take_down), "%s.take-down"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

/// @brief Master HAL pins
static const lcec_pindesc_t master_pins[] = {
#ifdef RTAPI_TASK_PLL_SUPPORT
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, pll_err), "%s.pll-err"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, pll_out), "%s.pll-out"},
    {HAL_UINT, HAL_OUT, offsetof(lcec_master_data_t, pll_reset_cnt), "%s.pll-reset-count"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_master_data_t, dc_phased), "%s.dc-phased"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, send_offset), "%s.send-offset"},
    {HAL_UINT, HAL_OUT, offsetof(lcec_master_data_t, shift_time), "%s.shift-time"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, turnaround_cycles), "%s.turnaround-cycles"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, turnaround_requested), "%s.turnaround-requested"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, read_offset), "%s.read-offset"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, sync0_lead), "%s.sync0-lead"},
#endif
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, guard_state), "%s.guard-state"},
    {HAL_UINT, HAL_OUT, offsetof(lcec_master_data_t, guard_cycles), "%s.guard-cycles"},
    {HAL_UINT, HAL_OUT, offsetof(lcec_master_data_t, wc_bad_cycles), "%s.wc-bad-cycles"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_master_data_t, input_age), "%s.input-age"},
#ifdef EC_HAVE_FRAME_STATS
    {HAL_UINT, HAL_OUT, offsetof(lcec_master_data_t, frames_lost), "%s.frames-lost"},
#endif
    {HAL_UINT, HAL_OUT, offsetof(lcec_master_data_t, input_frames_late), "%s.input-frames-late"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

/// @brief Master params
static const lcec_paramdesc_t master_params[] = {
#ifdef RTAPI_TASK_PLL_SUPPORT
    {HAL_UINT, HAL_RW, offsetof(lcec_master_data_t, pll_step), "%s.pll-step"},
    {HAL_UINT, HAL_RW, offsetof(lcec_master_data_t, pll_max_err), "%s.pll-max-err"},
    {HAL_UINT, HAL_RW, offsetof(lcec_master_data_t, dc_phase_max_err), "%s.dc-phase-max-err"},
    {HAL_SINT, HAL_RW, offsetof(lcec_master_data_t, send_offset_max), "%s.send-offset-max"},
    {HAL_SINT, HAL_RW, offsetof(lcec_master_data_t, read_offset_min), "%s.read-offset-min"},
    {HAL_SINT, HAL_RW, offsetof(lcec_master_data_t, sync0_lead_min), "%s.sync0-lead-min"},
    {HAL_UINT, HAL_RW, offsetof(lcec_master_data_t, auto_shift_margin), "%s.auto-shift-margin"},
    {HAL_UINT, HAL_RW, offsetof(lcec_master_data_t, auto_shift_input_margin), "%s.auto-shift-input-margin"},
#endif
    {HAL_UINT, HAL_RW, offsetof(lcec_master_data_t, input_frame_wait), "%s.input-frame-wait"},
    {HAL_TYPE_UNSPECIFIED},
};

/// @brief Basic Slave pins
static const lcec_pindesc_t slave_pins[] = {
    {HAL_BOOL, HAL_OUT, offsetof(lcec_slave_state_t, online), "%s.slave-online"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_slave_state_t, operational), "%s.slave-oper"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_slave_state_t, state_init), "%s.slave-state-init"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_slave_state_t, state_preop), "%s.slave-state-preop"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_slave_state_t, state_safeop), "%s.slave-state-safeop"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_slave_state_t, state_op), "%s.slave-state-op"},
    {HAL_BOOL, HAL_OUT, offsetof(lcec_slave_state_t, dc_sync_failed), "%s.slave-dc-sync-failed"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_slave_state_t, dc_diff), "%s.dc-diff-ns"},
    {HAL_UINT, HAL_OUT, offsetof(lcec_slave_state_t, dc_diff_max), "%s.dc-diff-max-ns"},
    {HAL_UINT, HAL_OUT, offsetof(lcec_slave_state_t, error_count), "%s.error-count"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_slave_state_t, inputs_after_sync0), "%s.inputs-after-sync0-ns"},
    {HAL_SINT, HAL_OUT, offsetof(lcec_slave_state_t, outputs_before_sync0), "%s.outputs-before-sync0-ns"},
    {HAL_TYPE_UNSPECIFIED, HAL_DIR_UNSPECIFIED, -1, NULL},
};

static lcec_master_t *first_master = NULL;
static lcec_master_t *last_master = NULL;
extern int lcec_comp_id;

static lcec_master_data_t *global_hal_data;
static ec_master_state_t global_ms;

int lcec_parse_config(void);
void lcec_clear_config(void);

#ifdef __KERNEL__
static void lcec_request_lock(void *data);
static void lcec_release_lock(void *data);
#endif

lcec_master_data_t *lcec_init_master_hal(const char *pfx, int global);
lcec_slave_state_t *lcec_init_slave_state_hal(char *master_name, char *slave_name);
void lcec_update_master_hal(lcec_master_data_t *hal_data, ec_master_state_t *ms);
void lcec_update_slave_state_hal(lcec_slave_state_t *hal_data, ec_slave_config_state_t *ss);

void lcec_read_all(void *arg, long period);
void lcec_write_all(void *arg, long period);
void lcec_read_master(void *arg, long period);
void lcec_write_master(void *arg, long period);

static void sigsegv_handler(int sig);

// Userspace (rtapi_app) with either master: the userspace master or the
// kernel master's libethercat.
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <signal.h>
#include <stdio.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/file.h>
#include <stdlib.h>
#include <string.h>
#include <sys/fsuid.h>
#include <stdarg.h>
#include <time.h>
#include <unistd.h>
#include <sys/mman.h>

#if !defined(__KERNEL__) && defined(EC_HAVE_FRAME_STATS)
// The frame probe (ecat_frameprobe.h, branch two-frames): the first master only.
typedef struct {
  lcec_slave_t *slave;
  ecat_fprobe_drive_t *d;
  unsigned int main_status, main_mode, main_display, main_control;   // byte offsets in the domain
  unsigned int probe_display;                           // ... in the probe domain
  int main_pos, probe_pos;                              // 0x6064's; -1: not mapped
} fprobe_drive_t;

static struct {
  lcec_master_t *master;
  ec_domain_t *domain;
  uint8_t *data;
  ecat_fprobe_shm_t *shm;
  int n;
  fprobe_drive_t drive[ECAT_FPROBE_DRIVES];
} fprobe;

/// Whether an entry is in a sync manager of the direction.
static int fprobe_has(const ec_sync_info_t *si, ec_direction_t dir, uint16_t index) {
  unsigned int p, e;

  for (; si != NULL && si->index != 0xff; si++) {
    if (si->dir != dir) continue;
    for (p = 0; p < si->n_pdos; p++) {
      for (e = 0; e < si->pdos[p].n_entries; e++) {
        if (si->pdos[p].entries[e].index == index && si->pdos[p].entries[e].subindex == 0) return 1;
      }
    }
  }
  return 0;
}

/// At load, after the domain's entries: the probe domain with each CiA 402 drive's
/// 0x6061 (an input sync manager only: the probe frame never writes).
static void fprobe_setup(lcec_master_t *master) {
  const char *env = getenv("ECAT_FRAME_PROBE"), *t;
  int8_t toggle = 0;
  lcec_slave_t *slave;
  int fd;

  if (env == NULL || !*env || fprobe.master != NULL || ecrt_master_frame_stats == NULL) return;
  if (master->turnaround == 1) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "frame probe: not with turnaround-cycles 1 (it sends its own input frame)\n");
    return;
  }
  // The mode toggle is refused (2026-12-19): with 0x6060 switched CSP<->CSV some
  // hundred times while disabled, an ECT60 ran the wrong way after its next enable
  // in CSP (another sound, following error, ten shutdowns) until it was power
  // cycled. Only the extra frame is measured now.
  if ((t = strstr(env, "toggle=")) != NULL)
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "frame probe: \"%s\" refused, the mode is never switched\n", t);
  fd = open("/dev/shm/ecat-frameprobe", O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0644);
  if (fd < 0) return;
  if (ftruncate(fd, sizeof(ecat_fprobe_shm_t)) < 0) {
    close(fd);
    return;
  }
  fprobe.shm = mmap(NULL, sizeof(ecat_fprobe_shm_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  close(fd);
  if (fprobe.shm == MAP_FAILED) {
    fprobe.shm = NULL;
    return;
  }
  ecat_fprobe_init(fprobe.shm, 0);
  if (!(fprobe.domain = ecrt_master_create_domain(master->master))) return;
  for (slave = master->first_slave; slave != NULL && fprobe.n < ECAT_FPROBE_DRIVES; slave = slave->next) {
    fprobe_drive_t *f = &fprobe.drive[fprobe.n];
    int a, b, c, d;
    if (!fprobe_has(slave->sync_info, EC_DIR_INPUT, 0x6041) || !fprobe_has(slave->sync_info, EC_DIR_INPUT, 0x6061) ||
        !fprobe_has(slave->sync_info, EC_DIR_OUTPUT, 0x6060) || !fprobe_has(slave->sync_info, EC_DIR_OUTPUT, 0x6040)) continue;
    a = ecrt_slave_config_reg_pdo_entry(slave->config, 0x6041, 0, master->domain, NULL);
    b = ecrt_slave_config_reg_pdo_entry(slave->config, 0x6060, 0, master->domain, NULL);
    c = ecrt_slave_config_reg_pdo_entry(slave->config, 0x6061, 0, master->domain, NULL);
    d = ecrt_slave_config_reg_pdo_entry(slave->config, 0x6061, 0, fprobe.domain, NULL);
    f->main_control = ecrt_slave_config_reg_pdo_entry(slave->config, 0x6040, 0, master->domain, NULL);
    if (a < 0 || b < 0 || c < 0 || d < 0 || (int)f->main_control < 0) continue;
    f->slave = slave;
    f->main_status = a;
    f->main_mode = b;
    f->main_display = c;
    f->probe_display = d;
    f->main_pos = f->probe_pos = -1;
    if (fprobe_has(slave->sync_info, EC_DIR_INPUT, 0x6064)) {
      f->main_pos = ecrt_slave_config_reg_pdo_entry(slave->config, 0x6064, 0, master->domain, NULL);
      f->probe_pos = ecrt_slave_config_reg_pdo_entry(slave->config, 0x6064, 0, fprobe.domain, NULL);
      if (f->main_pos < 0 || f->probe_pos < 0) f->main_pos = f->probe_pos = -1;
    }
    f->d = ecat_fprobe_add(fprobe.shm, slave->index, toggle);
    fprobe.n++;
  }
  fprobe.master = master;
  rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "frame probe (a measurement): %d drives, toggle mode %d, results in "
      "/dev/shm/ecat-frameprobe\n", fprobe.n, toggle);
}

/// At the start of each read: the probe frame, sent and waited for.
static void fprobe_frame(lcec_master_t *master, long long began, long period) {
  ec_master_frame_stats_t fs;
  uint64_t rx0, need;
  long long t0, t1, limit = period / 4;
  int i, ok = 0;

  // only once every slave is in OP: not the slaves coming up
  if (fprobe.master != master || fprobe.data == NULL || !master->all_op) return;
  fs.size = sizeof(fs);
  ecrt_master_receive(master->master);      // the normal frame, back since the last write
  if (ecrt_master_frame_stats(master->master, &fs) != 0) return;
  rx0 = fs.rx_frames;
  need = fs.tx_frames;
  ecrt_domain_queue(fprobe.domain);
  t0 = rtapi_get_time();
  ecrt_master_send(master->master);
  if (ecrt_master_frame_stats(master->master, &fs) != 0) return;
  need = rx0 + (fs.tx_frames - need);       // every frame of this send back
  for (;;) {
    ecrt_master_receive(master->master);
    t1 = rtapi_get_time();
    if (ecrt_master_frame_stats(master->master, &fs) == 0 && fs.rx_frames >= need) {
      ok = 1;
      break;
    }
    if (t1 - t0 > limit) break;
  }
  ecrt_domain_process(fprobe.domain);
  fprobe.shm->period_ns = (uint32_t)period;
  fprobe.shm->shift_ns = master->global_shift_time;
  ecat_fprobe_frame(fprobe.shm, ok, t1 - t0, t0 - began);
  for (i = 0; i < fprobe.n; i++) {
    ecat_fprobe_cycle(fprobe.drive[i].d);
    if (ok) {
      ecat_fprobe_seen(fprobe.drive[i].d, ECAT_FPROBE_PROBE, EC_READ_S8(fprobe.data + fprobe.drive[i].probe_display));
      if (fprobe.drive[i].probe_pos >= 0)
        ecat_fprobe_position(fprobe.drive[i].d, ECAT_FPROBE_PROBE, EC_READ_S32(fprobe.data + fprobe.drive[i].probe_pos));
    } else {
      fprobe.drive[i].d->have = 0;    // no probe value this cycle: compare again from the next ones
    }
  }
}

/// After the normal frame's domain_process.
static void fprobe_main(lcec_master_t *master) {
  int i;

  if (fprobe.master != master || fprobe.data == NULL || !master->all_op) return;
  for (i = 0; i < fprobe.n; i++) {
    ecat_fprobe_seen(fprobe.drive[i].d, ECAT_FPROBE_MAIN, EC_READ_S8(master->process_data + fprobe.drive[i].main_display));
    if (fprobe.drive[i].main_pos >= 0)
      ecat_fprobe_position(fprobe.drive[i].d, ECAT_FPROBE_MAIN, EC_READ_S32(master->process_data + fprobe.drive[i].main_pos));
  }
}

/// Before the send: the mode written over the profile's (only while disabled).
static void fprobe_command(lcec_master_t *master) {
  int i;

  if (fprobe.master != master || fprobe.data == NULL) return;
  for (i = 0; i < fprobe.n; i++) {
    fprobe_drive_t *f = &fprobe.drive[i];
    uint8_t *pd = master->process_data;
    int8_t m = ecat_fprobe_command(f->d, EC_READ_S8(pd + f->main_mode), EC_READ_U16(pd + f->main_status),
                                    EC_READ_U16(pd + f->main_control), master->all_op);
    if (m) EC_WRITE_S8(pd + f->main_mode, m);
  }
}
#else
static void fprobe_setup(lcec_master_t *master) { (void)master; }
static void fprobe_frame(lcec_master_t *master, long long began, long period) { (void)master; (void)began; (void)period; }
static void fprobe_main(lcec_master_t *master) { (void)master; }
static void fprobe_command(lcec_master_t *master) { (void)master; }
#endif

/// Two frames a cycle (master.dc.turnaround-cycles: 1, ecat_inframe.h): at load,
/// after the domain's entries, every slave's input sync managers in a domain of
/// their own too. The wait for that frame needs the userspace master's frame
/// statistics (one frame a cycle without them); the kernel master's library has
/// none, and the sync monitor's datagram (queued after the input domain) shows
/// there that the frame is back. Each such slave needs an FMMU more (the master
/// refuses a slave with too few: it stays out of OP).
static void inframe_setup(lcec_master_t *master) {
  lcec_slave_t *slave;
  int slaves = 0;

  if (master->turnaround != 1) return;
#ifdef EC_HAVE_FRAME_STATS
  if (ecrt_master_frame_stats == NULL) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "turnaround-cycles 1 needs the master's frame statistics (linuxcnc-ethercat-uspace 1.7 or newer): one frame a cycle\n");
    master->turnaround = 2;
    return;
  }
#endif
  master->inframe = lcec_zalloc(sizeof(ecat_inframe_t));
  if (master->inframe != NULL) master->in_domain = ecrt_master_create_domain(master->master);
  if (master->in_domain == NULL) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "turnaround-cycles 1: no domain for the input frame: one frame a cycle\n");
    master->turnaround = 2;
    return;
  }
  ecat_inframe_init(master->inframe);
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    const ec_sync_info_t *si;
    int ok = 1, any = 0;
    for (si = slave->sync_info; si != NULL && si->index != 0xff; si++) {
      unsigned long bits = 0, before = 0;
      unsigned int p, e, fp = 0, fe = 0, mbit = 0, ibit = 0;
      int found = 0, mo, io;
      long ms, is;
      if (si->dir != EC_DIR_INPUT) continue;
      for (p = 0; p < si->n_pdos; p++) {
        for (e = 0; e < si->pdos[p].n_entries; e++) {
          if (!found && si->pdos[p].entries[e].index != 0) {
            found = 1;
            fp = p;
            fe = e;
            before = bits;
          }
          bits += si->pdos[p].entries[e].bit_length;
        }
      }
      if (!found || bits == 0) continue;
      mo = ecrt_slave_config_reg_pdo_entry_pos(slave->config, si->index, fp, fe, master->domain, &mbit);
      io = ecrt_slave_config_reg_pdo_entry_pos(slave->config, si->index, fp, fe, master->in_domain, &ibit);
      ms = mo < 0 ? -1 : ecat_inframe_sm_start((unsigned)mo, mbit, before);
      is = io < 0 ? -1 : ecat_inframe_sm_start((unsigned)io, ibit, before);
      if (ms < 0 || is < 0 || ecat_inframe_add(master->inframe, (uint32_t)ms, (uint32_t)is, (uint32_t)((bits + 7) / 8)) != 0) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "turnaround-cycles 1: slave %s.%s: sync manager %u not in the input frame (its inputs two cycles old)\n",
                                              LCEC_MSG_PFX "turnaround-cycles 1: SubDevice %s.%s: sync manager %u not in the input frame (its inputs two cycles old)\n"),
                        master->name, slave->name, si->index);
        ok = 0;
        continue;
      }
      any = 1;
    }
    slave->in_frame = ok && any;
    slaves += slave->in_frame;
  }
  rtapi_print_msg(RTAPI_MSG_INFO, LCEC_MSG_PFX "master %s: two frames a cycle, %d input sync managers of %d slaves in the input frame\n",
                  master->name, master->inframe->n, slaves);
}

/// At the start of each read, with turnaround-cycles 1 and every slave in OP:
/// the input frame, sent and waited for (input-frame-wait at most). The main
/// frame of the last write is received first. Returns 1 when it came back
/// complete, 0 when not (late), -1 when none was sent; read_offset is when it
/// was sent.
static int inframe_frame(lcec_master_t *master, long period) {
#ifdef EC_HAVE_FRAME_STATS
  ec_master_frame_stats_t fs;
  uint64_t rx0, need;
#endif
  ec_domain_state_t ds;
  long long t0, t1, limit;
  int back = 0;

  master->read_offset = LCEC_AUTOSHIFT_NO_READ;
  if (master->turnaround != 1 || master->in_data == NULL || !master->all_op) return -1;
  limit = hal_get_uint(master->hal_data->input_frame_wait);
  if (limit <= 0 || limit > period / 2) limit = period / 4;
  ecrt_master_receive(master->master);
#ifdef EC_HAVE_FRAME_STATS
  fs.size = sizeof(fs);
  if (ecrt_master_frame_stats(master->master, &fs) != 0) return -1;
  rx0 = fs.rx_frames;
  need = fs.tx_frames;
#endif
  ecrt_domain_queue(master->in_domain);
#ifndef EC_HAVE_FRAME_STATS
  ecrt_master_sync_monitor_queue(master->master);  // after the domain: back once it is
#endif
  t0 = rtapi_get_time();
#ifdef RTAPI_TASK_PLL_SUPPORT
  {
    long long ref = rtapi_task_pll_get_reference();
    if (ref > 0) master->read_offset = (int32_t)(t0 - ref);
  }
#endif
  ecrt_master_send(master->master);
#ifdef EC_HAVE_FRAME_STATS
  if (ecrt_master_frame_stats(master->master, &fs) != 0) return 0;
  need = rx0 + (fs.tx_frames - need);   // every frame of this send back
#endif
  for (;;) {
    ecrt_master_receive(master->master);
    t1 = rtapi_get_time();
#ifdef EC_HAVE_FRAME_STATS
    if (ecrt_master_frame_stats(master->master, &fs) == 0 && fs.rx_frames >= need) {
#else
    if (ecrt_master_sync_monitor_process(master->master) != 0xffffffffu) {
#endif
      back = 1;
      break;
    }
    if (t1 - t0 > limit) break;
  }
  ecrt_domain_process(master->in_domain);
  ecrt_domain_state(master->in_domain, &ds);
  // an old frame counted as back, or a slave that did not answer: not taken
  return back && ds.wc_state == EC_WC_COMPLETE;
}


/// After the main frame's domain_process: the input frame's inputs over the main
/// domain's when it came back, and this cycle's input age (cycles from an output
/// to the inputs that answer it) for the profiles.
static void inframe_take(lcec_master_t *master, int back) {
  if (master->turnaround != 1 || master->inframe == NULL || back < 0) {
    master->input_age = 2;
    return;
  }
  master->input_age = ecat_inframe_take(master->inframe, master->process_data, master->in_data, back,
                                        master->auto_shift && master->autoshift.state == LCEC_AUTOSHIFT_ONE);
  hal_set_uint(master->hal_data->input_frames_late, (rtapi_u32)master->inframe->late);
}

/// Why ecat.0.ready fell: one line for the operator (motion shows RTAPI_MSG_ERR in the GUI).
static void ready_report(lcec_master_t *master) {
  static const char *const states[] = {"none", "INIT", "PREOP", "BOOT", "SAFEOP", "?", "?", "?", "OP"};
  lcec_slave_t *slave;
  switch (master->ready.cause) {
    case ECAT_READY_LINK:
      rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: EtherCAT link down\n", master->name);
      return;
    case ECAT_READY_NOT_OP:
      for (slave = master->first_slave; slave != NULL; slave = slave->next) {
        if (slave->state.operational) continue;
        if (!slave->state.online) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "%s: slave %s not responding\n",
                                                LCEC_MSG_PFX "%s: SubDevice %s not responding\n"), master->name, slave->name);
        } else {
          unsigned st = slave->state.al_state & 0x0F;
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "%s: slave %s left OP (%s)\n",
                                                LCEC_MSG_PFX "%s: SubDevice %s left OP (%s)\n"), master->name, slave->name,
                          st <= 8 ? states[st] : "?");
        }
        return;
      }
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "%s: slaves not in OP\n", LCEC_MSG_PFX "%s: SubDevices not in OP\n"),
                      master->name);
      return;
    case ECAT_READY_BUS_LOST:
      rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: no valid process data for 2 cycles\n", master->name);
      return;
    case ECAT_READY_DC:
      for (slave = master->first_slave; slave != NULL; slave = slave->next) {
        if (!slave->dc_sync_failed) continue;
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "%s: slave %s: DC sync failed\n",
                                              LCEC_MSG_PFX "%s: SubDevice %s: DC sync failed\n"), master->name, slave->name);
        return;
      }
      rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: DC sync failed\n", master->name);
      return;
  }
}

#ifdef EC_USPACE_MASTER
static int lcec_uspace_initialized = 0;

// The master's messages go to the flight recorder (while it is open) and
// to rtapi_print, as the library's own default printed them on stderr. The
// library calls this from the servo thread too (datagram timeouts, working
// counter changes): it only formats, copies and queues; rtapi_print queues
// messages of other threads than the main one without blocking.
static ecat_events_t *lcec_log_events = NULL;  // atomic; NULL: no recorder
static int lcec_log_users = 0;                 // callbacks inside the recorder
static const char *const lcec_log_levels[] = {"EMERG", "ALERT", "CRIT", "ERR", "WARN", "NOTICE", "INFO", "DEBUG"};

static void lcec_uspace_log(int level, const char *fmt, va_list ap) {
  char msg[ECAT_TEXT_LEN + 64];
  ecat_events_t *log;

  vsnprintf(msg, sizeof(msg), fmt, ap);
  if (level <= ECAT_TEXT_LEVEL_MAX) {
    __atomic_add_fetch(&lcec_log_users, 1, __ATOMIC_SEQ_CST);
    log = __atomic_load_n(&lcec_log_events, __ATOMIC_SEQ_CST);
    if (log != NULL) ecat_events_text(log, level, msg);
    __atomic_sub_fetch(&lcec_log_users, 1, __ATOMIC_SEQ_CST);
  }
  rtapi_print("[%s] %s", level >= 0 && level <= 7 ? lcec_log_levels[level] : "?", msg);
}

/// @brief Let the master's messages go to a flight recorder, or to none (NULL).
///
/// Before the recorder is unmapped: returns once no callback uses the old one.
static void lcec_log_to(ecat_events_t *log) {
  struct timespec ts = {0, 100000};
  __atomic_store_n(&lcec_log_events, log, __ATOMIC_SEQ_CST);
  while (__atomic_load_n(&lcec_log_users, __ATOMIC_SEQ_CST) > 0) nanosleep(&ts, NULL);
}

/// @brief Path of the IPC socket for the ethercat tool, or NULL for none.
///
/// LCEC_ETHERCAT_SOCKET selects the path. Unset means the library default
/// (/var/run/ethercat.sock); "" or "none" turns the IPC server off.
static const char *lcec_uspace_socket_path(void) {
  const char *path = getenv("LCEC_ETHERCAT_SOCKET");

  if (path == NULL) {
    return EC_IPC_DEFAULT_SOCKET_PATH;
  }
  if (path[0] == 0 || strcmp(path, "none") == 0) {
    return NULL;
  }
  return path;
}

/// @brief Whether another master already serves the ethercat tool on the socket.
///
/// After the handover (lcec_uspace_take_interface) a master that still answers
/// runs on another network interface. Its socket must be left alone: taken
/// over, that master could no longer be reached by the tool.
static int lcec_uspace_socket_served(const char *path) {
  struct sockaddr_un addr;
  int fd, served;

  if (path == NULL || strlen(path) >= sizeof(addr.sun_path)) {
    return 0;
  }
  memset(&addr, 0, sizeof(addr));
  addr.sun_family = AF_UNIX;
  memcpy(addr.sun_path, path, strlen(path) + 1);
  if ((fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0)) < 0) {
    return 0;
  }
  served = connect(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0;
  close(fd);
  return served;
}

/// @brief Give the LinuxCNC user (and LCEC_ETHERCAT_SOCKET_GROUP) the socket.
///
/// The library creates the socket with mode 0660. Called with fsuid 0, so
/// the socket would be root's; hand it to the user that runs LinuxCNC, so
/// that the ethercat tool works without sudo. An extra group can be given
/// access, the same way as ec_master --socket-group does.
static void lcec_uspace_socket_access(const char *path, uid_t user) {
  const char *group_name = getenv("LCEC_ETHERCAT_SOCKET_GROUP");
  gid_t gid = (gid_t)-1;
  struct group *group;

  if (group_name != NULL && group_name[0] != 0) {
    if ((group = getgrnam(group_name)) == NULL) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: unknown group %s for %s\n", LCEC_MSG_PFX "userspace MainDevice: unknown group %s for %s\n"), group_name, path);
    } else {
      gid = group->gr_gid;
    }
  }
  if (chown(path, user, gid) < 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: cannot hand %s to uid %d: %s\n", LCEC_MSG_PFX "userspace MainDevice: cannot hand %s to uid %d: %s\n"), path, (int)user,
        strerror(errno));
  }
}

#ifndef EC_USPACE_LOCK_PATH_FMT
#define EC_USPACE_LOCK_PATH_FMT "/run/ethercat-uspace.%s.lock"
#endif

static int lcec_uspace_lock_fd = -1;

/// @brief True if process @p pid runs the free-running ec_master daemon.
///
/// Checked by the program file, which tells it from rtapi_app.
static int lcec_uspace_is_ec_master(pid_t pid) {
  char path[64], exe[256];
  const char *name = "/ec_master";
  ssize_t n;

  snprintf(path, sizeof(path), "/proc/%d/exe", (int)pid);
  if ((n = readlink(path, exe, sizeof(exe) - 1)) <= 0) {
    return 0;
  }
  exe[n] = 0;
  return n >= (ssize_t)strlen(name) && strcmp(exe + n - strlen(name), name) == 0;
}

/// @brief Take the interface lock that the userspace masters share.
///
/// The ec_master daemon ("ethercat start") holds EC_USPACE_LOCK_PATH_FMT
/// while it owns the interface. Such a master is asked to exit (SIGTERM),
/// and the lock is taken once it has released the interface. Anything else that holds the lock (another LinuxCNC) is an
/// error. Called with fsuid 0, since the lock is in /run.
static int lcec_uspace_take_interface(const char *interface) {
  char path[128], buf[32];
  pid_t holder = 0;
  ssize_t n;
  int fd, i;

  snprintf(path, sizeof(path), EC_USPACE_LOCK_PATH_FMT, interface);
  if ((fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0644)) < 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: cannot open %s: %s\n", LCEC_MSG_PFX "userspace MainDevice: cannot open %s: %s\n"), path, strerror(errno));
    return -1;
  }
  if (flock(fd, LOCK_EX | LOCK_NB) < 0) {
    if ((n = pread(fd, buf, sizeof(buf) - 1, 0)) > 0) {
      buf[n] = 0;
      holder = (pid_t)strtol(buf, NULL, 10);
    }
    if (holder <= 0 || !lcec_uspace_is_ec_master(holder)) {
      rtapi_print_msg(
          RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: %s is in use by process %d\n", LCEC_MSG_PFX "userspace MainDevice: %s is in use by process %d\n"), interface, (int)holder);
      close(fd);
      return -1;
    }
    rtapi_print_msg(
        RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "userspace master: stopping ec_master (pid %d) on %s\n", LCEC_MSG_PFX "userspace MainDevice: stopping ec_master (pid %d) on %s\n"), (int)holder, interface);
    kill(holder, SIGTERM);
    for (i = 0; flock(fd, LOCK_EX | LOCK_NB) < 0; i++) {
      if (i >= 100) {
        rtapi_print_msg(
            RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: ec_master (pid %d) did not release %s\n", LCEC_MSG_PFX "userspace MainDevice: ec_master (pid %d) did not release %s\n"), (int)holder, interface);
        close(fd);
        return -1;
      }
      usleep(100000);
    }
  }
  n = snprintf(buf, sizeof(buf), "%d\n", (int)getpid());
  if (ftruncate(fd, 0) < 0 || pwrite(fd, buf, (size_t)n, 0) != n) {
    // The lock still works without the PID; only a handover needs it.
  }
  lcec_uspace_lock_fd = fd;
  return 0;
}

/// @brief Refuse to share the network card with the kernel master.
///
/// Both would send on the card. The kernel master is loaded when
/// /dev/EtherCAT0 exists; its configuration says which card it takes.
static int lcec_uspace_kernel_master_check(const char *interface) {
  static const char *confs[] = {"/etc/ethercat.conf", "/etc/sysconfig/ethercat", NULL};
  static char text[8192];
  char mac[32] = "", path[128], what[160];
  const char *conf = NULL;
  size_t n = 0;
  FILE *f;
  int i;

  if (access("/dev/EtherCAT0", F_OK) != 0) {
    return 0;
  }
  snprintf(path, sizeof(path), "/sys/class/net/%s/address", interface);
  if ((f = fopen(path, "r")) != NULL) {
    if (fgets(mac, sizeof(mac), f) == NULL) mac[0] = 0;
    mac[strcspn(mac, "\n")] = 0;
    fclose(f);
  }
  for (i = 0; confs[i] != NULL && conf == NULL; i++) {
    if ((f = fopen(confs[i], "r")) != NULL) {
      n = fread(text, 1, sizeof(text) - 1, f);
      text[n] = 0;
      fclose(f);
      conf = confs[i];
    }
  }
  if (conf == NULL) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX
        "the kernel EtherCAT master is loaded (/dev/EtherCAT0) and its configuration cannot be read, so it may use %s too. "
        "Stop it first: sudo systemctl stop ethercat (and disable it to keep it stopped)\n", LCEC_MSG_PFX
        "the kernel EtherCAT MainDevice is loaded (/dev/EtherCAT0) and its configuration cannot be read, so it may use %s too. "
        "Stop it first: sudo systemctl stop ethercat (and disable it to keep it stopped)\n"), interface);
    return -1;
  }
  if (ecat_kernel_master_uses(text, interface, mac[0] ? mac : NULL, what, sizeof(what))) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX
        "the kernel EtherCAT master is loaded and uses %s (%s in %s); two masters on one card do not work. "
        "Stop it first: sudo systemctl stop ethercat (and disable it to keep it stopped)\n", LCEC_MSG_PFX
        "the kernel EtherCAT MainDevice is loaded and uses %s (%s in %s); two MainDevices on one card do not work. "
        "Stop it first: sudo systemctl stop ethercat (and disable it to keep it stopped)\n"), interface, what, conf);
    return -1;
  }
  return 0;
}

static void lcec_start_check_report(int level, const char *text, void *arg) {
  int stop = *(int *)arg;
  int prio = level == ECAT_CHECK_ERROR ? (stop ? RTAPI_MSG_ERR : RTAPI_MSG_WARN)
                                       : (level == ECAT_CHECK_WARN ? RTAPI_MSG_WARN : RTAPI_MSG_INFO);
  rtapi_print_msg(prio, LCEC_MSG_PFX "%s\n", text);
}

/// @brief The start check: compare the bus with the configuration.
///
/// Waits for the master's scan (link up, then all expected slaves, or
/// LCEC_START_CHECK_SCAN_MS after the link came up), then compares
/// position, vendor and product of each configured slave. With
/// master.start-check (the default) a difference stops the load with a
/// message per slave; with start-check: false it is only a warning, and
/// the master configures what it can, as before.
#define LCEC_START_CHECK_LINK_MS 10000
#define LCEC_START_CHECK_SCAN_MS 5000
/// Polled every 10 ms, the scan taken as done once it has been for 50 ms (was
/// 100 ms polls, the same twice: up to 0.2 s more). LinuxCNC's task sends its
/// first command to motion before the HAL files are read and waits only
/// [EMCMOT]COMM_TIMEOUT (1 s by default) for the servo thread, which runs once
/// all are: the load's time counts ("USRMOT: ERROR: command 33 timeout",
/// 2026-12-15, QtPlasma).
#define LCEC_START_CHECK_POLL_MS 10
#define LCEC_START_CHECK_SETTLE_MS 50
/// configure-pdos: false: the file's PDOs against the slave's own mapping, as the master read
/// it at its scan (ecrt_master_get_sync_manager / _pdo / _pdo_entry). Returns the errors.
#define LCEC_OWN_PDOS_MAX 64
#define LCEC_OWN_ENTRIES_MAX 512
static int lcec_start_check_own_pdos(lcec_master_t *master, int *stop) {
  static ecat_pdo_t want[LCEC_OWN_PDOS_MAX], have[LCEC_OWN_PDOS_MAX];
  static ecat_pdo_entry_t want_e[LCEC_OWN_ENTRIES_MAX], have_e[LCEC_OWN_ENTRIES_MAX];
  lcec_slave_t *slave;
  int errors = 0;

  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    const ec_sync_info_t *sm;
    ec_slave_info_t si;
    int n_want = 0, n_have = 0, n_we = 0, n_he = 0, k;
    unsigned s_i, p_i, e_i;

    if (slave->sync_info != NULL || slave->generic_sync_managers == NULL) continue;  // ecat writes its mapping
    if (ecrt_master_get_sync_manager == NULL || ecrt_master_get_pdo == NULL || ecrt_master_get_pdo_entry == NULL) {
      rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX
          "start check: slave %d (%s) runs on its own PDO mapping (configure-pdos: false), which is not "
          "compared with the configuration: that needs linuxcnc-ethercat-uspace 1.6 or later\n", LCEC_MSG_PFX
          "start check: SubDevice %d (%s) runs on its own PDO mapping (configure-pdos: false), which is not "
          "compared with the configuration: that needs linuxcnc-ethercat-uspace 1.6 or later\n"),
          slave->index, slave->name);
      continue;
    }
    for (sm = slave->generic_sync_managers; sm->index != 0xff && n_want < LCEC_OWN_PDOS_MAX; sm++) {
      for (p_i = 0; p_i < sm->n_pdos && n_want < LCEC_OWN_PDOS_MAX; p_i++) {
        const ec_pdo_info_t *p = &sm->pdos[p_i];
        want[n_want].sm = sm->index;
        want[n_want].index = p->index;
        want[n_want].entries = &want_e[n_we];
        for (k = 0; k < (int)p->n_entries && n_we < LCEC_OWN_ENTRIES_MAX; k++, n_we++) {
          want_e[n_we].index = p->entries[k].index;
          want_e[n_we].subindex = p->entries[k].subindex;
          want_e[n_we].bits = p->entries[k].bit_length;
        }
        want[n_want].n_entries = k;
        n_want++;
      }
    }
    if (ecrt_master_get_slave(master->master, slave->index, &si) != 0) continue;  // the identity check said it
    for (s_i = 0; s_i < si.sync_count && n_have < LCEC_OWN_PDOS_MAX; s_i++) {
      ec_sync_info_t sync;
      if (ecrt_master_get_sync_manager(master->master, slave->index, s_i, &sync) != 0) continue;
      for (p_i = 0; p_i < sync.n_pdos && n_have < LCEC_OWN_PDOS_MAX; p_i++) {
        ec_pdo_info_t pdo;
        if (ecrt_master_get_pdo(master->master, slave->index, s_i, p_i, &pdo) != 0) continue;
        have[n_have].sm = s_i;
        have[n_have].index = pdo.index;
        have[n_have].entries = &have_e[n_he];
        for (e_i = 0; e_i < pdo.n_entries && n_he < LCEC_OWN_ENTRIES_MAX; e_i++) {
          ec_pdo_entry_info_t ent;
          if (ecrt_master_get_pdo_entry(master->master, slave->index, s_i, p_i, e_i, &ent) != 0) break;
          have_e[n_he].index = ent.index;
          have_e[n_he].subindex = ent.subindex;
          have_e[n_he].bits = ent.bit_length;
          n_he++;
        }
        have[n_have].n_entries = (int)(&have_e[n_he] - have[n_have].entries);
        n_have++;
      }
    }
    errors += ecat_startcheck_own_pdos(slave->index, slave->name, want, n_want, have, n_have,
        lcec_start_check_report, stop);
  }
  return errors;
}

static int lcec_start_check(lcec_master_t *master) {
  ec_master_info_t info;
  static ecat_expect_t expect[LCEC_START_CHECK_MAX];
  static ecat_found_t found[LCEC_START_CHECK_MAX];
  lcec_slave_t *slave;
  int n_expect = 0, need = 0, waited = 0, link_at = -1, settled = 0, n_found, i, errors;
  int stop = master->start_check;

  if (ecrt_master == NULL || ecrt_master_get_slave == NULL) {
    rtapi_print_msg(RTAPI_MSG_WARN, LCEC_MSG_PFX
        "start check: the bus is not compared with the configuration: it needs linuxcnc-ethercat-uspace 1.1 or later\n");
    return 0;
  }
  for (slave = master->first_slave; slave != NULL && n_expect < LCEC_START_CHECK_MAX; slave = slave->next) {
    expect[n_expect].position = slave->index;
    expect[n_expect].vid = slave->vid;
    expect[n_expect].pid = slave->pid;
    expect[n_expect].revision = slave->revision;
    expect[n_expect].device = slave->device;
    expect[n_expect].name = slave->name;
    if (slave->index + 1 > need) need = slave->index + 1;
    n_expect++;
  }
  // slaves marked unused are not configured, but must still be the ones the file says
  for (i = 0; i < master->n_unused && n_expect < LCEC_START_CHECK_MAX; i++) {
    expect[n_expect].position = master->unused[i].position;
    expect[n_expect].vid = master->unused[i].vid;
    expect[n_expect].pid = master->unused[i].pid;
    expect[n_expect].revision = master->unused[i].revision;
    expect[n_expect].device = master->unused[i].device;
    expect[n_expect].name = master->unused[i].name;
    if (master->unused[i].position + 1 > need) need = master->unused[i].position + 1;
    n_expect++;
  }
  for (;;) {
    if (ecrt_master(master->master, &info) != 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "start check: cannot read the master's state\n", LCEC_MSG_PFX "start check: cannot read the MainDevice's state\n"));
      return stop ? -1 : 0;
    }
    if (info.link_up && link_at < 0) link_at = waited;
    if (info.link_up && !info.scan_busy && info.slave_count >= (unsigned)need) {
      // the same for LCEC_START_CHECK_SETTLE_MS: the scan is done (not the moment
      // before the master's rescan begins, when the slaves already answer)
      if ((settled += LCEC_START_CHECK_POLL_MS) > LCEC_START_CHECK_SETTLE_MS) break;
    } else {
      settled = 0;
    }
    if (link_at < 0 && waited >= LCEC_START_CHECK_LINK_MS) {
      rtapi_print_msg(stop ? RTAPI_MSG_ERR : RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX
          "start check: no link on %s after %d s: is the cable in, and the first slave powered?\n", LCEC_MSG_PFX
          "start check: no link on %s after %d s: is the cable in, and the first SubDevice powered?\n"),
          master->interface, LCEC_START_CHECK_LINK_MS / 1000);
      return stop ? -1 : 0;
    }
    if (link_at >= 0 && waited - link_at >= LCEC_START_CHECK_SCAN_MS && !info.scan_busy) break;
    usleep(LCEC_START_CHECK_POLL_MS * 1000);
    waited += LCEC_START_CHECK_POLL_MS;
  }
  n_found = info.slave_count < LCEC_START_CHECK_MAX ? (int)info.slave_count : LCEC_START_CHECK_MAX;
  for (i = 0; i < n_found; i++) {
    ec_slave_info_t si;
    memset(&found[i], 0, sizeof(found[i]));
    if (ecrt_master_get_slave(master->master, i, &si) == 0) {
      found[i].vid = si.vendor_id;
      found[i].pid = si.product_code;
      found[i].revision = si.revision_number;
      strncpy(found[i].name, si.name, sizeof(found[i].name) - 1);
    }
  }
  errors = ecat_startcheck_compare(expect, n_expect, found, n_found, lcec_start_check_report, &stop);
  if (errors) {
    rtapi_print_msg(stop ? RTAPI_MSG_ERR : RTAPI_MSG_WARN, LCEC_MSG_PFX
        "the bus does not match the configuration%s: run EtherCAT Setup (ecatsetup --gui) to update it%s\n",
        stop ? ", so ecat does not start" : "",
        stop ? ECAT_T(", or set master: start-check: false to start anyway", ", or set MainDevice: start-check: false to start anyway") : "");
    return stop ? -1 : 0;
  }
  if (lcec_start_check_own_pdos(master, &stop) != 0) {
    rtapi_print_msg(stop ? RTAPI_MSG_ERR : RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX
        "a slave's own PDO mapping does not match the configuration%s\n", LCEC_MSG_PFX
        "a SubDevice's own PDO mapping does not match the configuration%s\n"),
        stop ? ", so ecat does not start: open the configuration in EtherCAT Setup (ecatsetup --gui)" : "");
    return stop ? -1 : 0;
  }
  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "start check: the bus matches the configuration (%d slaves, %.1f s)\n", LCEC_MSG_PFX "start check: the bus matches the configuration (%d SubDevices, %.1f s)\n"),
      n_found, waited / 1000.0);
  return 0;
}

/// @brief Raise the network card's interrupt threads above the servo thread.
///
/// With irq-cpu the card's interrupts are handled on the servo thread's CPU.
/// On PREEMPT_RT they run in threads at FIFO 50, below LinuxCNC's servo
/// thread (the highest RTAPI priority, FIFO 98 in uspace): a frame that comes
/// back while the servo thread runs then waits until it is done, and at a
/// short period that is a lost cycle (ecat_irqprio.c). The threads get the
/// highest FIFO priority, one above the servo thread. rtapi_app's effective
/// uid is root (setuid), which sched_setscheduler() on a kernel thread needs.
static void lcec_raise_irq_threads(lcec_master_t *master, const char *interface) {
  int prio = sched_get_priority_max(SCHED_FIFO);
  int found = 0;
  int ret = ecat_irq_raise("/sys", "/proc", interface, prio, ecat_irq_setprio, NULL, &found);

  if (found == 0) {
    rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX
        "master %s: %s's interrupts have no threads (not PREEMPT_RT, or the driver asks for none); priority left\n", LCEC_MSG_PFX
        "MainDevice %s: %s's interrupts have no threads (not PREEMPT_RT, or the driver asks for none); priority left\n"),
        master->name, interface);
  } else if (ret < 0) {
    rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX
        "master %s: could not raise %s's %d interrupt threads to FIFO %d (%s); a frame can wait behind the servo "
        "thread\n", LCEC_MSG_PFX
        "MainDevice %s: could not raise %s's %d interrupt threads to FIFO %d (%s); a frame can wait behind the servo "
        "thread\n"), master->name, interface, found, prio, strerror(-ret));
  } else {
    rtapi_print_msg(ret < found ? RTAPI_MSG_WARN : RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX
        "master %s: %d of %s's %d interrupt threads raised to FIFO %d, above the servo thread\n", LCEC_MSG_PFX
        "MainDevice %s: %d of %s's %d interrupt threads raised to FIFO %d, above the servo thread\n"), master->name, ret,
        interface, found, prio);
  }
}

/// @brief Start a master inside this process (userspace IgH master).
///
/// The kernel master gets its network interface from /etc/ethercat.conf.
/// Here it comes from the master's "interface" attribute in the XML file, or
/// else from the environment variable LCEC_ETHERCAT_INTERFACE (for example
/// enp2s0). The transport comes from the "transport" attribute, or else from
/// LCEC_ETHERCAT_TRANSPORT (default "raw").
/// Only master index 0 is supported.
static ec_master_t *lcec_request_master(lcec_master_t *master) {
  const char *interface = master->interface[0] ? master->interface : getenv("LCEC_ETHERCAT_INTERFACE");
  const char *transport_name = master->transport[0] ? master->transport : getenv("LCEC_ETHERCAT_TRANSPORT");
  ec_transport_t *transport;
  ec_master_t *ec_master;

  if (master->index != 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: only master index 0 is supported\n", LCEC_MSG_PFX "userspace MainDevice: only MainDevice index 0 is supported\n"));
    return NULL;
  }
  if (interface == NULL || interface[0] == 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX
        "userspace master: no network interface: give it as master: interface in the configuration, or in LCEC_ETHERCAT_INTERFACE\n", LCEC_MSG_PFX
        "userspace MainDevice: no network interface: give it as MainDevice: interface in the configuration, or in LCEC_ETHERCAT_INTERFACE\n"));
    return NULL;
  }
  if (transport_name == NULL || transport_name[0] == 0) {
    transport_name = "raw";
  }

  if (!lcec_uspace_initialized) {
    // The IPC server lets the uspace ethercat tool reach this master.
    const char *socket_path = lcec_uspace_socket_path();
    // rtapi_app is setuid root but keeps the user's fsuid, which may not
    // create the socket in /run. Use fsuid 0 while the library makes it.
    uid_t user = setfsuid(0);
    if (lcec_uspace_kernel_master_check(interface) < 0) {
      setfsuid(user);
      return NULL;
    }
    // Before ecrt_lib_init(): it replaces the socket of an ec_master daemon.
    if (lcec_uspace_take_interface(interface) < 0) {
      setfsuid(user);
      return NULL;
    }
    if (lcec_uspace_socket_served(socket_path)) {
      rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX
          "userspace master: another master serves the ethercat tool on %s; this one runs without it\n", LCEC_MSG_PFX
          "userspace MainDevice: another MainDevice serves the ethercat tool on %s; this one runs without it\n"), socket_path);
      socket_path = NULL;
    }
    int ret = ecrt_lib_init(lcec_uspace_log, socket_path);
    if (ret >= 0 && socket_path != NULL) {
      lcec_uspace_socket_access(socket_path, user);
    }
    setfsuid(user);
    if (ret < 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: ecrt_lib_init() failed\n", LCEC_MSG_PFX "userspace MainDevice: ecrt_lib_init() failed\n"));
      return NULL;
    }
    lcec_uspace_initialized = 1;
  }

  if ((transport = ec_transport_create_by_name(transport_name, interface)) == NULL) {
    rtapi_print_msg(
        RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: cannot create transport %s on %s\n", LCEC_MSG_PFX "userspace MainDevice: cannot create transport %s on %s\n"), transport_name, interface);
    return NULL;
  }
  // Pinning the network card's interrupts writes under /proc/irq, which needs root: the fsuid of
  // rtapi_app is the user's.
  uid_t user_fsuid = 0;
  if (master->irq_cpu >= 0) user_fsuid = (uid_t)setfsuid(0);
  // The master raises the card's interrupt threads when it pins them, one above the servo thread
  // (see lcec_raise_irq_threads()), and puts them back when it is released.
  int master_raises = 0;
#ifdef EC_HAVE_IRQ_THREAD_PRIORITY
  if (master->irq_cpu >= 0 && ecrt_lib_set_irq_thread_priority != NULL)
    master_raises = ecrt_lib_set_irq_thread_priority(sched_get_priority_max(SCHED_FIFO)) == 0;
#endif
  ec_master = ecrt_startup_master(master->index, transport, NULL, 0, master->cpu, master->irq_cpu);
  if (master->irq_cpu >= 0) setfsuid(user_fsuid);
  if (ec_master == NULL) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "userspace master: cannot start master on %s\n", LCEC_MSG_PFX "userspace MainDevice: cannot start MainDevice on %s\n"), interface);
    ec_transport_destroy(transport);
    return NULL;
  }
  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "userspace master started on %s (%s)\n", LCEC_MSG_PFX "userspace MainDevice started on %s (%s)\n"), interface, transport_name);
  // an older master: raised here, and left raised when LinuxCNC stops
  if (master->irq_cpu >= 0 && !master_raises) lcec_raise_irq_threads(master, interface);
  return ec_master;
}
#endif

#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <string.h>
#include <time.h>

/// Helper thread that runs ecrt_master_activate() outside the servo thread.
///
/// In the userspace master, activation stops the master's idle thread
/// (pthread_join), starts the operation thread and may sleep 10 ms for an
/// outstanding FSM datagram. Done in the servo thread, that stalls it for
/// 11-13 ms. The servo thread still makes the first, period-anchored
/// ecrt_master_application_time() call (it sets IgH's dc_ref_time, the
/// SYNC0 phase anchor) and then only posts a semaphore.
typedef struct {
  pthread_t thread;
  sem_t sem;
  int quit;
} lcec_activator_t;

static void ecat_queue_param_sdos(lcec_master_t *master);

static void *lcec_activator_main(void *arg) {
  lcec_master_t *master = (lcec_master_t *)arg;
  lcec_activator_t *act = (lcec_activator_t *)master->activator;
  long long t0;

  while (sem_wait(&act->sem) != 0 && errno == EINTR) {
  }
  if (act->quit) {
    return NULL;
  }

  t0 = rtapi_get_time();
  ecat_queue_param_sdos(master);
  // The master adds its own datagrams (mailbox transfers: SDOs, the object
  // dictionaries it reads by itself a few seconds after start) to each
  // cycle's frames up to what the send interval leaves wire time for. Not
  // told, it assumes 4 ms: at 125 us it put several 512-byte mailbox reads
  // into one cycle and the frames came back after the next cycle had started
  // (working counter zero for ~1.5 s, 3 s after start). The frames are sent
  // partway into the cycle and must be back when the next one starts, so the
  // whole period is too much (still ~115 lost cycles at 125 us, 2026-12-04);
  // half of it lost none and still read every dictionary.
  if (ecrt_master_set_send_interval == NULL) {
    if (master->app_time_period < 4000000) {
      rtapi_print_msg(RTAPI_MSG_WARN,
                      ECAT_T(LCEC_MSG_PFX "master %s: this EtherCAT master cannot be told the servo period; "
                                   "its own SDO traffic may make frames late (linuxcnc-ethercat-uspace 1.9 can)\n", LCEC_MSG_PFX "MainDevice %s: this EtherCAT MainDevice cannot be told the servo period; "
                                   "its own SDO traffic may make frames late (linuxcnc-ethercat-uspace 1.9 can)\n"),
                      master->name);
    }
  } else if (ecrt_master_set_send_interval(master->master, master->app_time_period / 2000)) {
    rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "master %s: could not set the send interval\n", LCEC_MSG_PFX "MainDevice %s: could not set the send interval\n"), master->name);
  }
  if (ecrt_master_activate(master->master)) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failed to activate master %s\n", LCEC_MSG_PFX "failed to activate MainDevice %s\n"), master->name);
    return NULL;  // activated stays 0, so the servo thread keeps skipping this master
  }
  master->process_data = ecrt_domain_data(master->domain);
  master->process_data_len = ecrt_domain_size(master->domain);
#if !defined(__KERNEL__) && defined(EC_HAVE_FRAME_STATS)
  if (fprobe.master == master && fprobe.domain != NULL) fprobe.data = ecrt_domain_data(fprobe.domain);
#endif
  if (master->in_domain != NULL) master->in_data = ecrt_domain_data(master->in_domain);
  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s activated in %lld us (helper thread)\n", LCEC_MSG_PFX "MainDevice %s activated in %lld us (helper thread)\n"), master->name, (rtapi_get_time() - t0) / 1000);

  __atomic_store_n(&master->activated, 1, __ATOMIC_RELEASE);
  ecat_events_add(master->events, ECAT_EV_ACTIVATED, -1, master->app_time_period, 0);
#ifdef LCEC_HAVE_GUARD
  lcec_start_guard(master);
#endif
  return NULL;
}

static int lcec_start_activator(lcec_master_t *master) {
  lcec_activator_t *act = calloc(1, sizeof(*act));
  pthread_attr_t attr;
  struct sched_param param = {0};
  int ret;

  if (act == NULL || sem_init(&act->sem, 0, 0) != 0) {
    free(act);
    return -1;
  }
  master->activator = act;
  pthread_attr_init(&attr);
  pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
  pthread_attr_setschedpolicy(&attr, SCHED_OTHER);
  pthread_attr_setschedparam(&attr, &param);
  ret = pthread_create(&act->thread, &attr, lcec_activator_main, master);
  pthread_attr_destroy(&attr);
  if (ret != 0) {
    sem_destroy(&act->sem);
    free(act);
    master->activator = NULL;
    return -1;
  }
  return 0;
}

static void lcec_stop_activator(lcec_master_t *master) {
  lcec_activator_t *act = (lcec_activator_t *)master->activator;

  if (act == NULL) {
    return;
  }
  act->quit = 1;
  sem_post(&act->sem);  // no effect if the thread already took the semaphore
  pthread_join(act->thread, NULL);
  sem_destroy(&act->sem);
  free(act);
  master->activator = NULL;
}

#ifdef LCEC_HAVE_GUARD
/// The RTAPI module that owns the stop guards' tasks.
static int lcec_guard_module = -1;

#ifndef EC_USPACE_MASTER
#include <sys/ioctl.h>
// From IgH's master/ioctl.h, which libethercat-dev does not install: the
// request "ethercat states" makes, the same from 1.5.2 to 1.7.0.
typedef struct {
  uint16_t slave_position;
  uint8_t al_state;
} lcec_ioctl_slave_state_t;
#define LCEC_IOCTL_SLAVE_STATE _IOW(0xa4, 0x0b, lcec_ioctl_slave_state_t)
#endif

/// Request a state for every slave of the configuration: the userspace
/// master's ecrt_master_request_al_state(); the kernel master's library has
/// no such call, so it is the ioctl of its command-line tool, on a device
/// file of ecat's own (master->kernel_fd). The master then takes the slaves
/// there and keeps them there.
static void lcec_guard_request(lcec_master_t *master, ec_al_state_t state) {
#ifdef EC_USPACE_MASTER
  ecrt_master_request_al_state(master->master, state);
#else
  lcec_slave_t *slave;
  if (master->kernel_fd < 0) return;
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    lcec_ioctl_slave_state_t data = {(uint16_t)slave->index, (uint8_t)state};
    ioctl(master->kernel_fd, LCEC_IOCTL_SLAVE_STATE, &data);
  }
#endif
}

/// The stop guard: an orderly stop without a [HAL]SHUTDOWN script.
///
/// When LinuxCNC (or "halcmd stop") stops the threads, the servo thread no
/// longer calls ecat.write-all, and nothing more happens on the bus until
/// the component is unloaded. Slaves in OP lose their process data and stop
/// in SAFEOP + ERROR (sync manager watchdog 0x001B, synchronization error
/// 0x001A); CiA 402 drives latch a communication fault (0x7500 on the
/// ECT60, which does so after one or two missed cycles).
///
/// The guard is an RTAPI task with the servo period, running beside the
/// servo thread. When a write is more than a quarter period late, it sends
/// the process data itself, unchanged: during a latency spike that is no
/// more than a repeated cycle. After LCEC_GUARD_STOP_CYCLES such cycles in
/// a row, the servo thread has stopped: the guard sets every output to zero
/// and takes the slaves to PREOP, and stops sending once no slave is above
/// PREOP (or after LCEC_GUARD_TIMEOUT). rtapi_app_exit() waits for it. If
/// the servo thread runs again ("halcmd start"), lcec_guard_resumed() takes
/// the slaves back to OP.
/// The guard's last frame: take its answer in before the guard stops
/// sending. Left out, it comes back after the master is released, and the
/// kernel master's idle thread counts it as an unmatched datagram ("1
/// datagram UNMATCHED!" at the next activation, when the operation thread
/// prints its counters). Called before LCEC_GUARD_DONE is stored: the
/// guard's deletion pauses it as soon as it sees DONE.
static void lcec_guard_drain(lcec_master_t *master) {
  long long wait = master->app_time_period / 2;
  struct timespec ts;

  if (wait > LCEC_GUARD_DRAIN_MAX_NS) wait = LCEC_GUARD_DRAIN_MAX_NS;
  ts.tv_sec = 0;
  ts.tv_nsec = (long)wait;
  nanosleep(&ts, NULL);
  rtapi_mutex_get(&master->mutex);
  if (__atomic_load_n(&master->activated, __ATOMIC_ACQUIRE)) {
    ecrt_master_receive(master->master);
    ecrt_domain_process(master->domain);
  }
  rtapi_mutex_give(&master->mutex);
}

static void lcec_guard_tick(lcec_master_t *master) {
  long long period = master->app_time_period;
  long long now, last;
  ec_master_state_t ms;
  int state;

  if (master->hal_data != NULL) {
    hal_set_sint(master->hal_data->guard_state, __atomic_load_n(&master->guard_state, __ATOMIC_ACQUIRE));
  }
  if (!__atomic_load_n(&master->activated, __ATOMIC_ACQUIRE) || period <= 0) {
    return;
  }
  {
    int pending = __atomic_exchange_n(&master->guard_pending, 0, __ATOMIC_ACQ_REL);
    if (pending) lcec_guard_request(master, (ec_al_state_t)pending);   // the take-down's
  }
  state = __atomic_load_n(&master->guard_state, __ATOMIC_ACQUIRE);
  last = __atomic_load_n(&master->last_cycle, __ATOMIC_ACQUIRE);
  now = rtapi_get_time();
  if (state == LCEC_GUARD_DONE || last == 0) {
    return;
  }
  if (now - last <= period + period / 4) {
    master->guard_missed = 0;
    return;
  }

  rtapi_mutex_get(&master->mutex);
  // the servo thread may have run meanwhile
  if (now - __atomic_load_n(&master->last_cycle, __ATOMIC_ACQUIRE) <= period + period / 4) {
    rtapi_mutex_give(&master->mutex);
    master->guard_missed = 0;
    return;
  }
  if (state == LCEC_GUARD_IDLE && ++master->guard_missed >= LCEC_GUARD_STOP_CYCLES) {
    lcec_guard_request(master, EC_AL_STATE_PREOP);
    master->guard_start = now;
    state = LCEC_GUARD_TAKING;
    __atomic_store_n(&master->guard_state, state, __ATOMIC_RELEASE);
    lcec_guard_event(master, state, 0);
  }
  ecat_events_add_limited(master->events, &master->ev_late, ECAT_EV_LATE, -1, (uint32_t)((now - last) / 1000));
  ecrt_master_receive(master->master);
  ecrt_domain_process(master->domain);
  if (state == LCEC_GUARD_TAKING && master->process_data != NULL) {
    memset(master->process_data, 0, master->process_data_len);
  }
  ecrt_domain_queue(master->domain);
  ecrt_master_application_time(master->master, master->app_time_base + now);
  ecrt_master_sync_slave_clocks(master->master);
  ecrt_master_send(master->master);
  memset(&ms, 0, sizeof(ms));
  ecrt_master_state(master->master, &ms);
  rtapi_mutex_give(&master->mutex);
  if (master->hal_data != NULL) {
    hal_set_uint(master->hal_data->guard_cycles, hal_get_uint(master->hal_data->guard_cycles) + 1);
  }

  if (state == LCEC_GUARD_TAKING && ((ms.al_states & 0x0C) == 0 || now - master->guard_start > LCEC_GUARD_TIMEOUT)) {
    lcec_guard_drain(master);
    __atomic_store_n(&master->guard_state, LCEC_GUARD_DONE, __ATOMIC_RELEASE);
    lcec_guard_event(master, LCEC_GUARD_DONE, ms.al_states);
    rtapi_print_msg((ms.al_states & 0x0C) == 0 ? RTAPI_MSG_INFO : RTAPI_MSG_ERR,
        ECAT_T(LCEC_MSG_PFX "master %s: the servo thread stopped; %s after %lld ms, outputs zero\n", LCEC_MSG_PFX "MainDevice %s: the servo thread stopped; %s after %lld ms, outputs zero\n"), master->name,
        (ms.al_states & 0x0C) == 0 ? ECAT_T("slaves taken to PREOP", "SubDevices taken to PREOP") : ECAT_T("slaves still above PREOP", "SubDevices still above PREOP"),
        (now - master->guard_start) / 1000000);
  }
}

static void lcec_guard_task(void *arg) {
  for (;;) {
    lcec_guard_tick((lcec_master_t *)arg);
    rtapi_wait();
  }
}

/// Create a master's stop guard (from rtapi_app_main). It is started once
/// the master is active and the period is known.
static void lcec_create_guard(lcec_master_t *master) {
  master->guard_task = -1;
  master->kernel_fd = -1;
#ifndef EC_USPACE_MASTER
  {
    char path[32];
    rtapi_snprintf(path, sizeof(path), "/dev/EtherCAT%d", master->index);
    master->kernel_fd = open(path, O_RDWR | O_CLOEXEC);
    if (master->kernel_fd < 0) {
      rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "master %s: cannot open %s (%s): at a stop the slaves are not taken to PREOP first\n", LCEC_MSG_PFX "MainDevice %s: cannot open %s (%s): at a stop the SubDevices are not taken to PREOP first\n"),
          master->name, path, strerror(errno));
    }
  }
#endif
  if (lcec_guard_module < 0) {
    lcec_guard_module = rtapi_init(LCEC_MODULE_NAME "_guard");
    if (lcec_guard_module < 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "no stop guard: rtapi_init failed\n");
      return;
    }
  }
  master->guard_task = rtapi_task_new(lcec_guard_task, master, rtapi_prio_next_higher(rtapi_prio_lowest()),
      lcec_guard_module, 65536);
  if (master->guard_task < 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s: no stop guard (rtapi_task_new %d)\n", LCEC_MSG_PFX "MainDevice %s: no stop guard (rtapi_task_new %d)\n"), master->name, master->guard_task);
    master->guard_task = -1;
  }
}

static void lcec_start_guard(lcec_master_t *master) {
  int ret;
  if (master->guard_task < 0) {
    return;
  }
  ret = rtapi_task_start(master->guard_task, master->app_time_period);
  if (ret != 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s: stop guard not started (%d)\n", LCEC_MSG_PFX "MainDevice %s: stop guard not started (%d)\n"), master->name, ret);
  } else {
    master->guard_started = 1;
  }
}

static void lcec_delete_guard(lcec_master_t *master) {
  const struct timespec tick = {0, 5 * 1000 * 1000};
  long long end = rtapi_get_time() + LCEC_GUARD_TIMEOUT + (LCEC_GUARD_STOP_CYCLES + 10) * (long long)master->app_time_period;

  // "halcmd stop" comes just before unloading: let the guard finish taking
  // the slaves to PREOP first
  while (master->guard_task >= 0 && __atomic_load_n(&master->activated, __ATOMIC_ACQUIRE) &&
         __atomic_load_n(&master->guard_state, __ATOMIC_ACQUIRE) != LCEC_GUARD_DONE && rtapi_get_time() < end) {
    nanosleep(&tick, NULL);
  }
  // a task that never started (the component unloaded before the servo
  // thread ran, such as after an error in a later HAL file) has no thread:
  // rtapi_task_delete() would cancel a thread that does not exist
  if (master->guard_task >= 0 && master->guard_started) {
    rtapi_task_pause(master->guard_task);
    rtapi_task_delete(master->guard_task);
  }
  master->guard_task = -1;
  master->guard_started = 0;
  if (master->kernel_fd >= 0) {
    close(master->kernel_fd);
    master->kernel_fd = -1;
  }
}

/// In the servo thread: it runs, and the guard took over meanwhile (halcmd
/// stop, then start): the slaves go back to OP.
static void lcec_guard_resumed(lcec_master_t *master) {
  if (__atomic_load_n(&master->guard_state, __ATOMIC_ACQUIRE) == LCEC_GUARD_IDLE) {
    return;
  }
  __atomic_store_n(&master->guard_state, LCEC_GUARD_IDLE, __ATOMIC_RELEASE);
  lcec_guard_event(master, LCEC_GUARD_IDLE, 0);
  if (!master->taking_down) {
    lcec_guard_request(master, EC_AL_STATE_OP);
  }
  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s: the servo thread runs again; slaves to OP\n", LCEC_MSG_PFX "MainDevice %s: the servo thread runs again; SubDevices to OP\n"), master->name);
}
#endif

#ifdef EC_USPACE_MASTER
/// Deactivate a userspace master and wait until its slaves are in PREOP.
///
/// The kernel master keeps running after LinuxCNC releases it, and its idle
/// thread takes the slaves back to PREOP. The userspace master ends with
/// LinuxCNC, so without this the slaves lose their frames in OP and drop to
/// SAFEOP + ERROR (sync error, SM watchdog). ecrt_master_deactivate() requests
/// PREOP and restarts the idle thread; give it time before the release.
/// Called from rtapi_app_exit(), outside the servo thread.
static void lcec_uspace_deactivate(lcec_master_t *master) {
  const struct timespec period = {0, 10 * 1000 * 1000};  // 10 ms
  const int max_polls = 200;                             // 2 s
  ec_master_state_t ms;
  int i;

  if (!__atomic_exchange_n(&master->activated, 0, __ATOMIC_ACQ_REL)) {
    return;  // never activated: the slaves were not taken past PREOP
  }

  // The servo thread now skips this master. Normally it is already stopped
  // ("halcmd stop" comes before unloading); otherwise let a cycle in
  // progress finish before the domain memory goes away.
  nanosleep(&period, NULL);

  ecrt_master_deactivate(master->master);

  memset(&ms, 0, sizeof(ms));
  for (i = 0; i < max_polls; i++) {
    nanosleep(&period, NULL);
    ecrt_master_state(master->master, &ms);
    if (ms.al_states == 0x02) {  // every responding slave is in PREOP
      rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s: slaves in PREOP after %d ms\n", LCEC_MSG_PFX "MainDevice %s: SubDevices in PREOP after %d ms\n"), master->name, (i + 1) * 10);
      return;
    }
  }
  rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s: slaves not in PREOP after %d ms (AL states 0x%02x)\n", LCEC_MSG_PFX "MainDevice %s: SubDevices not in PREOP after %d ms (AL states 0x%02x)\n"), master->name,
      max_polls * 10, ms.al_states);
}
#else
static ec_master_t *lcec_request_master(lcec_master_t *master) {
  if (master->interface[0]) {
    rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s: interface=\"%s\" is only used by lcec_uspace; the kernel master takes its interface from ethercat.conf\n", LCEC_MSG_PFX "MainDevice %s: interface=\"%s\" is only used by lcec_uspace; the kernel MainDevice takes its interface from ethercat.conf\n"),
        master->name, master->interface);
  }
  if (master->transport[0]) {
    rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s: transport=\"%s\" is only used by lcec_uspace\n", LCEC_MSG_PFX "MainDevice %s: transport=\"%s\" is only used by lcec_uspace\n"),
        master->name, master->transport);
  }
  return ecrt_request_master(master->index);
}
#endif

/// @brief Configure distributed clocks and the PLL defaults, once the servo
/// thread's period is known (the first call of the read function, before the
/// master is activated). The configuration gives a slave's SYNC0 cycle in servo
/// periods; here it becomes nanoseconds.
/// @brief A slave's state change timeouts from the file (0: the master's default),
/// for each transition the master times (fsm_change.c's defaults name them).
static int ecat_state_timeouts(ec_slave_config_t *sc, const LCEC_CONF_STATE_TIMEOUTS_T *t) {
#ifdef EC_HAVE_STATE_TIMEOUT
  static const struct {
    ec_al_state_t from, to;
    int which;  // 0 preop, 1 safeop-op, 2 back-to-init, 3 back-to-safeop
  } map[] = {
      {EC_AL_STATE_INIT, EC_AL_STATE_PREOP, 0},   {EC_AL_STATE_PREOP, EC_AL_STATE_SAFEOP, 1},
      {EC_AL_STATE_SAFEOP, EC_AL_STATE_OP, 1},    {EC_AL_STATE_PREOP, EC_AL_STATE_INIT, 2},
      {EC_AL_STATE_SAFEOP, EC_AL_STATE_INIT, 2},  {EC_AL_STATE_OP, EC_AL_STATE_INIT, 2},
      {EC_AL_STATE_SAFEOP, EC_AL_STATE_PREOP, 2}, {EC_AL_STATE_OP, EC_AL_STATE_PREOP, 2},
      {EC_AL_STATE_OP, EC_AL_STATE_SAFEOP, 3},
  };
  const uint32_t ms[4] = {t->preop, t->safeop_op, t->back_to_init, t->back_to_safeop};
  size_t i;
  for (i = 0; i < sizeof(map) / sizeof(map[0]); i++) {
    if (ms[map[i].which] && ecrt_slave_config_state_timeout(sc, map[i].from, map[i].to, ms[map[i].which]) != 0)
      return -1;
  }
#ifdef EC_HAVE_SDO_TIMEOUT
  if (t->sdo_response && ecrt_slave_config_sdo_timeout(sc, t->sdo_response) != 0) return -1;
#else
  if (t->sdo_response)
    rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "this master has no per-slave SDO timeout (1.6 or later): "
        "sdo-timeout-ms ignored, the master's 1000 ms is used\n", LCEC_MSG_PFX "this MainDevice has no per-slave SDO timeout (1.6 or later): "
        "sdo-timeout-ms ignored, the MainDevice's 1000 ms is used\n"));
#endif
  return 0;
#else
  (void)sc;
  (void)t;
  rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "this master has no per-slave state timeouts: state-timeouts-ms ignored\n", LCEC_MSG_PFX "this MainDevice has no per-slave state timeouts: state-timeouts-ms ignored\n"));
  return 0;
#endif
}

static void ecat_config_eoe(lcec_master_t *master) {
#ifdef EC_HAVE_SET_IP
  lcec_slave_t *slave;
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    LCEC_CONF_EOE_T *e = slave->eoe_conf;
    struct in_addr a;
    int err = 0;
    if (e == NULL) continue;
    if (e->given & LCEC_EOE_MAC) err |= ecrt_slave_config_eoe_mac_address(slave->config, e->mac);
    if (e->given & LCEC_EOE_IP) {
      a.s_addr = e->ip;
      err |= ecrt_slave_config_eoe_ip_address(slave->config, a);
    }
    if (e->given & LCEC_EOE_MASK) {
      a.s_addr = e->mask;
      err |= ecrt_slave_config_eoe_subnet_mask(slave->config, a);
    }
    if (e->given & LCEC_EOE_GATEWAY) {
      a.s_addr = e->gateway;
      err |= ecrt_slave_config_eoe_default_gateway(slave->config, a);
    }
    if (e->given & LCEC_EOE_DNS) {
      a.s_addr = e->dns;
      err |= ecrt_slave_config_eoe_dns_address(slave->config, a);
    }
    if (e->given & LCEC_EOE_HOSTNAME) err |= ecrt_slave_config_eoe_hostname(slave->config, e->hostname);
    if (e->given & LCEC_EOE_HOST_IP) {
#ifdef EC_HAVE_EOE_HOST_ADDRESS
      struct in_addr m = {.s_addr = e->mask};
      a.s_addr = e->host_ip;
      err |= ecrt_slave_config_eoe_host_address(slave->config, a, m);
#elif !defined(EC_USPACE_MASTER)
      // IgH's kernel master makes eoe<master>s<position> but leaves its address to the system
      rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "slave %s.%s: the kernel master does not give eoe%ds%d the computer's "
          "address (eoe.host-ip): the system does (EtherCAT Setup's EoE card has the lines)\n", LCEC_MSG_PFX "SubDevice %s.%s: the kernel "
          "MainDevice does not give eoe%ds%d the computer's address (eoe.host-ip): the system does (EtherCAT Setup's EoE card has "
          "the lines)\n"), master->name, slave->name, master->index, (int)slave->index);
#else
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: this master cannot set eoe.host-ip (it is older than the "
          "function): give the slave's network device its address by hand\n", LCEC_MSG_PFX "SubDevice %s.%s: this MainDevice cannot set eoe.host-ip (it is older than the "
          "function): give the SubDevice's network device its address by hand\n"), master->name, slave->name);
#endif
    }
    if (err) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: cannot set the EoE parameters\n", LCEC_MSG_PFX "SubDevice %s.%s: cannot set the EoE parameters\n"), master->name, slave->name);
    } else {
      rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "slave %s.%s: EoE parameters set (IP %s)\n", LCEC_MSG_PFX "SubDevice %s.%s: EoE parameters set (IP %s)\n"), master->name, slave->name,
          (e->given & LCEC_EOE_IP) ? inet_ntoa((struct in_addr){.s_addr = e->ip}) : "unchanged");
    }
  }
#else
  lcec_slave_t *slave;
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    if (slave->eoe_conf != NULL) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: this master has no EoE: eoe: is ignored\n", LCEC_MSG_PFX "SubDevice %s.%s: this MainDevice has no EoE: eoe: is ignored\n"), master->name, slave->name);
    }
  }
#endif
}

/// The DC reference clock: the first slave of the file with `dc:` (ETG.1020
/// 21.1, see ecat_ref_clock_choice). Without this the master takes the first
/// DC-capable slave on the bus, which may be one the file leaves unused: it
/// then requests OP of it (the reference clock always gets OP), which an
/// unconfigured drive refuses.
static void ecat_select_ref_clock(lcec_master_t *master) {
  lcec_slave_t *slave;
  int *position, *has_dc;
  int n = 0, i;

  master->ref_clock_index = -1;
  for (slave = master->first_slave; slave != NULL; slave = slave->next) n++;
  if (n == 0) return;
  position = LCEC_ALLOCATE_ARRAY(int, n);
  has_dc = LCEC_ALLOCATE_ARRAY(int, n);
  if (position == NULL || has_dc == NULL) {
    if (position != NULL) lcec_free(position);
    if (has_dc != NULL) lcec_free(has_dc);
    return;
  }
  for (i = 0, slave = master->first_slave; slave != NULL; slave = slave->next, i++) {
    position[i] = slave->index;
    has_dc[i] = slave->dc_conf != NULL && slave->dc_conf->assignActivate != 0;  // 0x0000: free run
  }
  i = ecat_ref_clock_choice(position, has_dc, n);
  lcec_free(position);
  lcec_free(has_dc);
  if (i < 0) return;
  for (slave = master->first_slave; i > 0; slave = slave->next) i--;
  master->ref_clock_index = slave->index;
  if (ecrt_master_select_reference_clock(master->master, slave->config) != 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s: could not make slave %s (position %d) the DC reference clock\n", LCEC_MSG_PFX "MainDevice %s: could not make SubDevice %s (position %d) the DC reference clock\n"),
        master->name, slave->name, slave->index);
    return;
  }
  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s: DC reference clock is slave %s (position %d), the first with dc:\n", LCEC_MSG_PFX "MainDevice %s: DC reference clock is SubDevice %s (position %d), the first with dc:\n"),
      master->name, slave->name, slave->index);
}

/// Long-term monitoring (ecat_monitor_core.h): the requests it reads with,
/// made before activation. Each slave gets one register request; a DC slave
/// (one with dc:) also SDO requests for 0x1C32:0B and :0C, which ETG.1020
/// gives slaves that synchronise (one that has not got them aborts once, and
/// is not asked again).
static void ecat_monitor_setup(lcec_master_t *master) {
  lcec_slave_t *slave;

  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    int dc = slave->dc_conf != NULL && slave->dc_conf->assignActivate != 0;
    slave->mon_reg = ecrt_slave_config_create_reg_request(slave->config, 0x14);
    hal_set_sint(slave->hal_state_data->inputs_after_sync0, -1);
    hal_set_sint(slave->hal_state_data->outputs_before_sync0, -1);
#ifdef RTAPI_TASK_PLL_SUPPORT
    // its timing around SYNC0: a slave with SYNC0 (0x0981 bit 1) and process data
    ecat_slavetime_init(&slave->st);
    slave->st_sm[ECAT_ST_IN] = slave->st_sm[ECAT_ST_OUT] = -1;
    if (dc && (slave->dc_conf->assignActivate & 0x0200) != 0) {
      const ec_sync_info_t *si;
      for (si = slave->sync_info; si != NULL && si->index != 0xff; si++) {
        int side = si->dir == EC_DIR_INPUT ? ECAT_ST_IN : si->dir == EC_DIR_OUTPUT ? ECAT_ST_OUT : -1;
        if (side >= 0 && si->n_pdos > 0 && slave->st_sm[side] < 0) slave->st_sm[side] = si->index;
      }
      if (slave->st_sm[ECAT_ST_IN] >= 0 || slave->st_sm[ECAT_ST_OUT] >= 0)
        slave->st_reg = ecrt_slave_config_create_reg_request(slave->config, 16);
    }
#endif
    if (dc) {
      slave->mon_sdo[0] = ecrt_slave_config_create_sdo_request(slave->config, 0x1C32, 0x0B, 2);
      slave->mon_sdo[1] = ecrt_slave_config_create_sdo_request(slave->config, 0x1C32, 0x0C, 2);
      if (slave->mon_sdo[0] != NULL) ecrt_sdo_request_timeout(slave->mon_sdo[0], 1000);
      if (slave->mon_sdo[1] != NULL) ecrt_sdo_request_timeout(slave->mon_sdo[1], 1000);
    }
  }
}

/// One step of a slave's monitoring round: start the next read, or take the
/// value of the one that finished. A round reads the error counters, the
/// watchdog counters and (a DC slave that is not the reference clock) the
/// system time difference every second, and every tenth round 0x1C32:0B/:0C.
/// Called every cycle; a request still busy is left until the next.
static void ecat_monitor_slave(lcec_master_t *master, lcec_slave_t *slave, uint64_t now) {
  ec_reg_request_t *reg = slave->mon_reg;
  ec_request_state_t st;
  int k;

  if (reg == NULL) return;
  for (;;) {
    switch (slave->mon_step) {
      case 0:  // idle until the next round
        if (now - slave->mon_round_ns < 1000000000ull || !slave->state.online) return;
        slave->mon_round_ns = now;
        slave->mon_rounds++;
        if (ecrt_reg_request_read(reg, 0x0300, 0x14) != 0) return;
        slave->mon_step = 1;
        return;
      case 1:  // the error counters
        st = ecrt_reg_request_state(reg);
        if (st == EC_REQUEST_BUSY) return;
        if (st == EC_REQUEST_SUCCESS) ecat_mon_errors(master->events, &slave->mon, now, ecrt_reg_request_data(reg));
        ecrt_reg_request_read(reg, 0x0110, 2);
        slave->mon_step = 10;
        return;
      case 10:  // the ports with communication (ESC DL status)
        st = ecrt_reg_request_state(reg);
        if (st == EC_REQUEST_BUSY) return;
        if (st == EC_REQUEST_SUCCESS) ecat_mon_ports(&slave->mon, EC_READ_U16(ecrt_reg_request_data(reg)));
        ecrt_reg_request_read(reg, 0x0440, 4);
        slave->mon_step = 2;
        return;
      case 2:  // the watchdog counters
        st = ecrt_reg_request_state(reg);
        if (st == EC_REQUEST_BUSY) return;
        if (st == EC_REQUEST_SUCCESS)
          // not in the take-down: the slaves leave OP, and their process data watchdog
          // expires 100 ms later (the ECT60's goes on in PREOP), before the master's
          // operational flag has followed
          ecat_mon_watchdogs(master->events, &slave->mon, now, ecrt_reg_request_data(reg),
                             slave->state.operational && !master->taking_down);
        if (slave->mon.dc) {
          ecrt_reg_request_read(reg, 0x092C, 4);
          slave->mon_step = 3;
          return;
        }
        slave->mon_step = 4;
        continue;
      case 3:  // the system time difference
        st = ecrt_reg_request_state(reg);
        if (st == EC_REQUEST_BUSY) return;
        if (st == EC_REQUEST_SUCCESS) {
          ecat_mon_dc(master->events, &slave->mon, now, EC_READ_U32(ecrt_reg_request_data(reg)), slave->state.operational);
          ecat_dcsync_read(&slave->dcsync, EC_READ_U32(ecrt_reg_request_data(reg)));
        }
        slave->mon_step = 4;
        continue;
      case 4:  // every tenth round: the SDOs
      case 5:
        k = slave->mon_step - 4;
        if (slave->mon_rounds % 10 != 1 || slave->mon_sdo[k] == NULL) {
          slave->mon_step = k == 0 ? 5 : 8;
          continue;
        }
        ecrt_sdo_request_read(slave->mon_sdo[k]);
        slave->mon_step = 6 + k;
        return;
      case 6:  // 0x1C32:0B, 0x1C32:0C
      case 7:
        k = slave->mon_step - 6;
        st = ecrt_sdo_request_state(slave->mon_sdo[k]);
        if (st == EC_REQUEST_BUSY) return;
        if (st == EC_REQUEST_SUCCESS && ecrt_sdo_request_data_size(slave->mon_sdo[k]) >= 2) {
          ecat_mon_sync(master->events, &slave->mon, now, k == 0 ? ECAT_MON_SM_MISSED : ECAT_MON_TOO_SMALL,
              EC_READ_U16(ecrt_sdo_request_data(slave->mon_sdo[k])));
        } else if (st == EC_REQUEST_ERROR) {
          slave->mon_sdo[k] = NULL;  // the slave has not got it: not asked again
        }
        slave->mon_step = k == 0 ? 5 : 8;
        continue;
      default:  // the round is done
        ecat_mon_slave_period(master->events, &slave->mon, now);
        hal_set_sint(slave->hal_state_data->dc_diff, slave->mon.dc_diff);
        hal_set_uint(slave->hal_state_data->dc_diff_max, slave->mon.dc_max_all);
        hal_set_uint(slave->hal_state_data->error_count, slave->mon.total);
        slave->mon_step = 0;
        return;
    }
  }
}

/// Long-term monitoring, every cycle after activation.
#ifdef RTAPI_TASK_PLL_SUPPORT
/// A slave's timing around SYNC0 (ecat_slavetime.h), one side at a time: the
/// latch bits set in the side's sync manager's Activate register, then 0x0920
/// and 0x09F0..0x09FF read until the side has its samples, and the register
/// put back; the other side a second later. A slave whose ESC latches nothing
/// is not asked again. Called every cycle, like ecat_monitor_slave.
static void ecat_slavetime_step(lcec_master_t *master, lcec_slave_t *slave, uint64_t now) {
  ec_reg_request_t *reg = slave->st_reg;
  ec_request_state_t st = EC_REQUEST_SUCCESS;
  uint8_t *data;
  uint16_t act;
  int64_t period;

  if (reg == NULL || slave->st_step == 9) return;
  if (slave->st_step != 0) {
    st = ecrt_reg_request_state(reg);
    if (st == EC_REQUEST_BUSY) return;
  }
  data = ecrt_reg_request_data(reg);
  if (slave->st_step == 0) {
    // the slave in OP, the DC phase settled; the side it has
    if (now < slave->st_next_ns || !slave->state.operational || !master->dc_app_offset_valid ||
        !hal_get_bool(master->hal_data->dc_phased))
      return;
    if (slave->st_sm[slave->st_side] < 0) slave->st_side ^= 1;
  }
  act = 0x0806 + 8 * slave->st_sm[slave->st_side];
  switch (slave->st_step) {
    case 0:
      if (ecrt_reg_request_read(reg, act, 1) == 0) slave->st_step = 1;
      return;
    case 1:  // its Activate register: the latch bits on
      if (st != EC_REQUEST_SUCCESS) break;
      slave->st_activate = EC_READ_U8(data) & 0x3F;
      EC_WRITE_U8(data, slave->st_activate | ecat_slavetime_latch_bits(slave->st_side));
      if (ecrt_reg_request_write(reg, act, 1) == 0) slave->st_step = 2;
      return;
    case 2:  // the system time offset
      if (st != EC_REQUEST_SUCCESS) {
        slave->st.unmeasurable = 1;
        slave->st_step = 5;
        return;
      }
      ecrt_reg_request_read(reg, 0x0920, 4);
      slave->st_step = 3;
      return;
    case 3:
      if (st != EC_REQUEST_SUCCESS) {
        slave->st_step = 5;
        return;
      }
      slave->st_offset = EC_READ_U32(data);
      ecrt_reg_request_read(reg, 0x09F0, 16);
      slave->st_step = 4;
      return;
    case 4:  // the event times
      period = slave->dc_conf->sync0Cycle > 0 ? slave->dc_conf->sync0Cycle : master->app_time_period;
      if (st == EC_REQUEST_SUCCESS && slave->state.operational &&
          ecat_slavetime_sample(&slave->st, slave->st_side, data, slave->st_offset,
                                master->app_time_last + master->dc_app_offset,
                                master->app_start_time + slave->dc_conf->sync0Shift, period) < 2 &&
          !slave->st.unmeasurable) {
        ecrt_reg_request_read(reg, 0x09F0, 16);
        return;
      }
      slave->st_step = 5;
      return;
    case 5:  // the register put back
      EC_WRITE_U8(data, slave->st_activate);
      ecrt_reg_request_write(reg, act, 1);
      slave->st_step = 6;
      return;
    default:
      hal_set_sint(slave->hal_state_data->inputs_after_sync0, slave->st.in_time);
      hal_set_sint(slave->hal_state_data->outputs_before_sync0, slave->st.out_time);
      if (slave->st.unmeasurable) {
        slave->st_step = 9;
        return;
      }
      slave->st_side ^= 1;
      break;
  }
  slave->st_step = 0;
  slave->st_next_ns = now + 1000000000ull;
}

/// The auto-shift margins from the slaves' measured timing: for each side the
/// largest need (ecat_slavetime_margin), the default for a slave not (yet)
/// measured. Written into the margin pins unless they were set by hand (their
/// value is not the one ecat put there).
static void ecat_slavetime_margins(lcec_master_t *master) {
  int64_t def = lcec_autoshift_default_margin(master->app_time_period), need[2] = {-1, -1};
  hal_uint_t *pins[2] = {&master->hal_data->auto_shift_margin, &master->hal_data->auto_shift_input_margin};
  lcec_slave_t *slave;
  int k;

  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    if (slave->st_reg == NULL) continue;
    for (k = 0; k < 2; k++) {
      int side = k == 0 ? ECAT_ST_OUT : ECAT_ST_IN;
      int32_t t = side == ECAT_ST_OUT ? slave->st.out_time : slave->st.in_time;
      int64_t m = t >= 0 ? ecat_slavetime_margin(t) : def;
      if (slave->st_sm[side] >= 0 && m > need[k]) need[k] = m;
    }
  }
  for (k = 0; k < 2; k++) {
    if (need[k] < 0 || need[k] == master->margins_set[k]) continue;
    if ((int64_t)hal_get_uint(*pins[k]) != master->margins_set[k]) continue;  // set by hand
    hal_set_uint(*pins[k], (rtapi_u32)need[k]);
    master->margins_set[k] = need[k];
  }
}
#endif

static void ecat_monitor(lcec_master_t *master) {
  lcec_slave_t *slave;
  uint64_t now = ecat_events_now();

  if (!master->mon_started) {
    master->mon_started = 1;
    ecat_mon_master_init(&master->mon, now);
#ifdef EC_HAVE_FRAME_STATS
    ecat_events_add(master->events, ECAT_EV_MON_START, -1, ecrt_master_frame_stats != NULL, 0);
#else
    ecat_events_add(master->events, ECAT_EV_MON_START, -1, 0, 0);
#endif
    for (slave = master->first_slave; slave != NULL; slave = slave->next) {
      int dc = slave->dc_conf != NULL && slave->dc_conf->assignActivate != 0 && slave->index != master->ref_clock_index;
      ecat_mon_slave_init(&slave->mon, slave->index, dc, now);
    }
  }
  // the single-miss rule: tell the operator, the first at once, then at most once a minute
  {
    uint32_t n = ecat_hold_report(&master->hold, now);
    if (n && n == master->hold.held_all) {
      rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: a servo cycle without valid process data (its frame came back "
          "too late); the drives kept running. The servo thread is at times too slow for its period: see the event "
          "log in EtherCAT Setup.\n", master->name);
    } else if (n) {
      rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: %u more servo cycle%s without valid process data (%u since the "
          "start); the drives kept running.\n", master->name, (unsigned)n, n == 1 ? "" : "s",
          (unsigned)master->hold.held_all);
    }
  }
  // the cycles whose frame came back incomplete, while every slave of the file is in OP
  // (not during a take-down: the slaves leave OP on request, and the cycles until all_op drops are no fault)
  if (master->all_op && !master->taking_down) {
    ecat_mon_wc(&master->mon, master->domain_state.wc_state);
    hal_set_uint(master->hal_data->wc_bad_cycles, master->mon.wc_bad_all);
  }
#ifdef EC_HAVE_FRAME_STATS
  // the frames the master lost: once a second, after this cycle's receive
  if (ecrt_master_frame_stats != NULL && now - master->mon_frames_ns >= 1000000000ull) {
    ec_master_frame_stats_t fs;
    master->mon_frames_ns = now;
    fs.size = sizeof(fs);
    rtapi_mutex_get(&master->mutex);
    int ok = ecrt_master_frame_stats(master->master, &fs) == 0;
    rtapi_mutex_give(&master->mutex);
    if (ok) {
      ecat_mon_frames(master->events, &master->mon, now, fs.tx_frames, fs.rx_frames);
      hal_set_uint(master->hal_data->frames_lost, master->mon.lost_all);
    }
  }
#endif
  ecat_mon_master_period(master->events, &master->mon, now);
  rtapi_mutex_get(&master->mutex);
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    ecat_monitor_slave(master, slave, now);
#ifdef RTAPI_TASK_PLL_SUPPORT
    ecat_slavetime_step(master, slave, now);
#endif
  }
  rtapi_mutex_give(&master->mutex);
#ifdef RTAPI_TASK_PLL_SUPPORT
  if (master->auto_shift) ecat_slavetime_margins(master);
#endif
}

/// Queues the slave's SDOs (init-cmds and settings, in their order) with the master: written
/// in PREOP whenever the master configures the slave.
/// A setting from a parameter that keeps the slave's own value: not written (ecat_apply_sdoparams).
static int ecat_sdo_skipped(lcec_slave_t *slave, const lcec_slave_sdoconf_t *sdo) {
  int k;
  for (k = 0; k < slave->n_sdo_params; k++)
    if (slave->sdo_params[k].sdo == sdo) return slave->sdo_params[k].skip;
  return 0;
}

static void ecat_queue_sdos(lcec_master_t *master, lcec_slave_t *slave) {
  lcec_slave_sdoconf_t *sdo_config;
  if (slave->sdo_config != NULL) {
    for (sdo_config = slave->sdo_config; sdo_config->index != 0xffff;
         sdo_config = (lcec_slave_sdoconf_t *)&sdo_config->data[sdo_config->length]) {
      if (ecat_sdo_skipped(slave, sdo_config)) continue;
      if (sdo_config->subindex == LCEC_CONF_SDO_COMPLETE_FROM1) {
#ifdef EC_HAVE_COMPLETE_SDO_FROM
        if (ecrt_slave_config_complete_sdo_from(slave->config, sdo_config->index, 1, &sdo_config->data[0],
                                               sdo_config->length) != 0)
#endif
        {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failed to configure slave %s.%s sdo %04x:01 (complete access; "
              "needs a master with ecrt_slave_config_complete_sdo_from)\n", LCEC_MSG_PFX "failed to configure SubDevice %s.%s sdo %04x:01 (complete access; "
              "needs a MainDevice with ecrt_slave_config_complete_sdo_from)\n"), master->name, slave->name, sdo_config->index);
        }
      } else if (sdo_config->subindex == LCEC_CONF_SDO_COMPLETE_SUBIDX) {
        if (ecrt_slave_config_complete_sdo(slave->config, sdo_config->index, &sdo_config->data[0], sdo_config->length) != 0) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failed to configure slave %s.%s sdo %04x (complete)\n", LCEC_MSG_PFX "failed to configure SubDevice %s.%s sdo %04x (complete)\n"), master->name,
              slave->name, sdo_config->index);
        }
      } else {
        if (lcec_write_sdo(slave, sdo_config->index, sdo_config->subindex, &sdo_config->data[0], sdo_config->length) != 0) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failed to configure slave %s.%s sdo %04x:%02x\n", LCEC_MSG_PFX "failed to configure SubDevice %s.%s sdo %04x:%02x\n"), master->name, slave->name,
              sdo_config->index, sdo_config->subindex);
        }
      }
    }
  }
}

/// Makes the parameters of the slave's settings with param: (<slave>.<param>, HAL's type for
/// the setting's, the file's value). 0 or an error.
static int ecat_make_sdoparams(lcec_master_t *master, lcec_slave_t *slave) {
  int k, err;
  for (k = 0; k < slave->n_sdo_params; k++) {
    ecat_sdoparam_slot_t *p = &slave->sdo_params[k];
    size_t len = p->sdo->length;
    const uint8_t *d = p->sdo->data;
    // no value in the file: the slave's own is the start value (read now, at load, not in real time)
    if (p->from_slave && lcec_read_sdo(slave, p->sdo->index, p->sdo->subindex, p->sdo->data, len) != 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: %s.%s has no value in the configuration and the "
          "slave's own (setting %04x:%02x) could not be read\n", LCEC_MSG_PFX "SubDevice %s.%s: %s.%s has no value in the configuration and the "
          "SubDevice's own (setting %04x:%02x) could not be read\n"), master->name, slave->name, slave->name, p->name,
          p->sdo->index, p->sdo->subindex);
      return -EIO;
    }
    switch (p->kind) {
      case ECAT_SDOPARAM_BOOL:
        err = lcec_param_newf(HAL_BOOL, HAL_RW, &p->b, "%s.%s", slave->name, p->name);
        if (err == 0) hal_set_bool(p->b, d[0] != 0);
        break;
      case ECAT_SDOPARAM_SIGNED:
      case ECAT_SDOPARAM_UNSIGNED:
        if (!ECAT_HAL_64 && len > 4) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: setting %04x:%02x: param needs a whole number of "
              "64 bits, and HAL has 32 in this LinuxCNC (2.10 has 64)\n", LCEC_MSG_PFX "SubDevice %s.%s: setting %04x:%02x: param needs a whole number of "
              "64 bits, and HAL has 32 in this LinuxCNC (2.10 has 64)\n"), master->name, slave->name, p->sdo->index,
              p->sdo->subindex);
          return -EINVAL;
        }
        if (p->kind == ECAT_SDOPARAM_SIGNED) {
          err = lcec_param_newf(HAL_SINT, HAL_RW, &p->si, "%s.%s", slave->name, p->name);
          if (err == 0) hal_set_sint(p->si, (rtapi_sint)ecat_sdoparam_get_sint(len, d));
        } else {
          err = lcec_param_newf(HAL_UINT, HAL_RW, &p->ui, "%s.%s", slave->name, p->name);
          if (err == 0) hal_set_uint(p->ui, (rtapi_uint)ecat_sdoparam_get_uint(len, d));
        }
        break;
      case ECAT_SDOPARAM_FLOAT:
        err = lcec_param_newf(HAL_REAL, HAL_RW, &p->r, "%s.%s", slave->name, p->name);
        if (err == 0) hal_set_real(p->r, ecat_sdoparam_get_real(len, d));
        break;
      default:
        err = -EINVAL;
    }
    if (err != 0) return err;
    // for a change while LinuxCNC runs (ecat_sdoparams_live); made now, before activation
    p->req = ecrt_slave_config_create_sdo_request(slave->config, p->sdo->index, p->sdo->subindex, len);
    if (p->req == NULL) {
      rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "slave %s.%s: no SDO request for %s.%s: a change while LinuxCNC "
          "runs is not written\n", LCEC_MSG_PFX "SubDevice %s.%s: no SDO request for %s.%s: a change while LinuxCNC "
          "runs is not written\n"), master->name, slave->name, slave->name, p->name);
    } else {
      ecrt_sdo_request_timeout(p->req, 1000);
    }
  }
  return 0;
}

/// A setting's parameter's value now, as the setting's bytes into out. 0, or -1 when it does
/// not fit the setting.
static int ecat_sdoparam_bytes(const ecat_sdoparam_slot_t *p, uint8_t *out) {
  size_t len = p->sdo->length;
  switch (p->kind) {
    case ECAT_SDOPARAM_BOOL:
      out[0] = hal_get_bool(p->b) ? 1 : 0;
      return 0;
    case ECAT_SDOPARAM_SIGNED:
      return ecat_sdoparam_sint(len, (int64_t)hal_get_sint(p->si), out);
    case ECAT_SDOPARAM_UNSIGNED:
      return ecat_sdoparam_uint(len, (uint64_t)hal_get_uint(p->ui), out);
    case ECAT_SDOPARAM_FLOAT:
      return ecat_sdoparam_real(len, hal_get_real(p->r), out);
  }
  return -1;
}

/// At the first cycle: the settings from parameters take the parameters' values (the HAL files
/// have run). -1 when a value does not fit its setting. The slave's SDOs are queued later, by
/// ecat_queue_param_sdos, outside the servo thread.
static int ecat_apply_sdoparams(lcec_slave_t *slave) {
  int k, failed = 0;
  for (k = 0; k < slave->n_sdo_params; k++) {
    ecat_sdoparam_slot_t *p = &slave->sdo_params[k];
    uint8_t own[8];
    memcpy(own, p->sdo->data, p->sdo->length);
    if (ecat_sdoparam_bytes(p, p->sdo->data) != 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "%s.%s does not fit setting %04x:%02x (%u bytes); the master is not "
          "started\n", LCEC_MSG_PFX "%s.%s does not fit setting %04x:%02x (%u bytes); the MainDevice is not "
          "started\n"), slave->name, p->name, p->sdo->index, p->sdo->subindex, (unsigned int)p->sdo->length);
      failed = 1;
    }
    memcpy(p->used, p->sdo->data, p->sdo->length);
    // the slave's own value, not changed by the HAL files: nothing to write
    p->skip = p->from_slave && memcmp(own, p->sdo->data, p->sdo->length) == 0;
    ecat_sdolive_init(&p->live, p->sdo->length, p->used);
  }
  return failed ? -1 : 0;
}

/// The SDOs of the slaves with settings from parameters, held back at load until the first
/// cycle gave the parameters' values. Each is downloaded at once (lcec_write_sdo waits for the
/// slave's answer, ~13 ms over the mailbox), so this runs before activation in the helper
/// thread, never in the servo thread: there six of them stalled it for 79 ms (2026-12-07).
static void ecat_queue_param_sdos(lcec_master_t *master) {
  lcec_slave_t *slave;
  for (slave = master->first_slave; slave != NULL; slave = slave->next)
    if (slave->n_sdo_params > 0) ecat_queue_sdos(master, slave);
}

/// A parameter changed while LinuxCNC runs is written to the slave (the user's design, 2026-12-07):
/// on change only, not more often than once per 5 s, through an SDO request that is only looked
/// at here (never waited for). When the slave comes back to OP after leaving it, the master has
/// written the start value with the configuration: the current value is written back. A refusal
/// or a value that does not fit is said as an error, the level motion shows in the GUI's error
/// window, and in the flight recorder; written values only in the recorder.
static void ecat_sdoparams_live(lcec_master_t *master, lcec_slave_t *slave) {
  int k, op = slave->state.operational;
  for (k = 0; k < slave->n_sdo_params; k++) {
    ecat_sdoparam_slot_t *p = &slave->sdo_params[k];
    size_t len = p->sdo->length;
    uint32_t obj = (uint32_t)p->sdo->index << 8 | p->sdo->subindex;
    uint8_t now[8];
    char text[32];
    if (p->req == NULL) continue;
    if (p->live.busy) {
      ec_request_state_t st = ecrt_sdo_request_state(p->req);
      if (st == EC_REQUEST_BUSY || st == EC_REQUEST_UNUSED) continue;
      ecat_sdoparam_format(p->kind, len, p->live.sent, text, sizeof(text));
      if (st == EC_REQUEST_SUCCESS) {
        ecat_sdolive_done(&p->live, len, 1);
        rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "%s.%s = %s written to the slave (setting %04x:%02x)\n", LCEC_MSG_PFX "%s.%s = %s written to the SubDevice (setting %04x:%02x)\n"),
            slave->name, p->name, text, p->sdo->index, p->sdo->subindex);
        ecat_events_add(master->events, ECAT_EV_PARAM_WRITE, slave->index, obj, ECAT_PARAM_WRITTEN);
      } else {
        char had[32];
        ecat_sdolive_done(&p->live, len, 0);
        ecat_sdoparam_format(p->kind, len, p->live.applied, had, sizeof(had));
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "%s.%s = %s: the slave did not take it (setting %04x:%02x); it "
            "keeps %s. Tried again when the value changes\n", LCEC_MSG_PFX "%s.%s = %s: the SubDevice did not take it (setting %04x:%02x); it "
            "keeps %s. Tried again when the value changes\n"), slave->name, p->name, text, p->sdo->index,
            p->sdo->subindex, had);
        ecat_events_add(master->events, ECAT_EV_PARAM_WRITE, slave->index, obj, ECAT_PARAM_REFUSED);
      }
    }
    if (op && !p->was_op && p->seen_op) ecat_sdolive_restart(&p->live, len, p->used);
    if (op) p->seen_op = 1;
    p->was_op = op;
    if (!op) continue;
    if (ecat_sdoparam_bytes(p, now) != 0) {
      if (!p->misfit) {
        rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s.%s does not fit setting %04x:%02x (%u bytes): not written\n",
            slave->name, p->name, p->sdo->index, p->sdo->subindex, (unsigned int)len);
        ecat_events_add(master->events, ECAT_EV_PARAM_WRITE, slave->index, obj, ECAT_PARAM_MISFIT);
        p->misfit = 1;
      }
      continue;
    }
    p->misfit = 0;
    if (ecat_sdolive_due(&p->live, len, now, rtapi_get_time())) {
      memcpy(ecrt_sdo_request_data(p->req), now, len);
      ecrt_sdo_request_write(p->req);
      ecat_sdolive_started(&p->live, len, now, rtapi_get_time());
    }
  }
}

static void ecat_config_dc(lcec_master_t *master) {
  lcec_slave_t *slave;

  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s: servo period %u ns\n", LCEC_MSG_PFX "MainDevice %s: servo period %u ns\n"), master->name, master->app_time_period);
  // sync0-shift-ns: auto starts in the middle of the period, and chooses
  // once the frames' timing has been measured
  if (master->auto_shift) {
    master->global_shift_time = master->app_time_period / 2;
  }
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    int k;
    // init-cmds from: cycle-time (0x1C32:02 and the like): the servo period, now known
    for (k = 0; k < slave->n_cycle_sdos; k++) {
      uint8_t ns[4];
      EC_WRITE_U32(ns, master->app_time_period);
      if (ecrt_slave_config_sdo(slave->config, slave->cycle_sdos[k]->index, slave->cycle_sdos[k]->subindex, ns, 4) != 0)
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: failed to configure sdo %04x:%02x (cycle time)\n", LCEC_MSG_PFX "SubDevice %s.%s: failed to configure sdo %04x:%02x (cycle time)\n"),
            master->name, slave->name, slave->cycle_sdos[k]->index, slave->cycle_sdos[k]->subindex);
    }
    if (slave->dc_conf == NULL) {
      continue;
    }
    slave->dc_conf->sync0Cycle *= master->app_time_period;
    slave->dc_conf->sync1Cycle = ecat_sync1_cycle(slave->dc_conf->sync1Cycle, slave->dc_conf->sync0Cycle,
                                                  slave->dc_conf->sync1Shift);
    ecrt_slave_config_dc(slave->config, slave->dc_conf->assignActivate, slave->dc_conf->sync0Cycle, slave->dc_conf->sync0Shift,
        slave->dc_conf->sync1Cycle, slave->dc_conf->sync1Shift);
    rtapi_print_msg(RTAPI_MSG_DBG,
        ECAT_T(LCEC_MSG_PFX "configuring DC for slave %s.%s: assignActivate=x%x sync0Cycle=%d sync0Shift=%d sync1Cycle=%d sync1Shift=%d\n", LCEC_MSG_PFX "configuring DC for SubDevice %s.%s: assignActivate=x%x sync0Cycle=%d sync0Shift=%d sync1Cycle=%d sync1Shift=%d\n"),
        master->name, slave->name, slave->dc_conf->assignActivate, slave->dc_conf->sync0Cycle, slave->dc_conf->sync0Shift,
        slave->dc_conf->sync1Cycle, slave->dc_conf->sync1Shift);
    // SYNC0 can only keep a fixed phase to the servo thread if one period is a multiple of the other
    if (slave->dc_conf->sync0Cycle > 0 && master->app_time_period > 0 &&
        (slave->dc_conf->sync0Cycle % master->app_time_period) != 0 &&
        (master->app_time_period % slave->dc_conf->sync0Cycle) != 0) {
      rtapi_print_msg(RTAPI_MSG_WARN,
          ECAT_T(LCEC_MSG_PFX "slave %s.%s: sync0Cycle=%u is not a multiple or divisor of appTimePeriod=%u, SYNC0 phase to the servo thread will drift\n", LCEC_MSG_PFX "SubDevice %s.%s: sync0Cycle=%u is not a multiple or divisor of appTimePeriod=%u, SYNC0 phase to the servo thread will drift\n"),
          master->name, slave->name, slave->dc_conf->sync0Cycle, master->app_time_period);
    }
    // Where SYNC0 fires in the servo thread period (only if SYNC0 is activated, 0x0981 bit 1).
    // The master's globalShiftTime is in app_start_time, and the EtherCAT master adds this
    // slave's sync0Shift to the start time in 0x0990 (see documentation/distributed-clocks.md).
    if ((slave->dc_conf->assignActivate & 0x0200) != 0) {
      long long sync0_pos = (long long)master->global_shift_time + slave->dc_conf->sync0Shift;
      rtapi_print_msg(RTAPI_MSG_INFO,
          ECAT_T(LCEC_MSG_PFX "slave %s.%s: SYNC0 at globalShiftTime + sync0Shift = %u + %d = %lld ns after the servo period start\n", LCEC_MSG_PFX "SubDevice %s.%s: SYNC0 at globalShiftTime + sync0Shift = %u + %d = %lld ns after the servo period start\n"),
          master->name, slave->name, master->global_shift_time, slave->dc_conf->sync0Shift, sync0_pos);
      if (slave->dc_conf->sync0Cycle > 0 && (sync0_pos < 0 || sync0_pos >= (long long)slave->dc_conf->sync0Cycle)) {
        rtapi_print_msg(RTAPI_MSG_WARN,
            ECAT_T(LCEC_MSG_PFX "slave %s.%s: globalShiftTime + sync0Shift = %lld ns is outside 0..sync0Cycle (%u ns), SYNC0 falls in another "
                         "cycle. Is the same shift given in both globalShiftTime and sync0Shift?\n", LCEC_MSG_PFX "SubDevice %s.%s: globalShiftTime + sync0Shift = %lld ns is outside 0..sync0Cycle (%u ns), SYNC0 falls in another "
                         "cycle. Is the same shift given in both globalShiftTime and sync0Shift?\n"),
            master->name, slave->name, sync0_pos, slave->dc_conf->sync0Cycle);
      }
    }
  }

#ifdef RTAPI_TASK_PLL_SUPPORT
  // set default PLL_STEP: use +/-0.1% of period
  hal_set_uint(master->hal_data->pll_step, master->app_time_period / 1000);
  // set default PLL_MAX_ERR: one period
  hal_set_uint(master->hal_data->pll_max_err, master->app_time_period);
  // set default DC_PHASE_MAX_ERR: 10% of period
  hal_set_uint(master->hal_data->dc_phase_max_err, master->app_time_period / 10);
  hal_set_uint(master->hal_data->auto_shift_margin, lcec_autoshift_default_margin(master->app_time_period));
  hal_set_uint(master->hal_data->auto_shift_input_margin, lcec_autoshift_default_margin(master->app_time_period));
  master->margins_set[0] = master->margins_set[1] = lcec_autoshift_default_margin(master->app_time_period);
  // two frames a cycle: measured 2026-12-19, 37 us there and back, 0.2 % over 62 us
  hal_set_uint(master->hal_data->input_frame_wait, master->app_time_period / 4);
  hal_set_uint(master->hal_data->shift_time, master->global_shift_time);
  if (master->auto_shift) {
    lcec_autoshift_init(&master->autoshift, master->app_time_period, master->global_shift_time);
    master->autoshift.one = master->turnaround == 1;
  }
#endif
}

/// @brief Main entrypoint from LinuxCNC
int rtapi_app_main(void) {
  int slave_count;
  lcec_master_t *master;
  lcec_slave_t *slave;
  char name[HAL_NAME_LEN + 1];
  lcec_slave_idnconf_t *idn_config;
  int pdo_entry_count = 0;

#ifndef __KERNEL
  struct sigaction handler;
  sigemptyset(&handler.sa_mask);
  handler.sa_flags = SA_NODEFER | SA_RESETHAND;
  handler.sa_handler = sigsegv_handler;

  sigaction(SIGSEGV, &handler, NULL);
  sigaction(SIGBUS, &handler, NULL);
  sigaction(SIGFPE, &handler, NULL);
  sigaction(SIGKILL, &handler, NULL);
#endif

#ifndef EC_USPACE_MASTER
  // IgH's kernel master: 1.6 or newer (the EoE functions, the sync monitor)
  if (ecrt_version_magic() < ECRT_VERSION(1, 6)) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "IgH's kernel master is %u.%u: ecat needs 1.6 or newer\n",
        ecrt_version_magic() >> 8, ecrt_version_magic() & 0xff);
    return -EINVAL;
  }
#endif

  // connect to the HAL
  if ((lcec_comp_id = hal_init(LCEC_COMP_NAME)) < 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "hal_init() failed\n");
    goto fail0;
  }

  // parse configuration
  if ((slave_count = lcec_parse_config()) < 0) {
    goto fail1;
  }

  // init global hal data
  if ((global_hal_data = lcec_init_master_hal(LCEC_MODULE_NAME, 1)) == NULL) {
    goto fail2;
  }

  // initialize masters
  for (master = first_master; master != NULL; master = master->next) {
    // the flight recorder (one master: one file)
    if (master == first_master) {
      if ((master->events = ecat_events_open(ECAT_EVENTS_PATH, config)) == NULL) {
        rtapi_print_msg(RTAPI_MSG_WARN, LCEC_MSG_PFX "no event recorder in %s: %s\n", ECAT_EVENTS_PATH, strerror(errno));
      } else {
        int n = 0;
        for (slave = master->first_slave; slave != NULL; slave = slave->next) n++;
        ecat_events_add(master->events, ECAT_EV_START, -1, n, 0);
#ifdef EC_USPACE_MASTER
        lcec_log_to(master->events);
#endif
      }
    }
    // request ethercat master
    if (!(master->master = lcec_request_master(master))) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "requesting master %s (index %d) failed\n", LCEC_MSG_PFX "requesting MainDevice %s (index %d) failed\n"), master->name, master->index);
      goto fail2;
    }
#ifdef EC_USPACE_MASTER
    if (lcec_start_check(master) != 0) {
      goto fail2;
    }
#endif
    if (lcec_start_activator(master) != 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s: cannot start the activation thread\n", LCEC_MSG_PFX "MainDevice %s: cannot start the activation thread\n"), master->name);
      goto fail2;
    }
#ifdef LCEC_HAVE_GUARD
    lcec_create_guard(master);
#endif

#ifdef __KERNEL__
    // register callbacks
    ecrt_master_callbacks(master->master, lcec_request_lock, lcec_release_lock, master);
#endif

    // create domain
    if (!(master->domain = ecrt_master_create_domain(master->master))) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s domain creation failed\n", LCEC_MSG_PFX "MainDevice %s domain creation failed\n"), master->name);
      goto fail2;
    }

    // initialize slaves
    for (slave = master->first_slave; slave != NULL; slave = slave->next) {
      // read slave config

      rtapi_print_msg(RTAPI_MSG_DBG, ECAT_T(LCEC_MSG_PFX "calling ecrt_master_slave_config for slave %s.%s\n", LCEC_MSG_PFX "calling ecrt_master_slave_config for SubDevice %s.%s\n"), master->name, slave->name);
      if (!(slave->config = ecrt_master_slave_config(master->master, 0, slave->index, slave->vid, slave->pid))) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "fail to read slave %s.%s configuration\n", LCEC_MSG_PFX "fail to read SubDevice %s.%s configuration\n"), master->name, slave->name);
        goto fail2;
      }

      if (slave->state_timeouts != NULL && ecat_state_timeouts(slave->config, slave->state_timeouts) != 0) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: the master did not take the state timeouts\n", LCEC_MSG_PFX "SubDevice %s.%s: the MainDevice did not take the state timeouts\n"),
            master->name, slave->name);
        goto fail2;
      }

      // initialize sdos: now, or with settings from HAL parameters at the first cycle, when the
      // HAL files have set them (all of the slave's, so that they keep their order)
      if (slave->n_sdo_params == 0) {
        ecat_queue_sdos(master, slave);
      }

      // initialize idns
      if (slave->idn_config != NULL) {
        for (idn_config = slave->idn_config; idn_config->state != 0;
             idn_config = (lcec_slave_idnconf_t *)&idn_config->data[idn_config->length]) {
          if (ecrt_slave_config_idn(
                  slave->config, idn_config->drive, idn_config->idn, idn_config->state, &idn_config->data[0], idn_config->length) != 0) {
            rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "fail to configure slave %s.%s drive %d idn %c-%d-%d (state %d, length %u)\n", LCEC_MSG_PFX "fail to configure SubDevice %s.%s drive %d idn %c-%d-%d (state %d, length %u)\n"),
                master->name, slave->name, idn_config->drive, (idn_config->idn & 0x8000) ? 'P' : 'S', (idn_config->idn >> 12) & 0x0007,
                idn_config->idn & 0x0fff, idn_config->state, (unsigned int)idn_config->length);
          }
        }
      }

      slave->regs = lcec_allocate_pdo_entry_reg(LCEC_MAX_PDO_REG_COUNT);
      if (slave->regs == NULL) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure allocating PDO entries for slave %s.%s\n", LCEC_MSG_PFX "failure allocating PDO entries for SubDevice %s.%s\n"), master->name, slave->name);
        goto fail2;
      }

      // setup pdos
      if (slave->proc_init != NULL) {
        rtapi_print_msg(RTAPI_MSG_DBG, ECAT_T(LCEC_MSG_PFX "proc_init for slave %s.%s\n", LCEC_MSG_PFX "proc_init for SubDevice %s.%s\n"), master->name, slave->name);
        if ((slave->proc_init(lcec_comp_id, slave)) != 0) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure in proc_init for slave %s.%s\n", LCEC_MSG_PFX "failure in proc_init for SubDevice %s.%s\n"), master->name, slave->name);
          goto fail2;
        }
      }
      if (ecat_make_sdoparams(master, slave) != 0) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure making the setting parameters of slave %s.%s\n", LCEC_MSG_PFX "failure making the setting parameters of SubDevice %s.%s\n"), master->name, slave->name);
        goto fail2;
      }
      if (ecat_encoder_init(lcec_comp_id, slave) != 0) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure setting up the encoders of slave %s.%s\n", LCEC_MSG_PFX "failure setting up the encoders of SubDevice %s.%s\n"), master->name, slave->name);
        goto fail2;
      }
      if (ecat_serial_init(lcec_comp_id, slave) != 0) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure setting up the serial channels of slave %s.%s\n", LCEC_MSG_PFX "failure setting up the serial channels of SubDevice %s.%s\n"), master->name, slave->name);
        goto fail2;
      }

      // DC is configured at the first call of the read function, when the
      // servo thread's period is known (ecat_config_dc).

      // Configure the slave's watchdog times.
      if (slave->wd_conf != NULL) {
        ecrt_slave_config_watchdog(slave->config, slave->wd_conf->divider, slave->wd_conf->intervals);
      }

      // configure slave
      if (slave->sync_info != NULL) {
        rtapi_print_msg(RTAPI_MSG_DBG, ECAT_T(LCEC_MSG_PFX "sync_info setup for slave %s.%s\n", LCEC_MSG_PFX "sync_info setup for SubDevice %s.%s\n"), master->name, slave->name);
        if (ecrt_slave_config_pdos(slave->config, EC_END, slave->sync_info)) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "fail to configure slave %s.%s\n", LCEC_MSG_PFX "fail to configure SubDevice %s.%s\n"), master->name, slave->name);
          goto fail2;
        }
        // PDOs the SII puts on a mailbox sync manager (not standard) are taken
        // out, and the event log says so (ecat_syncs.h); needs the master's
        // ecrt_master_get_sync_manager (1.6)
        if (ecrt_master_get_sync_manager != NULL) {
          uint8_t configured[EC_MAX_SYNC_MANAGERS], clear[2];
          unsigned default_pdos[2] = {0, 0};
          int n_configured = 0, i;
          for (const ec_sync_info_t *sm = slave->sync_info;
               sm->index != (uint8_t)EC_END && n_configured < EC_MAX_SYNC_MANAGERS; sm++) {
            configured[n_configured++] = sm->index;
          }
          for (i = 0; i < 2; i++) {
            ec_sync_info_t sync;
            if (ecrt_master_get_sync_manager(master->master, slave->index, i, &sync) == 0) default_pdos[i] = sync.n_pdos;
          }
          int n_clear = ecat_syncs_to_clear(configured, n_configured, default_pdos, clear);
          for (i = 0; i < n_clear; i++) {
            char text[ECAT_TEXT_LEN];
            if (ecrt_slave_config_pdo_assign_clear(slave->config, clear[i])) {
              rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "fail to clear SM%d of slave %s.%s\n", LCEC_MSG_PFX "fail to clear SM%d of SubDevice %s.%s\n"), clear[i], master->name, slave->name);
              goto fail2;
            }
            snprintf(text, sizeof(text), ECAT_T("slave %d (%s): its SII assigns %u PDO%s to SM%d, the mailbox "
                     "(not standard: 0xFF means not assigned); they are not used", "SubDevice %d (%s): its SII assigns %u PDO%s to SM%d, the mailbox "
                     "(not standard: 0xFF means not assigned); they are not used"),
                     slave->index, slave->name, default_pdos[clear[i]], default_pdos[clear[i]] == 1 ? "" : "s", clear[i]);
            if (master->events != NULL) ecat_events_text(master->events, 6, text);
            rtapi_print("[INFO] " LCEC_MSG_PFX "%s\n", text);
          }
        }
      }

      // export state pins
      rtapi_print_msg(RTAPI_MSG_DBG, ECAT_T(LCEC_MSG_PFX "init slave state hal for slave %s.%s\n", LCEC_MSG_PFX "init SubDevice state hal for SubDevice %s.%s\n"), master->name, slave->name);
      if ((slave->hal_state_data = lcec_init_slave_state_hal(master->name, slave->name)) == NULL) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure to export slave pins for slave %s.%s\n", LCEC_MSG_PFX "failure to export SubDevice pins for SubDevice %s.%s\n"), master->name, slave->name);
        goto fail2;
      }

      pdo_entry_count += lcec_pdo_entry_reg_len(slave->regs);
    }

    lcec_pdo_entry_reg_t *master_regs = lcec_allocate_pdo_entry_reg(pdo_entry_count + 1);
    for (slave = master->first_slave; slave != NULL; slave = slave->next) {
      if (lcec_append_pdo_entry_reg(master_regs, slave->regs) < 0) {
        rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure to append PDO entries for slave %s.%s\n", LCEC_MSG_PFX "failure to append PDO entries for SubDevice %s.%s\n"), master->name, slave->name);
        goto fail2;
      }
    }

    // register PDO entries
    rtapi_print_msg(RTAPI_MSG_DBG, LCEC_MSG_PFX "register PDO entries\n");
    if (ecrt_domain_reg_pdo_entry_list(master->domain, master_regs->pdo_entry_regs)) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s PDO entry registration failed\n", LCEC_MSG_PFX "MainDevice %s PDO entry registration failed\n"), master->name);
      goto fail2;
    }
    fprobe_setup(master);
    inframe_setup(master);
    // repeated entries (oversampling) were registered at their first occurrence
    for (slave = master->first_slave; slave != NULL; slave = slave->next) {
      if (slave->generic_pdo_entries != NULL) lcec_generic_shift(slave);
    }

    // Mark master as not yet activated (will be activated on first read/write call)
    master->activated = 0;
    master->process_data = NULL;
    master->process_data_len = 0;

    // init hal data
    rtapi_snprintf(name, HAL_NAME_LEN, "%s.%s", LCEC_MODULE_NAME, master->name);
    if ((master->hal_data = lcec_init_master_hal(name, 0)) == NULL) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "failure to init hal pins for slave %s.%s\n", LCEC_MSG_PFX "failure to init hal pins for SubDevice %s.%s\n"), master->name, slave->name);
      goto fail2;
    }

#ifndef RTAPI_TASK_PLL_SUPPORT
    if (master->auto_shift) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s: sync0-shift-ns: auto needs RTAPI_TASK_PLL_SUPPORT\n", LCEC_MSG_PFX "MainDevice %s: sync0-shift-ns: auto needs RTAPI_TASK_PLL_SUPPORT\n"), master->name);
      goto fail2;
    }
#endif

    // export read function
    rtapi_snprintf(name, HAL_NAME_LEN, "%s.%s.read", LCEC_MODULE_NAME, master->name);
    if (hal_export_funct(name, lcec_read_master, master, 0, lcec_comp_id) != 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s read funct export failed\n", LCEC_MSG_PFX "MainDevice %s read funct export failed\n"), master->name);
      goto fail2;
    }
    // export write function
    rtapi_snprintf(name, HAL_NAME_LEN, "%s.%s.write", LCEC_MODULE_NAME, master->name);
    if (hal_export_funct(name, lcec_write_master, master, 0, lcec_comp_id) != 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s write funct export failed\n", LCEC_MSG_PFX "MainDevice %s write funct export failed\n"), master->name);
      goto fail2;
    }
  }

  // export read-all function
  rtapi_snprintf(name, HAL_NAME_LEN, "%s.read-all", LCEC_MODULE_NAME);
  if (hal_export_funct(name, lcec_read_all, NULL, 0, lcec_comp_id) != 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "read-all funct export failed\n");
    goto fail2;
  }
  // export write-all function
  rtapi_snprintf(name, HAL_NAME_LEN, "%s.write-all", LCEC_MODULE_NAME);
  if (hal_export_funct(name, lcec_write_all, NULL, 0, lcec_comp_id) != 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "write-all funct export failed\n");
    goto fail2;
  }

  // the serial channels' ports on the computer
  if (ecat_serial_bridge_start(ecat_serial_channels) != 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "the serial channels' ports could not be made\n");
    goto fail2;
  }

  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "installed driver for %d slaves\n", LCEC_MSG_PFX "installed driver for %d SubDevices\n"), slave_count);
  hal_ready(lcec_comp_id);
  return 0;

fail2:
  rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "failure, clearing config\n");
  lcec_clear_config();
  ecat_serial_free();
#ifdef EC_USPACE_MASTER
  lcec_log_to(NULL);  // the recorder stays mapped (and in the file) for reading
#endif
fail1:
  rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "exiting\n");
  hal_exit(lcec_comp_id);
fail0:
  rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "returning -EINVAL\n");
  return -EINVAL;
}

/// @brief Shut down LinuxCNC-Ethercat
void lcec_event(lcec_slave_t *slave, int type, uint32_t a, uint32_t b) {
  ecat_events_add(slave->master->events, type, slave->index, a, b);
}

/// Record a change of the stop guard's state (from the guard or the servo thread).
static void lcec_guard_event(lcec_master_t *master, int state, unsigned al_states) {
  if (state != master->ev_guard_last) {
    ecat_events_add(master->events, ECAT_EV_GUARD, -1, state, al_states);
    master->ev_guard_last = state;
  }
}

void rtapi_app_exit(void) {
  lcec_master_t *master;

  // no program can use the serial ports from here on
  ecat_serial_bridge_stop();

  for (master = first_master; master != NULL; master = master->next) {
    // the long-term monitoring's period begun: its summaries now (the servo thread has stopped)
    if (master->mon_started) {
      lcec_slave_t *slave;
      uint64_t now = ecat_events_now();
      ecat_mon_master_flush(master->events, &master->mon, now);
      for (slave = master->first_slave; slave != NULL; slave = slave->next) {
        ecat_mon_slave_flush(master->events, &slave->mon, now);
      }
    }
    ecat_events_add(master->events, ECAT_EV_STOP, -1, 0, 0);
    if (master->hold.held_all) {
      rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "%s: %u servo cycles without valid process data were held during "
          "the run; the servo thread is at times too slow for its period.\n", master->name,
          (unsigned)master->hold.held_all);
    }
  }

  // deactivate all masters
  for (master = first_master; master != NULL; master = master->next) {
    lcec_stop_activator(master);  // lets an activation in progress finish first
#ifdef LCEC_HAVE_GUARD
    lcec_delete_guard(master);
#endif
#ifdef EC_USPACE_MASTER
    lcec_uspace_deactivate(master);
#else
    ecrt_master_deactivate(master->master);
#endif
  }

  // the recorder stays mapped until the master is released: its messages
  // while it shuts down are kept too (only the first master has one)
  ecat_events_t *events = first_master != NULL ? first_master->events : NULL;
  for (master = first_master; master != NULL; master = master->next) {
    master->events = NULL;
  }
  lcec_clear_config();
  ecat_serial_free();
#ifdef EC_USPACE_MASTER
  lcec_log_to(NULL);  // after ecrt_lib_cleanup(): no callback comes any more
#endif
  ecat_events_close(events);  // the file stays, for reading afterwards
#ifdef LCEC_HAVE_GUARD
  if (lcec_guard_module >= 0) {
    rtapi_exit(lcec_guard_module);
  }
#endif
  hal_exit(lcec_comp_id);
}

/// @brief Parse the configuration file (see ecat_config.h).
int lcec_parse_config(void) {
  size_t length;
  char *conf_buf, *conf;
  int slave_count;
  const lcec_typelist_t *type;
  lcec_master_t *master;
  lcec_slave_t *slave;
  lcec_slave_dc_t *dc;
  lcec_slave_watchdog_t *wd;
  LCEC_CONF_TYPE_T conf_type;
  LCEC_CONF_MASTER_T *master_conf;
  LCEC_CONF_SLAVE_T *slave_conf;
  LCEC_CONF_DC_T *dc_conf;
  LCEC_CONF_WATCHDOG_T *wd_conf;
  LCEC_CONF_SYNCMANAGER_T *sm_conf;
  LCEC_CONF_PDO_T *pdo_conf;
  LCEC_CONF_PDOENTRY_T *pe_conf;
  LCEC_CONF_COMPLEXENTRY_T *ce_conf;
  LCEC_CONF_SDOCONF_T *sdo_conf;
  LCEC_CONF_IDNCONF_T *idn_conf;
  LCEC_CONF_MODPARAM_T *modparam_conf;
  ec_pdo_entry_info_t *generic_pdo_entries;
  ec_pdo_entry_info_t *generic_slave_entries;  // the slave's first entry
  ec_pdo_entry_info_t *generic_sm_entries;     // the first entry of the current sync manager
  unsigned int generic_sm_bits = 0;            // the bits of its entries so far
  unsigned int pe_delta = 0;                   // a repeated entry: bits after its first occurrence
  ec_pdo_info_t *generic_pdos;
  ec_sync_info_t *generic_sync_managers;
  lcec_generic_pin_t *generic_hal_data;
  hal_pdir_t generic_hal_dir;
  lcec_slave_sdoconf_t *sdo_config;
  lcec_slave_idnconf_t *idn_config;
  lcec_slave_modparam_t *modparams;

  // initialize list
  first_master = NULL;
  last_master = NULL;

  // read the configuration file into lcec's configuration records
  if ((conf_buf = ecat_config_load(config, &length)) == NULL) {
    goto fail0;
  }
  conf = conf_buf;

  // process config items
  slave_count = 0;
  master = NULL;
  slave = NULL;
  generic_pdo_entries = NULL;
  generic_slave_entries = generic_sm_entries = NULL;
  generic_pdos = NULL;
  generic_sync_managers = NULL;
  generic_hal_data = NULL;
  generic_hal_dir = HAL_DIR_UNSPECIFIED;
  sdo_config = NULL;
  idn_config = NULL;
  pe_conf = NULL;
  modparams = NULL;
  while ((conf_type = ((LCEC_CONF_NULL_T *)conf)->confType) != lcecConfTypeNone) {
    // get type
    switch (conf_type) {
      case lcecConfTypeMaster:
        // get config token
        master_conf = (LCEC_CONF_MASTER_T *)conf;
        conf += sizeof(LCEC_CONF_MASTER_T);

        // alloc master memory
        master = LCEC_ALLOCATE(lcec_master_t);

        // initialize master
        master->index = master_conf->index;
        strncpy(master->name, master_conf->name, LCEC_CONF_STR_MAXLEN);
        master->name[LCEC_CONF_STR_MAXLEN - 1] = 0;
        strncpy(master->interface, master_conf->interface, LCEC_CONF_STR_MAXLEN);
        master->interface[LCEC_CONF_STR_MAXLEN - 1] = 0;
        strncpy(master->transport, master_conf->transport, LCEC_CONF_STR_MAXLEN);
        master->transport[LCEC_CONF_STR_MAXLEN - 1] = 0;
        master->app_time_period = master_conf->appTimePeriod;
        master->sync_ref_cycles = master_conf->refClockSyncCycles;
        // sync_to_ref_clock controls clock sync direction:
        //   false: master is clock source, DC syncs to master (default)
        //   true: DC is clock source, servo thread syncs to DC via PLL
        // Note: legacy mode - negative refClockSyncCycles enables sync_to_ref_clock
        master->sync_to_ref_clock = master_conf->syncToRefClock;
        master->global_shift_time = master_conf->globalShiftTime;
        // sync0-shift-ns: auto, see ecat_config_dc
        master->auto_shift = master_conf->autoShift;
        master->turnaround = master_conf->turnaround;
        master->input_age = 2;
        master->read_offset = LCEC_AUTOSHIFT_NO_READ;
        master->began_offset = LCEC_AUTOSHIFT_NO_READ;
        master->start_check = master_conf->startCheck;
        master->irq_cpu = master_conf->irqCpu;
        master->cpu = master_conf->cpu;

        // add master to list
        LCEC_LIST_APPEND(first_master, last_master, master);
        break;

      case lcecConfTypeSlave:
        // get config token
        slave_conf = (LCEC_CONF_SLAVE_T *)conf;
        conf += sizeof(LCEC_CONF_SLAVE_T);

        // check for master
        if (master == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Master node for slave missing\n", LCEC_MSG_PFX "MainDevice node for SubDevice missing\n"));
          goto fail2;
        }

        // a slave that is only on the bus: kept for the start check, never configured
        if (slave_conf->unused) {
          if (master->n_unused >= LCEC_UNUSED_MAX) {
            rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "more than %d unused slaves\n", LCEC_MSG_PFX "more than %d unused SubDevices\n"), LCEC_UNUSED_MAX);
            goto fail2;
          }
          master->unused[master->n_unused].position = slave_conf->index;
          master->unused[master->n_unused].vid = slave_conf->vid;
          master->unused[master->n_unused].pid = slave_conf->pid;
          master->unused[master->n_unused].revision = slave_conf->revision;
          snprintf(master->unused[master->n_unused].device, LCEC_CONF_STR_MAXLEN, "%s", slave_conf->device);
          snprintf(master->unused[master->n_unused].name, LCEC_CONF_STR_MAXLEN, "%s", slave_conf->name);
          master->n_unused++;
          break;
        }

        // ecat configures every slave from its process data (generic)
        type = NULL;

        // create new slave
        slave = LCEC_ALLOCATE(lcec_slave_t);

        // initialize slave
        generic_pdo_entries = NULL;
        generic_pdos = NULL;
        generic_sync_managers = NULL;
        generic_hal_data = NULL;
        generic_hal_dir = HAL_DIR_UNSPECIFIED;
        sdo_config = NULL;
        idn_config = NULL;
        modparams = NULL;

        slave->index = slave_conf->index;
        strncpy(slave->name, slave_conf->name, LCEC_CONF_STR_MAXLEN);
        slave->name[LCEC_CONF_STR_MAXLEN - 1] = 0;
        slave->revision = slave_conf->revision;
        strncpy(slave->device, slave_conf->device, LCEC_CONF_STR_MAXLEN);
        slave->device[LCEC_CONF_STR_MAXLEN - 1] = 0;
        slave->master = master;

        // add slave to list
        LCEC_LIST_APPEND(master->first_slave, master->last_slave, slave);

        if (type != NULL) {
          // normal slave
          if (slave_conf->vid)
            slave->vid = slave_conf->vid;
          else
            slave->vid = type->vid;

          if (slave_conf->pid)
            slave->pid = slave_conf->pid;
          else
            slave->pid = type->pid;

          slave->is_fsoe_logic = type->is_fsoe_logic;
          slave->proc_preinit = type->proc_preinit;
          slave->proc_init = type->proc_init;
          slave->flags = type->flags;
        } else {
          // generic slave
          slave->vid = slave_conf->vid;
          slave->pid = slave_conf->pid;
          slave->generic_pdo_entry_count = slave_conf->pdoMappingCount;
          // a profile sets up the generic pins and then its own
          slave->proc_init = strcmp(slave_conf->type_name, "cia402") ? lcec_generic_init : ecat_cia402_init;

          // alloc hal memory (one more: a cia402 slave may have no generic pins)
          if ((generic_hal_data = LCEC_HAL_ALLOCATE_ARRAY(lcec_generic_pin_t, (slave_conf->pdoMappingCount + 1))) == NULL) {
            rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "hal_malloc() for slave %s.%s failed\n", LCEC_MSG_PFX "hal_malloc() for SubDevice %s.%s failed\n"), master->name, slave_conf->name);
            goto fail2;
          }
          memset(generic_hal_data, 0, sizeof(lcec_generic_pin_t) * slave_conf->pdoMappingCount);

          // alloc pdo entry memory
          generic_pdo_entries = LCEC_ALLOCATE_ARRAY(ec_pdo_entry_info_t, slave_conf->pdoEntryCount);
          generic_slave_entries = generic_sm_entries = generic_pdo_entries;
          generic_sm_bits = 0;

          // alloc pdo memory
          generic_pdos = LCEC_ALLOCATE_ARRAY(ec_pdo_info_t, slave_conf->pdoCount);

          // alloc sync manager memory
          generic_sync_managers = LCEC_ALLOCATE_ARRAY(ec_sync_info_t, (slave_conf->syncManagerCount + 1));

          generic_sync_managers->index = 0xff;
        }

        // alloc sdo config memory
        if (slave_conf->sdoConfigLength > 0) {
          sdo_config = (lcec_slave_sdoconf_t *)lcec_zalloc(slave_conf->sdoConfigLength + sizeof(lcec_slave_sdoconf_t));
          if (sdo_config == NULL) {
            rtapi_print_msg(
                RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Unable to allocate slave %s.%s sdo entry memory\n", LCEC_MSG_PFX "Unable to allocate SubDevice %s.%s sdo entry memory\n"), master->name, slave_conf->name);
            goto fail2;
          }
        }

        // alloc idn config memory
        if (slave_conf->idnConfigLength > 0) {
          idn_config = (lcec_slave_idnconf_t *)lcec_zalloc(slave_conf->idnConfigLength + sizeof(lcec_slave_idnconf_t));
          if (idn_config == NULL) {
            rtapi_print_msg(
                RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Unable to allocate slave %s.%s idn entry memory\n", LCEC_MSG_PFX "Unable to allocate SubDevice %s.%s idn entry memory\n"), master->name, slave_conf->name);
            goto fail2;
          }
        }

        // alloc modparam memory
        if (slave_conf->modParamCount > 0) {
          modparams = LCEC_ALLOCATE_ARRAY(lcec_slave_modparam_t, (slave_conf->modParamCount + 1));
          modparams[slave_conf->modParamCount].id = -1;
        }

        slave->hal_data = generic_hal_data;
        slave->generic_pdo_entries = generic_pdo_entries;
        slave->generic_pdos = generic_pdos;
        slave->generic_sync_managers = generic_sync_managers;
        if (slave_conf->configPdos) {
          slave->sync_info = generic_sync_managers;
        }
        slave->sdo_config = sdo_config;
        slave->idn_config = idn_config;
        slave->modparams = modparams;
        slave->dc_conf = NULL;
        slave->eoe_conf = NULL;
        slave->wd_conf = NULL;

        // update slave count
        slave_count++;
        break;

      case lcecConfTypeDcConf:
        // get config token
        dc_conf = (LCEC_CONF_DC_T *)conf;
        conf += sizeof(LCEC_CONF_DC_T);

        // check for slave
        if (slave == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Slave node for dc config missing\n", LCEC_MSG_PFX "SubDevice node for dc config missing\n"));
          goto fail2;
        }

        // check for double dc config
        if (slave->dc_conf != NULL) {
          rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "Double dc config for slave %s.%s\n", LCEC_MSG_PFX "Double dc config for SubDevice %s.%s\n"), master->name, slave->name);
          continue;
        }

        // create new dc config
        dc = LCEC_ALLOCATE(lcec_slave_dc_t);

        // initialize dc conf
        dc->assignActivate = dc_conf->assignActivate;
        dc->sync0Cycle = dc_conf->sync0Cycle;
        dc->sync0Shift = dc_conf->sync0Shift;
        dc->sync1Cycle = dc_conf->sync1Cycle;
        dc->sync1Shift = dc_conf->sync1Shift;

        // add to slave
        slave->dc_conf = dc;
        break;

      case lcecConfTypeSdoCycleTime:
        if (slave == NULL || slave->n_cycle_sdos == 4) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "init-cmds from: cycle-time: no slave, or more than 4\n", LCEC_MSG_PFX "init-cmds from: cycle-time: no SubDevice, or more than 4\n"));
          goto fail2;
        }
        // copied: conf_buf is freed at the end of parsing, these are used later
        slave->cycle_sdos[slave->n_cycle_sdos] = LCEC_ALLOCATE(LCEC_CONF_SDO_CYCLE_T);
        memcpy(slave->cycle_sdos[slave->n_cycle_sdos++], conf, sizeof(LCEC_CONF_SDO_CYCLE_T));
        conf += sizeof(LCEC_CONF_SDO_CYCLE_T);
        break;

      case lcecConfTypeStateTimeouts:
        if (slave == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Slave node for state timeouts missing\n", LCEC_MSG_PFX "SubDevice node for state timeouts missing\n"));
          goto fail2;
        }
        slave->state_timeouts = LCEC_ALLOCATE(LCEC_CONF_STATE_TIMEOUTS_T);  // copied, as above
        memcpy(slave->state_timeouts, conf, sizeof(LCEC_CONF_STATE_TIMEOUTS_T));
        conf += sizeof(LCEC_CONF_STATE_TIMEOUTS_T);
        break;

      case lcecConfTypeEoe:
        if (slave == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Slave node for eoe config missing\n", LCEC_MSG_PFX "SubDevice node for eoe config missing\n"));
          goto fail2;
        }
        slave->eoe_conf = LCEC_ALLOCATE(LCEC_CONF_EOE_T);  // copied, as above
        memcpy(slave->eoe_conf, conf, sizeof(LCEC_CONF_EOE_T));
        conf += sizeof(LCEC_CONF_EOE_T);
        break;

      case lcecConfTypeWatchdog:
        // get config token
        wd_conf = (LCEC_CONF_WATCHDOG_T *)conf;
        conf += sizeof(LCEC_CONF_WATCHDOG_T);

        // check for slave
        if (slave == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Slave node for watchdog config missing\n", LCEC_MSG_PFX "SubDevice node for watchdog config missing\n"));
          goto fail2;
        }

        // check for double wd config
        if (slave->wd_conf != NULL) {
          rtapi_print_msg(RTAPI_MSG_WARN, ECAT_T(LCEC_MSG_PFX "Double watchdog config for slave %s.%s\n", LCEC_MSG_PFX "Double watchdog config for SubDevice %s.%s\n"), master->name, slave->name);
          continue;
        }

        // create new wd config
        wd = LCEC_ALLOCATE(lcec_slave_watchdog_t);

        // initialize wd conf
        wd->divider = wd_conf->divider;
        wd->intervals = wd_conf->intervals;

        // add to slave
        slave->wd_conf = wd;
        break;

      case lcecConfTypeSyncManager:
        // get config token
        sm_conf = (LCEC_CONF_SYNCMANAGER_T *)conf;
        conf += sizeof(LCEC_CONF_SYNCMANAGER_T);

        // check for syncmanager
        if (generic_sync_managers == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "Sync manager for generic device missing\n");
          goto fail2;
        }

        // check for pdos
        if (generic_pdos == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "PDOs for generic device missing\n");
          goto fail2;
        }

        // initialize sync manager
        generic_sync_managers->index = sm_conf->index;
        generic_sync_managers->dir = sm_conf->dir;
        generic_sync_managers->n_pdos = sm_conf->pdoCount;
        generic_sync_managers->pdos = sm_conf->pdoCount == 0 ? NULL : generic_pdos;
        generic_sm_entries = generic_pdo_entries;
        generic_sm_bits = 0;

        // get hal direction
        switch (sm_conf->dir) {
          case EC_DIR_INPUT:
            generic_hal_dir = HAL_OUT;
            break;
          case EC_DIR_OUTPUT:
            generic_hal_dir = HAL_IN;
            break;
          default:
            generic_hal_dir = HAL_DIR_UNSPECIFIED;
        }

        // next syncmanager
        generic_sync_managers++;
        generic_sync_managers->index = 0xff;
        break;

      case lcecConfTypePdo:
        // get config token
        pdo_conf = (LCEC_CONF_PDO_T *)conf;
        conf += sizeof(LCEC_CONF_PDO_T);

        // check for pdos
        if (generic_pdos == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "PDOs for generic device missing\n");
          goto fail2;
        }

        // check for pdos entries
        if (generic_pdo_entries == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "PDO entries for generic device missing\n");
          goto fail2;
        }

        // initialize pdo
        generic_pdos->index = pdo_conf->index;
        generic_pdos->n_entries = pdo_conf->pdoEntryCount;
        generic_pdos->entries = pdo_conf->pdoEntryCount == 0 ? NULL : generic_pdo_entries;

        // next pdo
        generic_pdos++;
        break;

      case lcecConfTypePdoEntry:
        // get config token
        pe_conf = (LCEC_CONF_PDOENTRY_T *)conf;
        conf += sizeof(LCEC_CONF_PDOENTRY_T);

        // check for pdos entries
        if (generic_pdo_entries == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "PDO entries for generic device missing\n");
          goto fail2;
        }

        // check for hal data
        if (generic_hal_data == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "HAL data for generic device missing\n");
          goto fail2;
        }

        // check for hal dir
        if (generic_hal_dir == HAL_DIR_UNSPECIFIED) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "HAL direction for generic device missing\n");
          goto fail2;
        }

        // initialize pdo entry
        generic_pdo_entries->index = pe_conf->index;
        generic_pdo_entries->subindex = pe_conf->subindex;
        generic_pdo_entries->bit_length = pe_conf->bitLength;
        if (lcec_generic_repeat(generic_slave_entries, generic_sm_entries, generic_pdo_entries, generic_sm_bits, &pe_delta)) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: 0x%04X:%02X is mapped in two sync managers\n", LCEC_MSG_PFX "SubDevice %s.%s: 0x%04X:%02X is mapped in two sync managers\n"), master->name,
              slave->name, pe_conf->index, pe_conf->subindex);
          goto fail2;
        }
        generic_sm_bits += pe_conf->bitLength;

        // initialize hal data
        if (pe_conf->halPin[0] != 0) {
          strncpy(generic_hal_data->name, pe_conf->halPin, LCEC_CONF_STR_MAXLEN);
          generic_hal_data->name[LCEC_CONF_STR_MAXLEN - 1] = 0;
          generic_hal_data->type = pe_conf->halType;
          generic_hal_data->subType = pe_conf->subType;
          generic_hal_data->floatScale = pe_conf->floatScale;
          generic_hal_data->floatOffset = pe_conf->floatOffset;
          generic_hal_data->bitOffset = 0;
          generic_hal_data->bitLength = pe_conf->bitLength;
          generic_hal_data->invert = pe_conf->invert;
          generic_hal_data->extend = pe_conf->extend;
          generic_hal_data->raw = pe_conf->raw;
          generic_hal_data->dir = generic_hal_dir;
          generic_hal_data->pdo_idx = pe_conf->index;
          generic_hal_data->pdo_sidx = pe_conf->subindex;
          generic_hal_data->pdo_delta = pe_delta;
          generic_hal_data++;
        }

        // next pdo entry
        generic_pdo_entries++;
        break;

      case lcecConfTypeComplexEntry:
        // get config token
        ce_conf = (LCEC_CONF_COMPLEXENTRY_T *)conf;
        conf += sizeof(LCEC_CONF_COMPLEXENTRY_T);

        // check for pdoEntry
        if (pe_conf == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "pdoEntry for generic device missing\n");
          goto fail2;
        }

        // check for hal data
        if (generic_hal_data == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "HAL data for generic device missing\n");
          goto fail2;
        }

        // initialize hal data
        if (ce_conf->halPin[0] != 0) {
          strncpy(generic_hal_data->name, ce_conf->halPin, LCEC_CONF_STR_MAXLEN);
          generic_hal_data->name[LCEC_CONF_STR_MAXLEN - 1] = 0;
          generic_hal_data->type = ce_conf->halType;
          generic_hal_data->subType = ce_conf->subType;
          generic_hal_data->floatScale = ce_conf->floatScale;
          generic_hal_data->floatOffset = ce_conf->floatOffset;
          generic_hal_data->bitOffset = ce_conf->bitOffset;
          generic_hal_data->bitLength = ce_conf->bitLength;
          generic_hal_data->invert = ce_conf->invert;
          generic_hal_data->dir = generic_hal_dir;
          generic_hal_data->pdo_idx = pe_conf->index;
          generic_hal_data->pdo_sidx = pe_conf->subindex;
          generic_hal_data->pdo_delta = pe_delta;
          generic_hal_data++;
        }
        break;

      case lcecConfTypeSdoConfig:
        // get config token
        sdo_conf = (LCEC_CONF_SDOCONF_T *)conf;
        conf += sizeof(LCEC_CONF_SDOCONF_T) + sdo_conf->length;

        if (sdo_config == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "sdo_config is NULL\n");
          goto fail2;
        }

        // copy attributes
        sdo_config->index = sdo_conf->index;
        sdo_config->subindex = sdo_conf->subindex;
        sdo_config->length = sdo_conf->length;

        // copy data
        memcpy(sdo_config->data, sdo_conf->data, sdo_config->length);

        // a setting from a HAL parameter: made with the slave's other pins (ecat_make_sdoparams)
        if (sdo_conf->kind != ECAT_SDOPARAM_NONE) {
          ecat_sdoparam_slot_t *slot;
          if (slave->sdo_params == NULL &&
              (slave->sdo_params = LCEC_HAL_ALLOCATE_ARRAY(ecat_sdoparam_slot_t, ECAT_SDOPARAM_MAX)) == NULL) {
            rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "hal_malloc() for slave %s.%s failed\n", LCEC_MSG_PFX "hal_malloc() for SubDevice %s.%s failed\n"), master->name, slave->name);
            goto fail2;
          }
          if (slave->n_sdo_params == ECAT_SDOPARAM_MAX) {
            rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "slave %s.%s: too many settings with param\n", LCEC_MSG_PFX "SubDevice %s.%s: too many settings with param\n"), master->name, slave->name);
            goto fail2;
          }
          slot = &slave->sdo_params[slave->n_sdo_params++];
          memset(slot, 0, sizeof(*slot));
          slot->sdo = sdo_config;
          slot->kind = sdo_conf->kind & ~ECAT_SDOPARAM_FROM_SLAVE;
          slot->from_slave = (sdo_conf->kind & ECAT_SDOPARAM_FROM_SLAVE) != 0;
          memcpy(slot->name, sdo_conf->param, sizeof(slot->name));  // NUL-terminated by ecat_config.c
          slot->name[sizeof(slot->name) - 1] = 0;
        }

        sdo_config = (lcec_slave_sdoconf_t *)&sdo_config->data[sdo_config->length];
        sdo_config->index = 0xffff;
        break;

      case lcecConfTypeIdnConfig:
        // get config token
        idn_conf = (LCEC_CONF_IDNCONF_T *)conf;
        conf += sizeof(LCEC_CONF_IDNCONF_T) + idn_conf->length;

        if (idn_config == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "idn_config is NULL\n");
          goto fail2;
        }

        // copy attributes
        idn_config->drive = idn_conf->drive;
        idn_config->idn = idn_conf->idn;
        idn_config->state = idn_conf->state;
        idn_config->length = idn_conf->length;

        // copy data
        memcpy(idn_config->data, idn_conf->data, idn_config->length);

        idn_config = (lcec_slave_idnconf_t *)&idn_config->data[idn_config->length];
        break;

      case lcecConfTypeModParam:
        // get config token
        modparam_conf = (LCEC_CONF_MODPARAM_T *)conf;
        conf += sizeof(LCEC_CONF_MODPARAM_T);

        // check for slave
        if (slave == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Slave node for modparam config missing\n", LCEC_MSG_PFX "SubDevice node for modparam config missing\n"));
          goto fail2;
        }

        if (modparams == NULL) {
          rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "modparams is nullg\n");
          goto fail2;
        }

        // copy attributes
        modparams->id = modparam_conf->id;
        modparams->value = modparam_conf->value;
        modparams->name = modparam_conf->name;

        // next entry
        modparams++;
        break;

      default:
        rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "Unknown config item type\n");
        goto fail2;
    }
  }

  free(conf_buf);
  conf_buf = NULL;

  // allocate PDO entity memory
  for (master = first_master; master != NULL; master = master->next) {
    // stage 1 preinit: process all but FSOE logic devices
    for (slave = master->first_slave; slave != NULL; slave = slave->next) {
      if (!slave->is_fsoe_logic && slave->proc_preinit != NULL) {
        if (slave->proc_preinit(slave) < 0) {
          goto fail2;
        }
      }
    }

    // stage 2 preinit: process only FSOE logic devices (this depends on initialized fsoeConf data)
    for (slave = master->first_slave; slave != NULL; slave = slave->next) {
      if (slave->is_fsoe_logic && slave->proc_preinit != NULL) {
        if (slave->proc_preinit(slave) < 0) {
          goto fail2;
        }
      }
    }
  }

  return slave_count;

fail2:
  lcec_clear_config();
  free(conf_buf);
fail0:
  return -1;
}

/// @brief Clear configuration.
void lcec_clear_config(void) {
  lcec_master_t *master, *prev_master;
  lcec_slave_t *slave, *prev_slave;

  // iterate all masters
  master = last_master;
  while (master != NULL) {
    prev_master = master->prev;

    // iterate all masters
    slave = master->last_slave;
    while (slave != NULL) {
      prev_slave = slave->prev;

      // cleanup slave
      if (slave->proc_cleanup != NULL) {
        slave->proc_cleanup(slave);
      }

      slave = prev_slave;
    }

    lcec_stop_activator(master);

    // release master
    if (master->master) {
#ifdef EC_USPACE_MASTER
      // the master puts the card's interrupts back on their CPUs (irq-cpu): /proc/irq needs root
      uid_t user = 0;
      if (master->irq_cpu >= 0) user = (uid_t)setfsuid(0);
#endif
      ecrt_release_master(master->master);
#ifdef EC_USPACE_MASTER
      if (master->irq_cpu >= 0) setfsuid(user);
#endif
    }

    master = prev_master;
  }

#ifdef EC_USPACE_MASTER
  if (lcec_uspace_initialized) {
    uid_t user = setfsuid(0);  // ecrt_lib_cleanup() removes the socket in /run
    ecrt_lib_cleanup();
    setfsuid(user);
    if (lcec_uspace_lock_fd >= 0) {
      close(lcec_uspace_lock_fd);  // after the master has closed the interface
      lcec_uspace_lock_fd = -1;
    }
    lcec_uspace_initialized = 0;
  }
#endif
}

#ifdef __KERNEL__
/// @brief Lock LCEC.
static void lcec_request_lock(void *data) {
  lcec_master_t *master = (lcec_master_t *)data;
  rtapi_mutex_get(&master->mutex);
}

/// @brief Unlock LCEC.
static void lcec_release_lock(void *data) {
  lcec_master_t *master = (lcec_master_t *)data;
  rtapi_mutex_give(&master->mutex);
}
#endif

/// @brief Initialize LinuxCNC HAL pins for the master device.
lcec_master_data_t *lcec_init_master_hal(const char *pfx, int global) {
  lcec_master_data_t *hal_data;

  // alloc hal data
  if ((hal_data = LCEC_HAL_ALLOCATE(lcec_master_data_t)) == NULL) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "hal_malloc() for %s failed\n", pfx);
    return NULL;
  }
  memset(hal_data, 0, sizeof(lcec_master_data_t));

  // export pins
  if (lcec_pin_newf_list(hal_data, master_global_pins, pfx) != 0) {
    return NULL;
  }
  if (ecat_terms_etg && ecat_pinalias_apply(ecat_master_pin_aliases, pfx) != 0) {
    return NULL;
  }
  if (!global) {
    if (lcec_pin_newf_list(hal_data, master_pins, pfx) != 0) {
      return NULL;
    }
    if (lcec_param_newf_list(hal_data, master_params, pfx) != 0) {
      return NULL;
    }
  }

  return hal_data;
}

/// @brief Initialize generic LinuxCNC HAL pins for a slave
lcec_slave_state_t *lcec_init_slave_state_hal(char *master_name, char *slave_name) {
  lcec_slave_state_t *hal_data;

  // alloc hal data
  if ((hal_data = LCEC_HAL_ALLOCATE(lcec_slave_state_t)) == NULL) {
    rtapi_print_msg(RTAPI_MSG_ERR, LCEC_MSG_PFX "hal_malloc() for %s.%s.%s failed\n", LCEC_MODULE_NAME, master_name, slave_name);
    return NULL;
  }
  memset(hal_data, 0, sizeof(lcec_slave_state_t));

  // export pins
  if (lcec_pin_newf_list(hal_data, slave_pins, slave_name) != 0) {
    return NULL;
  }
  if (ecat_terms_etg && ecat_pinalias_apply(ecat_slave_pin_aliases, slave_name) != 0) {
    return NULL;
  }

  return hal_data;
}

/// @brief Update HAL pins for the master.
void lcec_update_master_hal(lcec_master_data_t *hal_data, ec_master_state_t *ms) {
  hal_set_uint(hal_data->slaves_responding, ms->slaves_responding);
  hal_set_bool(hal_data->state_init, (ms->al_states & 0x01) != 0);
  hal_set_bool(hal_data->state_preop, (ms->al_states & 0x02) != 0);
  hal_set_bool(hal_data->state_safeop, (ms->al_states & 0x04) != 0);
  hal_set_bool(hal_data->state_op, (ms->al_states & 0x08) != 0);
  hal_set_bool(hal_data->link_up, ms->link_up);
}

/// @brief Update generic HAL pins for a slave.
void lcec_update_slave_state_hal(lcec_slave_state_t *hal_data, ec_slave_config_state_t *ss) {
  hal_set_bool(hal_data->online, ss->online);
  hal_set_bool(hal_data->operational, ss->operational);
  hal_set_bool(hal_data->state_init, (ss->al_state & 0x01) != 0);
  hal_set_bool(hal_data->state_preop, (ss->al_state & 0x02) != 0);
  hal_set_bool(hal_data->state_safeop, (ss->al_state & 0x04) != 0);
  hal_set_bool(hal_data->state_op, (ss->al_state & 0x08) != 0);
}

/// @brief Update all input pins across all masters and slaves.
void lcec_read_all(void *arg, long period) {
  lcec_master_t *master;

  int dc_sync_failed = 0;

  // initialize global state
  global_ms.slaves_responding = 0;
  global_ms.al_states = 0;
  global_ms.link_up = (first_master != NULL);

  // process slaves; ecat.all-op: every master's all-op (none: false)
  int all_op = (first_master != NULL);
  for (master = first_master; master != NULL; master = master->next) {
    lcec_read_master(master, period);
    dc_sync_failed = dc_sync_failed || master->dc_sync_failed;
    all_op = all_op && master->all_op;
  }

  // update global state pins
  lcec_update_master_hal(global_hal_data, &global_ms);
  hal_set_bool(global_hal_data->dc_sync_failed, dc_sync_failed);
  hal_set_bool(global_hal_data->all_op, all_op);
}

/// @brief Update all output pins across all masters and slaves.
void lcec_write_all(void *arg, long period) {
  lcec_master_t *master;

  // process slaves
  for (master = first_master; master != NULL; master = master->next) {
    lcec_write_master(master, period);
  }
}

/// @brief Activate master on first call (delayed activation)
/// This ensures activation happens inside the real-time thread,
/// minimizing the delay between activation and cyclic communication.
static int lcec_activate_master(lcec_master_t *master) {
  struct timeval tv;
  
  uint64_t initial_app_time;
  
  if (__atomic_load_n(&master->activated, __ATOMIC_ACQUIRE)) {
    return 0;  // Already activated
  }
  if (master->activate_requested) {
    return -1;  // The helper thread is activating the master; skip this cycle
  }
  
  rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "Activating master %s (delayed activation in RT thread)\n", LCEC_MSG_PFX "Activating MainDevice %s (delayed activation in RT thread)\n"), master->name);
  
  // Initialize application time base (now we're in the RT thread context)
  lcec_gettimeofday(&tv);
  master->app_time_base = EC_TIMEVAL2NANO(tv);
  
#ifdef RTAPI_TASK_PLL_SUPPORT
  master->dc_time_valid_last = 0;
#endif

  // Always use simple wall-clock time formula
  master->app_time_base -= rtapi_get_time();

#ifdef RTAPI_TASK_PLL_SUPPORT
  // Anchor the initial app time to the nominal start of the current servo
  // thread period plus globalShiftTime. IgH places SYNC0 at
  //   app_start_time + n * sync0Cycle + sync0Shift
  // (see fsm_slave_config.c), so SYNC0 fires globalShiftTime + sync0Shift
  // after the nominal start of each servo thread period, independent of
  // wake-up latency and of when lcec's read function happens to run.
  // globalShiftTime is the master's global shift; sync0Shift stays the
  // slave's own (user defined) shift, normally 0.
  // globalShiftTime < appTimePeriod, so the next cycle's app time (taken
  // from "now") is still larger than this one.
  {
    long long ref = rtapi_task_pll_get_reference();
    initial_app_time = master->app_time_base + ((ref > 0) ? ref : rtapi_get_time());
  }
  master->app_time_last = initial_app_time;
  initial_app_time += master->global_shift_time;
  master->app_start_time = initial_app_time;
  master->send_offset_last = 0;
  master->dc_app_offset = 0;
  master->dc_app_offset_valid = 0;
#else
  initial_app_time = master->app_time_base + rtapi_get_time() + master->global_shift_time;
  if (master->sync_to_ref_clock) {
    rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "unable to sync master %s cycle to reference clock, RTAPI_TASK_PLL_SUPPORT not present\n", LCEC_MSG_PFX "unable to sync MainDevice %s cycle to reference clock, RTAPI_TASK_PLL_SUPPORT not present\n"),
        master->name);
  }
#endif

  // Set application time BEFORE activate. The first call sets app_start_time
  // in IgH, which is the anchor for the DC SYNC0 phase calculation.
  ecrt_master_application_time(master->master, initial_app_time);
  rtapi_print_msg(RTAPI_MSG_INFO, LCEC_MSG_PFX "Initial app_time set to %llu\n", (unsigned long long)initial_app_time);

  // Hand ecrt_master_activate() to the helper thread (see lcec_activator_main):
  // in the kernel master it took ~200 ms, and the servo thread then ran its
  // missed cycles back to back (frames not back in time, 2026-12-25)
  master->activate_requested = 1;
  sem_post(&((lcec_activator_t *)master->activator)->sem);
  return -1;  // skip this cycle
}

/// @brief Read all input pins on a master and its slaves.
void lcec_read_master(void *arg, long period) {
  lcec_master_t *master = (lcec_master_t *)arg;
  long long began = rtapi_get_time();
  int in_back;
  lcec_slave_t *slave;
  int check_states;
  int dc_sync_failed;

#ifdef RTAPI_TASK_PLL_SUPPORT
  {
    // the read's start from the nominal start: the read-offset pin
    long long ref = rtapi_task_pll_get_reference();
    master->began_offset = ref > 0 ? (int32_t)(began - ref) : LCEC_AUTOSHIFT_NO_READ;
  }
#endif

  // The servo thread's period is the cycle time (see ecat_config.h)
  if (master->app_time_period == 0) {
    master->app_time_period = period;
    if (master->events != NULL) master->events->period_ns = (uint32_t)period;
    for (slave = master->first_slave; slave != NULL; slave = slave->next)
      if (slave->n_sdo_params > 0 && ecat_apply_sdoparams(slave) != 0) master->sdoparam_failed = 1;
    ecat_config_dc(master);
    ecat_select_ref_clock(master);
    ecat_config_eoe(master);
    ecat_monitor_setup(master);
  }

  // Delayed activation: activate master on first read call
  // Per EtherCAT standard, the cycle starts with receive, so activate here
  // First receive will be empty (no frame sent yet), but that's safe
  if (!master->activated) {
    if (master->sdoparam_failed) return;  // said at the first cycle
    if (lcec_activate_master(master) != 0) {
      return;  // Activation failed, skip this cycle
    }
  }

  // check period
  if (period != master->period_last) {
    master->period_last = period;
    if (master->app_time_period != period) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "Invalid appTimePeriod of %u for master %s (should be %ld).\n", LCEC_MSG_PFX "Invalid appTimePeriod of %u for MainDevice %s (should be %ld).\n"), master->app_time_period,
          master->name, period);
    }
  }

  // get state check flag
  if (master->state_update_timer > 0) {
    check_states = 0;
    master->state_update_timer -= period;
  } else {
    check_states = 1;
    master->state_update_timer = LCEC_STATE_UPDATE_PERIOD;
  }

  // receive process data & master state
  rtapi_mutex_get(&master->mutex);
  fprobe_frame(master, began, period);
  in_back = inframe_frame(master, period);
  ecrt_master_receive(master->master);
  ecrt_domain_process(master->domain);
  inframe_take(master, in_back);
  hal_set_sint(master->hal_data->input_age, master->input_age);
  fprobe_main(master);
  ecrt_domain_state(master->domain, &master->domain_state);
  // the single-miss rule: one cycle without valid process data is held
  ecat_hold_cycle(&master->hold, master->domain_state.wc_state, master->all_op);
  if (check_states) {
    ecrt_master_state(master->master, &master->ms);
  }
  rtapi_mutex_give(&master->mutex);

  // update state pins
  lcec_update_master_hal(master->hal_data, &master->ms);
  // the flight recorder: what changed
  ecat_events_wc(master->events, &master->ev_last, master->domain_state.wc_state);

  // update global state
  global_ms.slaves_responding += master->ms.slaves_responding;
  global_ms.al_states |= master->ms.al_states;
  global_ms.link_up = global_ms.link_up && master->ms.link_up;

  // process slaves
  dc_sync_failed = 0;
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    // get slaves state
    rtapi_mutex_get(&master->mutex);
    if (check_states) {
      ecrt_slave_config_state(slave->config, &slave->state);
    }
    rtapi_mutex_give(&master->mutex);
    if (slave->n_sdo_params > 0 && master->activated) ecat_sdoparams_live(master, slave);
    if (check_states) {
      lcec_update_slave_state_hal(slave->hal_state_data, &slave->state);
#ifdef EC_HAVE_DC_SYNC_FAILED
      slave->dc_sync_failed = slave->state.dc_sync_failed;
#else
      // the kernel master has no DC sync check for the application: ecat's own
      // (a DC slave that is not the reference clock: mon.dc)
      slave->dc_sync_failed = slave->mon.dc && ecat_dcsync_cycle(&slave->dcsync, ecat_events_now(), slave->state.online);
#endif
      hal_set_bool(slave->hal_state_data->dc_sync_failed, slave->dc_sync_failed);
      dc_sync_failed = dc_sync_failed || slave->dc_sync_failed;
      ecat_events_slave(master->events, &slave->ev_last, slave->index, slave->state.al_state, slave->state.online,
          slave->state.operational, slave->dc_sync_failed);
    }

    // process read function
    if (slave->proc_read != NULL) {
      slave->proc_read(slave, period);
    }
  }

  // all-op: every slave of the configuration is in OP. Slaves that are on
  // the bus but not in the file (or `unused`) stay in PREOP and do not count:
  // the master's own al_states covers the whole bus.
  if (check_states) {
    int all_op = master->ms.link_up && master->first_slave != NULL;
    for (slave = master->first_slave; slave != NULL; slave = slave->next) {
      if (!slave->state.operational) all_op = 0;
    }
    master->all_op = all_op;
  }
  hal_set_bool(master->hal_data->all_op, master->all_op);
  // the event log's AL states are those of the slaves of the file: a slave that is only on the bus stays in
  // PREOP, which is not a change to report
  if (check_states) {
    unsigned int al_states = 0;
    for (slave = master->first_slave; slave != NULL; slave = slave->next) al_states |= slave->state.al_state;
    ecat_events_master(master->events, &master->ev_last, master->ms.link_up,
        master->first_slave != NULL ? al_states : master->ms.al_states, master->ms.slaves_responding);
  }

  // a slave whose DC sync check timed out, as of the last state check
  if (check_states) {
    master->dc_sync_failed = dc_sync_failed;
    hal_set_bool(master->hal_data->dc_sync_failed, dc_sync_failed);
  }

  // ready: the bus as the machine needs it; why it fell, once (not while the slaves are taken down at the stop)
  if (ecat_ready_cycle(&master->ready, master->ms.link_up, master->all_op, master->domain_state.wc_state,
                       master->dc_sync_failed) && !master->taking_down) {
    ready_report(master);
  }
  hal_set_bool(master->hal_data->ready, master->ready.ready);

  ecat_monitor(master);
}

#ifdef RTAPI_TASK_PLL_SUPPORT
/// @brief Update the PLL / DC phase state of a master.
///
/// Called after the frame has been sent. `dc_time` is the (lower 32 bits of
/// the) DC reference clock time sampled when the *previous* cycle's frame
/// passed the reference slave.
///
/// The phase error is the position of the previous cycle's nominal thread
/// start in DC time, relative to the thread grid anchor
/// (app_start_time - globalShiftTime), modulo appTimePeriod and wrapped to
/// +/- half a period. When it is zero, SYNC0 fires globalShiftTime +
/// sync0Shift ns (plus the master's transmit delay) after the nominal start
/// of the servo thread period.
static void lcec_update_dc_phase(lcec_master_t *master, int dc_time_valid, uint32_t dc_time, uint64_t app_time, long long send_offset) {
  lcec_master_data_t *hal_data = master->hal_data;
  int64_t period = master->app_time_period;
  int32_t step;
  int phase_valid = 0;

  hal_set_sint(hal_data->pll_err, 0);
  hal_set_sint(hal_data->pll_out, 0);
  hal_set_bool(hal_data->dc_phased, 0);
  hal_set_sint(hal_data->send_offset, (int32_t)send_offset);
  hal_set_sint(hal_data->turnaround_requested, master->turnaround);
  if (master->began_offset != LCEC_AUTOSHIFT_NO_READ) hal_set_sint(hal_data->read_offset, master->began_offset);

  // the first read dc_time value seems to be invalid, so wait for two successive successful reads
  if (dc_time_valid && master->dc_time_valid_last && period > 0) {
    // cyclic communication is running; ignore the slow start-up cycles for the max value
    if (hal_get_sint(hal_data->send_offset) > hal_get_sint(hal_data->send_offset_max)) {
      hal_set_sint(hal_data->send_offset_max, hal_get_sint(hal_data->send_offset));
    }
    // the read's start: what one cycle's window starts from (two frames a cycle)
    if (master->began_offset != LCEC_AUTOSHIFT_NO_READ &&
        (hal_get_sint(hal_data->read_offset_min) == 0 || master->began_offset < hal_get_sint(hal_data->read_offset_min))) {
      hal_set_sint(hal_data->read_offset_min, master->began_offset);
    }

    // Track the 64-bit offset between DC time and app time by unwrapping the
    // 32-bit DC time. The offset drifts slowly (syncToRefClock=true) or stays
    // nearly constant (syncToRefClock=false), so the per-cycle change always
    // fits in 32 bits. This also makes the initial garbage offset (before IgH
    // has written the slaves' system time offsets) disappear on its own.
    int32_t delta;
    if (!master->dc_app_offset_valid) {
      master->dc_app_offset = (int32_t)(dc_time - (uint32_t)master->app_time_last);
      master->dc_app_offset_valid = 1;
      delta = 0;
    } else {
      delta = (int32_t)(dc_time - (uint32_t)(master->app_time_last + master->dc_app_offset));
      master->dc_app_offset += delta;
    }

    if ((uint32_t)abs(delta) > hal_get_uint(hal_data->pll_max_err)) {
      // DC time jumped (e.g. IgH wrote the system time offset). The offset
      // has been tracked, but skip control this cycle and document the event.
      hal_set_uint(hal_data->pll_reset_cnt, hal_get_uint(hal_data->pll_reset_cnt) + 1);
    } else {
      // DC time at the previous cycle's nominal thread start
      uint64_t dc_wake = master->app_time_last + master->dc_app_offset - master->send_offset_last;
      int64_t phase = (int64_t)(dc_wake - (master->app_start_time - master->global_shift_time)) % period;
      if (phase > period / 2) {
        phase -= period;
      } else if (phase < -(period / 2)) {
        phase += period;
      }
      // positive error: thread starts too early relative to SYNC0, lengthen period
      hal_set_sint(hal_data->pll_err, (int32_t)(-phase));
      phase_valid = 1;
    }

    if (phase_valid && (uint32_t)abs(hal_get_sint(hal_data->pll_err)) < hal_get_uint(hal_data->dc_phase_max_err)) {
      hal_set_bool(hal_data->dc_phased, 1);
    }

    // the main frame's lead on SYNC0, both in DC time: when it passed the
    // reference clock (dc_time, unwrapped) and the SYNC0 grid IgH wrote from
    // app_start_time (fsm_slave_config.c); the master's transmit delay is in
    // neither's offset, so this is the real time from the frame to SYNC0
    if (phase_valid) {
      int32_t lead = lcec_sync0_lead(master->app_start_time, master->app_time_last + master->dc_app_offset, period);
      hal_set_sint(hal_data->sync0_lead, lead);
      if (hal_get_bool(hal_data->dc_phased) && master->all_op &&
          (hal_get_sint(hal_data->sync0_lead_min) == 0 || lead < hal_get_sint(hal_data->sync0_lead_min))) {
        hal_set_sint(hal_data->sync0_lead_min, lead);
      }
    }

    // globalShiftTime="auto": a new shift moves the thread against SYNC0
    // through the PLL below, pll-step per cycle, as at start-up
    if (master->auto_shift) {
      // margins from the pins: the slaves' measured needs (ecat_slavetime_margins) unless set by hand
      int chosen = lcec_autoshift_margins(&master->autoshift, hal_get_uint(hal_data->auto_shift_margin),
                                          hal_get_uint(hal_data->auto_shift_input_margin));
      if (lcec_autoshift_update_read(&master->autoshift, hal_get_bool(hal_data->dc_phased) && hal_get_bool(hal_data->all_op), hal_get_sint(hal_data->send_offset),
                                     master->read_offset))
        chosen = 1;
      if (chosen) {
        int cycles = lcec_autoshift_cycles(master->autoshift.state);
        int aim = master->turnaround == 1 ? 1 : 2;
        master->global_shift_time = master->autoshift.shift;
        ecat_events_add(master->events, ECAT_EV_SHIFT, -1, master->global_shift_time, (uint32_t)cycles);
        // the configured turn-around is the aim (two frames a cycle: one, else
        // two); the cia402 profile takes the input age of each cycle, but three
        // is reported as an error
        rtapi_print_msg(master->autoshift.fits && cycles <= aim ? RTAPI_MSG_INFO : RTAPI_MSG_ERR,
            ECAT_T(LCEC_MSG_PFX "master %s: send-offset %lld..%lld ns, globalShiftTime %u ns, turn-around %d cycles%s\n", LCEC_MSG_PFX "MainDevice %s: send-offset %lld..%lld ns, globalShiftTime %u ns, turn-around %d cycles%s\n"), master->name,
            (long long)master->autoshift.send_min, (long long)master->autoshift.send_max, master->global_shift_time,
            cycles,
            !master->autoshift.fits ? ", but the send-offset varies too much for it to be the same in every cycle"
            : cycles == 3 ? ", not 2: the send-offset varies too much (servo thread latency); drive profiles count on 2"
            : cycles > aim ? ", not 1: SYNC0 does not fit between the write's frame and the next read's input frame"
                           : "");
      }
      hal_set_sint(hal_data->turnaround_cycles, lcec_autoshift_cycles(master->autoshift.state));
      hal_set_uint(hal_data->shift_time, master->global_shift_time);
    }

    // syncToRefClock=true: DC is the clock source; steer the servo thread so
    // that its nominal start keeps a fixed phase to SYNC0.
    // syncToRefClock=false: the DC follows the master clock and SYNC0 is
    // already anchored to the thread grid via app_start_time; pll_err is
    // only calculated for monitoring.
    if (master->sync_to_ref_clock && phase_valid) {
      rtapi_uint step_pin = hal_get_uint(hal_data->pll_step);
      step = step_pin > INT32_MAX ? INT32_MAX : (int32_t)step_pin;
      hal_set_sint(hal_data->pll_out, (hal_get_sint(hal_data->pll_err) < 0) ? -step : step);
    }
  }

  // Only masters that steer the thread touch the thread's PLL correction, so
  // that a non-synchronizing master doesn't cancel another master's correction.
  if (master->sync_to_ref_clock) {
    rtapi_task_pll_set_correction(hal_get_sint(hal_data->pll_out));
  }
  master->app_time_last = app_time;
  master->send_offset_last = send_offset;
  master->dc_time_valid_last = dc_time_valid;
}
#endif

/// @brief An orderly stop: while ecat.take-down (or <master>.take-down) is
/// set, every output is zero and the slaves are taken to PREOP, with process
/// data still exchanged in every cycle. Slaves that instead lose their
/// process data in SAFEOP or OP stop with an error (sync manager watchdog,
/// synchronization error), and CiA 402 drives latch a communication fault.
/// Set it before the servo thread stops, and wait until no slave is above
/// PREOP (the state-safeop and state-op pins): ecat-take-down does both,
/// from [HAL]SHUTDOWN. Clearing it takes the slaves back to OP.
static void lcec_take_down(lcec_master_t *master) {
  int take = hal_get_bool(global_hal_data->take_down) || hal_get_bool(master->hal_data->take_down);

  if (take != master->taking_down) {
    master->taking_down = take;
    // what follows (working counter, PREOP) is the orderly stop, not a fault
    ecat_events_add(master->events, ECAT_EV_TAKE_DOWN, -1, take, 0);
#if defined(EC_HAVE_REQUEST_AL_STATE) || (defined(LCEC_HAVE_GUARD) && !defined(EC_USPACE_MASTER))
#ifdef EC_HAVE_REQUEST_AL_STATE
    ecrt_master_request_al_state(master->master, take ? EC_AL_STATE_PREOP : EC_AL_STATE_OP);
#else
    // the kernel master: the guard's ioctl, made in the guard task (it may wait
    // for the master's lock, which the servo thread must not)
    __atomic_store_n(&master->guard_pending, take ? EC_AL_STATE_PREOP : EC_AL_STATE_OP, __ATOMIC_RELEASE);
#endif
    rtapi_print_msg(RTAPI_MSG_INFO, ECAT_T(LCEC_MSG_PFX "master %s: %s\n", LCEC_MSG_PFX "MainDevice %s: %s\n"), master->name,
        take ? ECAT_T("take-down: outputs zero, slaves to PREOP", "take-down: outputs zero, SubDevices to PREOP") : ECAT_T("take-down cleared: slaves to OP", "take-down cleared: SubDevices to OP"));
#else
    if (take) {
      rtapi_print_msg(RTAPI_MSG_ERR, ECAT_T(LCEC_MSG_PFX "master %s: take-down: outputs zero; this master cannot take the slaves to PREOP\n", LCEC_MSG_PFX "MainDevice %s: take-down: outputs zero; this MainDevice cannot take the SubDevices to PREOP\n"),
          master->name);
    }
#endif
  }
  if (take && master->process_data != NULL) {
    memset(master->process_data, 0, master->process_data_len);
  }
}

/// @brief Write all output pins on a master and its slaves.
void lcec_write_master(void *arg, long period) {
  lcec_master_t *master = (lcec_master_t *)arg;
  lcec_slave_t *slave;
  uint64_t app_time;
  long long now;
#ifdef RTAPI_TASK_PLL_SUPPORT
  long long ref;
  uint32_t dc_time;
  int dc_time_valid;
#endif

  // Skip if master not yet activated (should have been activated in read)
  if (!__atomic_load_n(&master->activated, __ATOMIC_ACQUIRE)) {
    return;
  }

  // process slaves
  for (slave = master->first_slave; slave != NULL; slave = slave->next) {
    if (slave->proc_write != NULL) {
      slave->proc_write(slave, period);
    }
  }

#ifdef RTAPI_TASK_PLL_SUPPORT
  // nominal start time of the current servo thread period
  ref = rtapi_task_pll_get_reference();
#endif

  fprobe_command(master);
#ifdef LCEC_HAVE_GUARD
  lcec_guard_resumed(master);
#endif
  lcec_take_down(master);

  // send process data
  rtapi_mutex_get(&master->mutex);
  ecrt_domain_queue(master->domain);

  // update application time
  now = rtapi_get_time();
  app_time = master->app_time_base + now;

  ecrt_master_application_time(master->master, app_time);

  // sync ref clock to master
  if (!master->sync_to_ref_clock) {
    if (master->sync_ref_cnt == 0) {
      master->sync_ref_cnt = master->sync_ref_cycles;
      ecrt_master_sync_reference_clock(master->master);
    }
    master->sync_ref_cnt--;
  }

#ifdef RTAPI_TASK_PLL_SUPPORT
  // Get reference clock time (always needed for DC phase checking, regardless of sync_to_ref_clock mode).
  // The time comes back in the sync datagram of the last cycle: none in the first cycle, where IgH's
  // library would print "Failed to get reference clock time: Input/output error" from this thread.
  dc_time = 0;
  dc_time_valid = master->sync_sent && (ecrt_master_reference_clock_time(master->master, &dc_time) == 0);
#endif

  // sync slaves to ref clock
  ecrt_master_sync_slave_clocks(master->master);
  master->sync_sent = 1;

  // send domain data
  ecrt_master_send(master->master);
#ifdef LCEC_HAVE_GUARD
  __atomic_store_n(&master->last_cycle, rtapi_get_time(), __ATOMIC_RELEASE);
#endif
  rtapi_mutex_give(&master->mutex);

#ifdef RTAPI_TASK_PLL_SUPPORT
  // done after ecrt_master_send() to reduce jitter
  lcec_update_dc_phase(master, dc_time_valid, dc_time, app_time, (ref > 0) ? (now - ref) : 0);
#endif
}


#ifndef __KERNEL__
#define BACKTRACE_SIZE 100

// Print a stack backtrace.  This presumably won't work in kernel
// mode.  It doesn't work *quite* right, in that it doesn't pick up
// symbols from lcec.so, but the offsets are enough to debug many
// problems.  Use `objdump --syms /usr/lib/linuxcnc/modules/lcec.so |
// sort | less` to extract a sorted list of symbols if needed.
static void sigsegv_handler(int sig) {
  struct sigaction act;
  int nptrs, i;
  void *buffer[BACKTRACE_SIZE];
  char **strings;

  fprintf(stderr, "LinuxCNC Ethercat crashed with signal %d\n", sig);

  fprintf(stderr, "-- STACK TRACE START\n");
  nptrs = backtrace(buffer, BACKTRACE_SIZE);
  strings = backtrace_symbols(buffer, nptrs);
  if (strings == NULL) {
    return;
  }

  for (i = 0; i < nptrs; ++i) {
    fprintf(stderr, "%d\t%s\n", i, strings[i]);
  }

  free(strings);

  fprintf(stderr, "-- STACK TRACE END\n");

  /* Restore the default behavior for the traped signal */
  sigemptyset(&act.sa_mask);
  act.sa_flags = SA_NODEFER | SA_ONSTACK | SA_RESETHAND;
  act.sa_handler = SIG_DFL;
  sigaction(sig, &act, NULL);
  kill(getpid(), sig);
}
#endif
