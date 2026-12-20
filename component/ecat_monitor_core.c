//
//  Long-term monitoring of the bus: the logic (see ecat_monitor_core.h).
//

#include "ecat_monitor_core.h"

#include <string.h>

#define NS_PER_S 1000000000ull

/// The index of a counter in the arrays, and back to its code.
static int index_of(int kind, int port) {
  switch (kind) {
    case ECAT_MON_RX: return port;
    case ECAT_MON_PHY: return 4 + port;
    case ECAT_MON_LOST: return 8 + port;
    default: return 12 + (kind - ECAT_MON_PROCESSING);
  }
}

static uint32_t code_of(int i) {
  if (i < 4) return ecat_mon_code(ECAT_MON_RX, i);
  if (i < 8) return ecat_mon_code(ECAT_MON_PHY, i - 4);
  if (i < 12) return ecat_mon_code(ECAT_MON_LOST, i - 8);
  return ecat_mon_code(ECAT_MON_PROCESSING + (i - 12), 0);
}

void ecat_mon_slave_init(ecat_mon_slave_t *s, int position, int dc, uint64_t now_ns) {
  memset(s, 0, sizeof(*s));
  s->position = position;
  s->dc = dc;
  s->period_ns = now_ns;
  s->start_ns = now_ns;
}

void ecat_mon_master_init(ecat_mon_master_t *m, uint64_t now_ns) {
  memset(m, 0, sizeof(*m));
  m->period_ns = now_ns;
  m->start_ns = now_ns;
}

/// A counter read: its growth since the last read is recorded. The first
/// read only sets the base. A value below the last means the counter was
/// cleared (or the slave restarted): it grew by the new value.
static void counter(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, int kind, int port, uint32_t value) {
  int i = index_of(kind, port);
  uint32_t grew;

  if (!s->have[i]) {
    s->have[i] = 1;
    s->seen |= 1u << i;
    s->last[i] = value;
    return;
  }
  grew = value >= s->last[i] ? value - s->last[i] : value;
  s->last[i] = value;
  if (grew == 0) return;
  if (s->grew_ns[i] == 0 || now_ns - s->grew_ns[i] >= (uint64_t)ECAT_MON_QUIET_S * NS_PER_S) {
    ecat_events_add(log, ECAT_EV_MON_ONSET, s->position, code_of(i), grew);
  }
  s->grew_ns[i] = now_ns;
  s->sum[i] += grew;
  s->total += grew;
}

void ecat_mon_errors(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, const uint8_t *r) {
  int p;

  for (p = 0; p < 4; p++) {
    counter(log, s, now_ns, ECAT_MON_RX, p, r[2 * p]);
    counter(log, s, now_ns, ECAT_MON_PHY, p, r[2 * p + 1]);
    counter(log, s, now_ns, ECAT_MON_LOST, p, r[0x10 + p]);
  }
  counter(log, s, now_ns, ECAT_MON_PROCESSING, 0, r[0x0C]);
  counter(log, s, now_ns, ECAT_MON_PDI, 0, r[0x0D]);
}

void ecat_mon_ports(ecat_mon_slave_t *s, uint16_t dl_status) {
  int p;

  s->ports_known = 1;
  for (p = 0; p < 4; p++) {
    if (dl_status & (1u << (9 + 2 * p))) s->ports |= 1u << p;
  }
}

uint32_t ecat_mon_watched(const ecat_mon_slave_t *s) {
  uint32_t w = s->seen;
  int p, k;

  if (!s->ports_known) return w;
  for (p = 0; p < 4; p++) {
    if (s->ports & (1u << p)) continue;
    for (k = 0; k < 3; k++) {
      int i = 4 * k + p;   // rx, phy, lost of port p
      if (s->grew_ns[i] == 0) w &= ~(1u << i);
    }
  }
  return w;
}

void ecat_mon_watchdogs(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, const uint8_t *r, int op) {
  int i = index_of(ECAT_MON_PD_WATCHDOG, 0);

  // the process data watchdog expires whenever the slave is not in OP: only its growth in OP counts
  if (op) {
    counter(log, s, now_ns, ECAT_MON_PD_WATCHDOG, 0, r[2]);
  } else {
    s->have[i] = 0;
  }
  counter(log, s, now_ns, ECAT_MON_PDI_WATCHDOG, 0, r[3]);
}

void ecat_mon_sync(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, int kind, uint16_t value) {
  counter(log, s, now_ns, kind, 0, value);
}

void ecat_mon_dc(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns, uint32_t raw, int op) {
  uint32_t mag = raw & 0x7FFFFFFFu;

  if (!op) return;

  s->seen |= ECAT_MON_WATCH_DC;
  s->dc_diff = (raw & 0x80000000u) ? -(int32_t)mag : (int32_t)mag;
  s->dc_samples++;
  if (mag > s->dc_max) s->dc_max = mag;
  if (mag > s->dc_max_all) s->dc_max_all = mag;
  if (mag > ECAT_MON_DC_LIMIT_NS &&
      (s->dc_over_ns == 0 || now_ns - s->dc_over_ns >= (uint64_t)ECAT_MON_DC_OVER_EVERY_S * NS_PER_S)) {
    ecat_events_add(log, ECAT_EV_MON_DC_OVER, s->position, mag, ECAT_MON_DC_LIMIT_NS);
    s->dc_over_ns = now_ns;
  }
}

static uint32_t seconds(uint64_t ns) { return (uint32_t)((ns + NS_PER_S / 2) / NS_PER_S); }

/// The period's summaries, the period ended now.
static void slave_summaries(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns) {
  int i;

  for (i = 0; i < ECAT_MON_COUNTERS; i++) {
    if (s->sum[i]) ecat_events_add(log, ECAT_EV_MON_SUM, s->position, code_of(i), s->sum[i]);
    s->sum[i] = 0;
  }
  if (s->dc && s->dc_samples) ecat_events_add(log, ECAT_EV_MON_DC, s->position, s->dc_max, s->dc_samples);
  s->dc_max = 0;
  s->dc_samples = 0;
  ecat_events_add(log, ECAT_EV_MON_WATCH, s->position, ecat_mon_watched(s), seconds(now_ns - s->period_ns));
  s->announced = 1;
  s->period_ns = now_ns;
}

void ecat_mon_slave_period(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns) {
  if (now_ns - s->period_ns >= (uint64_t)ECAT_MON_PERIOD_S * NS_PER_S) {
    slave_summaries(log, s, now_ns);
  } else if (!s->announced && now_ns - s->start_ns >= (uint64_t)ECAT_MON_ANNOUNCE_S * NS_PER_S) {
    ecat_events_add(log, ECAT_EV_MON_WATCH, s->position, ecat_mon_watched(s), 0);
    s->announced = 1;
  }
}

void ecat_mon_slave_flush(ecat_events_t *log, ecat_mon_slave_t *s, uint64_t now_ns) {
  if (now_ns > s->period_ns) slave_summaries(log, s, now_ns);
}

void ecat_mon_wc(ecat_mon_master_t *m, unsigned wc_state) {
  m->seen |= 1;
  if (wc_state == 0) {
    m->wc_zero++;
    m->wc_bad_all++;
  } else if (wc_state == 1) {
    m->wc_incomplete++;
    m->wc_bad_all++;
  }
}

int ecat_hold_cycle(ecat_hold_t *h, unsigned wc_state, int all_op) {
  int complete = wc_state == 2;
  h->held = !complete && h->complete_last && all_op;
  h->complete_last = complete;
  if (h->held) {
    h->held_all++;
    h->unreported++;
  }
  return h->held;
}

int ecat_ready_cycle(ecat_ready_t *r, int link_up, int all_op, unsigned wc_state, int dc_sync_failed) {
  int was = r->ready;
  r->incomplete = wc_state == 2 ? 0 : r->incomplete + 1;
  if (!link_up) r->cause = ECAT_READY_LINK;
  else if (!all_op) r->cause = ECAT_READY_NOT_OP;
  else if (r->incomplete >= 2) r->cause = ECAT_READY_BUS_LOST;
  else if (dc_sync_failed) r->cause = ECAT_READY_DC;
  else r->cause = ECAT_READY_OK;
  r->ready = r->cause == ECAT_READY_OK;
  return was && !r->ready;
}

uint64_t ecat_warn_due(ecat_warn_t *w, uint64_t total, uint64_t now_ns, int active) {
  uint64_t n;
  if (!active || !w->started || total < w->base) {
    w->base = total;
    w->started = 1;
    return 0;
  }
  n = total - w->base;
  if (!n) return 0;
  if (w->reported_ns && now_ns - w->reported_ns < (uint64_t)ECAT_HOLD_REPORT_S * NS_PER_S) return 0;
  w->reported_ns = now_ns ? now_ns : 1;
  w->base = total;
  return n;
}

int ecat_warn_pick(const uint32_t *now, uint32_t *base, int n, int *others) {
  int i, best = -1;
  uint32_t most = 0;
  *others = 0;
  for (i = 0; i < n; i++) {
    uint32_t d = now[i] > base[i] ? now[i] - base[i] : 0;
    if (d) {
      if (best >= 0) (*others)++;
      if (d > most) {
        most = d;
        best = i;
      }
    }
    base[i] = now[i];
  }
  return best;
}

uint32_t ecat_hold_report(ecat_hold_t *h, uint64_t now_ns) {
  uint32_t n = h->unreported;
  if (!n) return 0;
  if (h->reported_ns && now_ns - h->reported_ns < (uint64_t)ECAT_HOLD_REPORT_S * NS_PER_S) return 0;
  h->reported_ns = now_ns ? now_ns : 1;
  h->unreported = 0;
  return n;
}

static void master_summaries(ecat_events_t *log, ecat_mon_master_t *m, uint64_t now_ns) {
  if (m->wc_zero || m->wc_incomplete) ecat_events_add(log, ECAT_EV_MON_WC, -1, m->wc_zero, m->wc_incomplete);
  if (m->lost_sum) ecat_events_add(log, ECAT_EV_MON_SUM, -1, ecat_mon_code(ECAT_MON_FRAMES_LOST, 0), m->lost_sum);
  m->wc_zero = m->wc_incomplete = 0;
  m->lost_sum = 0;
  ecat_events_add(log, ECAT_EV_MON_WATCH, -1, m->seen, seconds(now_ns - m->period_ns));
  m->announced = 1;
  m->period_ns = now_ns;
}

void ecat_mon_master_period(ecat_events_t *log, ecat_mon_master_t *m, uint64_t now_ns) {
  if (now_ns - m->period_ns >= (uint64_t)ECAT_MON_PERIOD_S * NS_PER_S) {
    master_summaries(log, m, now_ns);
  } else if (!m->announced && now_ns - m->start_ns >= (uint64_t)ECAT_MON_ANNOUNCE_S * NS_PER_S) {
    ecat_events_add(log, ECAT_EV_MON_WATCH, -1, m->seen, 0);
    m->announced = 1;
  }
}

void ecat_mon_master_flush(ecat_events_t *log, ecat_mon_master_t *m, uint64_t now_ns) {
  if (now_ns > m->period_ns) master_summaries(log, m, now_ns);
}

void ecat_mon_frames(ecat_events_t *log, ecat_mon_master_t *m, uint64_t now_ns, uint64_t tx, uint64_t rx) {
  uint64_t lost = tx >= rx ? tx - rx : 0, grew;

  if (!m->have_lost) {
    m->have_lost = 1;
    m->seen |= 2;
    m->last_lost = lost;
    return;
  }
  // a frame still on its way at a read comes back later: the difference can shrink
  grew = lost > m->last_lost ? lost - m->last_lost : 0;
  m->last_lost = lost;
  if (grew == 0) return;
  if (m->lost_grew_ns == 0 || now_ns - m->lost_grew_ns >= (uint64_t)ECAT_MON_QUIET_S * NS_PER_S) {
    ecat_events_add(log, ECAT_EV_MON_ONSET, -1, ecat_mon_code(ECAT_MON_FRAMES_LOST, 0), (uint32_t)grew);
  }
  m->lost_grew_ns = now_ns;
  m->lost_sum += (uint32_t)grew;
  m->lost_all += (uint32_t)grew;
}
