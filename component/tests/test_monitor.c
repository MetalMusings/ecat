//
//    Unit tests of the long-term monitoring (ecat_monitor_core.c).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include <string.h>

#include "../ecat_monitor_core.h"
#include "fake.h"

#define S 1000000000ull

static ecat_events_t L;

static ecat_event_t *last(int back) { return &L.ev[(L.next - 1 - back) % ECAT_EVENTS_N]; }

static void test_monitor_counters(void) {
  ecat_mon_slave_t s;
  uint8_t r[0x14];
  uint64_t t = 1000 * S;

  ecat_events_init(&L, NULL);
  ecat_mon_slave_init(&s, 3, 0, t);
  memset(r, 0, sizeof(r));
  r[0x03] = 7;                 // port 1 phy: old count
  ecat_mon_errors(&L, &s, t, r);
  CHECK_EQ((int)L.next, 0);    // the first read is the base
  r[0x03] = 9;                 // grows by 2: an onset
  ecat_mon_errors(&L, &s, t + 1 * S, r);
  CHECK_EQ((int)L.next, 1);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_ONSET);
  CHECK_EQ(last(0)->slave, 3);
  CHECK_EQ(last(0)->a, ecat_mon_code(ECAT_MON_PHY, 1));
  CHECK_EQ(last(0)->b, 2);
  r[0x03] = 10;                // grows again soon after: no new onset, counted in the sum
  ecat_mon_errors(&L, &s, t + 2 * S, r);
  CHECK_EQ((int)L.next, 1);
  r[0x03] = 12;                // quiet for a minute, then grows: a new onset
  ecat_mon_errors(&L, &s, t + 2 * S + ECAT_MON_QUIET_S * S, r);
  CHECK_EQ((int)L.next, 2);
  CHECK_EQ(last(0)->b, 2);
  r[0x10] = 1;                 // port 0 lost link, and the PDI error counter
  r[0x0D] = 3;
  ecat_mon_errors(&L, &s, t + 100 * S, r);
  CHECK_EQ((int)L.next, 4);
  CHECK_EQ(last(1)->a, ecat_mon_code(ECAT_MON_LOST, 0));
  CHECK_EQ(last(0)->a, ecat_mon_code(ECAT_MON_PDI, 0));
  CHECK_EQ(last(0)->b, 3);
  CHECK_EQ((int)s.total, 2 + 1 + 2 + 1 + 3);
  r[0x0D] = 1;                 // cleared, or the slave restarted: grew by the new value
  ecat_mon_errors(&L, &s, t + 101 * S, r);
  CHECK_EQ((int)s.total, 10);
  // not over yet: what is monitored, once (the 12 port counters, processing and PDI errors)
  ecat_mon_slave_period(&L, &s, t + 200 * S);
  CHECK_EQ((int)L.next, 5);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ(last(0)->slave, 3);
  CHECK_EQ(last(0)->a, 0x3FFF);
  CHECK_EQ(last(0)->b, 0);
  ecat_mon_slave_period(&L, &s, t + 300 * S);
  CHECK_EQ((int)L.next, 5);
  // the period's summary: one line per counter that grew, then what is monitored
  ecat_mon_slave_period(&L, &s, t + ECAT_MON_PERIOD_S * S);
  CHECK_EQ((int)L.next, 9);
  CHECK_EQ(last(3)->type, ECAT_EV_MON_SUM);
  CHECK_EQ(last(3)->a, ecat_mon_code(ECAT_MON_PHY, 1));
  CHECK_EQ(last(3)->b, 5);
  CHECK_EQ(last(2)->a, ecat_mon_code(ECAT_MON_LOST, 0));
  CHECK_EQ(last(1)->a, ecat_mon_code(ECAT_MON_PDI, 0));
  CHECK_EQ(last(1)->b, 4);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ(last(0)->b, ECAT_MON_PERIOD_S);
  // a quiet period: only what is monitored
  ecat_mon_slave_period(&L, &s, t + 2 * ECAT_MON_PERIOD_S * S);
  CHECK_EQ((int)L.next, 10);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  // the stop: the period begun, 42 s long, with what grew in it
  r[0x0D] = 2;
  ecat_mon_errors(&L, &s, t + 2 * ECAT_MON_PERIOD_S * S + 30 * S, r);
  CHECK_EQ((int)L.next, 11);       // an onset
  ecat_mon_slave_flush(&L, &s, t + 2 * ECAT_MON_PERIOD_S * S + 42 * S);
  CHECK_EQ((int)L.next, 13);
  CHECK_EQ(last(1)->type, ECAT_EV_MON_SUM);
  CHECK_EQ(last(1)->a, ecat_mon_code(ECAT_MON_PDI, 0));
  CHECK_EQ(last(1)->b, 1);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ(last(0)->b, 42);
  ecat_mon_slave_flush(&L, &s, t + 2 * ECAT_MON_PERIOD_S * S + 42 * S);   // nothing begun
  CHECK_EQ((int)L.next, 13);
}

static void test_monitor_ports(void) {
  ecat_mon_slave_t s;
  uint8_t r[0x14];
  uint64_t t = 1000 * S;

  ecat_events_init(&L, NULL);
  ecat_mon_slave_init(&s, 1, 0, t);
  memset(r, 0, sizeof(r));
  ecat_mon_errors(&L, &s, t, r);
  CHECK_EQ((int)ecat_mon_watched(&s), 0x3FFF);    // DL status not read yet: every port
  ecat_mon_ports(&s, 0x0200 | 0x0010);             // communication on port 0 (bit 9), a link on 0
  CHECK_EQ((int)ecat_mon_watched(&s), 0x3000 | 0x111);
  ecat_mon_ports(&s, 0x0800);                      // port 1 (bit 11) later: kept from then on
  ecat_mon_ports(&s, 0);
  CHECK_EQ((int)ecat_mon_watched(&s), 0x3000 | 0x333);
  r[0x04] = 1;                                     // port 2 rx grew: shown although unused
  ecat_mon_errors(&L, &s, t + S, r);
  CHECK_EQ((int)ecat_mon_watched(&s), 0x3000 | 0x337);
  ecat_mon_slave_period(&L, &s, t + 20 * S);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ((int)last(0)->a, 0x3000 | 0x337);
}

static void test_monitor_watchdogs_and_sync(void) {
  ecat_mon_slave_t s;
  uint8_t r[4] = {0, 0, 5, 1};
  uint64_t t = 1000 * S;

  ecat_events_init(&L, NULL);
  ecat_mon_slave_init(&s, 4, 0, t);
  ecat_mon_watchdogs(&L, &s, t, r, 0);
  r[2] = 9;                    // the process data watchdog grows outside OP: not counted
  ecat_mon_watchdogs(&L, &s, t + S, r, 0);
  CHECK_EQ((int)L.next, 0);
  ecat_mon_watchdogs(&L, &s, t + 2 * S, r, 1);   // in OP: the base
  r[2] = 11;
  r[3] = 2;                    // the PDI watchdog counts in any state
  ecat_mon_watchdogs(&L, &s, t + 3 * S, r, 1);
  CHECK_EQ((int)L.next, 2);
  CHECK_EQ(last(1)->a, ecat_mon_code(ECAT_MON_PD_WATCHDOG, 0));
  CHECK_EQ(last(1)->b, 2);
  CHECK_EQ(last(0)->a, ecat_mon_code(ECAT_MON_PDI_WATCHDOG, 0));
  ecat_mon_sync(&L, &s, t, ECAT_MON_SM_MISSED, 100);
  ecat_mon_sync(&L, &s, t + 10 * S, ECAT_MON_SM_MISSED, 103);
  CHECK_EQ((int)L.next, 3);
  CHECK_EQ(last(0)->a, ecat_mon_code(ECAT_MON_SM_MISSED, 0));
  CHECK_EQ(last(0)->b, 3);
}

static void test_monitor_dc(void) {
  ecat_mon_slave_t s;
  uint64_t t = 1000 * S;

  ecat_events_init(&L, NULL);
  ecat_mon_slave_init(&s, 2, 1, t);
  ecat_mon_dc(&L, &s, t - S, 0x80000000u | 5392068, 0);  // before OP: the clocks still coming together
  CHECK_EQ((int)L.next, 0);
  CHECK_EQ((int)s.dc_max_all, 0);
  ecat_mon_dc(&L, &s, t, 7, 1);
  CHECK_EQ(s.dc_diff, 7);
  ecat_mon_dc(&L, &s, t + S, 0x80000000u | 12, 1);    // bit 31: the local copy is behind
  CHECK_EQ(s.dc_diff, -12);
  CHECK_EQ((int)s.dc_max, 12);
  CHECK_EQ((int)L.next, 0);
  ecat_mon_dc(&L, &s, t + 2 * S, 0x80000000u | 5000, 1);   // beyond the limit: at once
  CHECK_EQ((int)L.next, 1);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_DC_OVER);
  CHECK_EQ((int)last(0)->a, 5000);
  ecat_mon_dc(&L, &s, t + 3 * S, 6000, 1);                 // within a minute: not again
  CHECK_EQ((int)L.next, 1);
  ecat_mon_dc(&L, &s, t + 2 * S + ECAT_MON_DC_OVER_EVERY_S * S, 3000, 1);
  CHECK_EQ((int)L.next, 2);
  ecat_mon_slave_period(&L, &s, t + ECAT_MON_PERIOD_S * S);
  CHECK_EQ((int)L.next, 4);
  CHECK_EQ(last(1)->type, ECAT_EV_MON_DC);
  CHECK_EQ((int)last(1)->a, 6000);
  CHECK_EQ((int)last(1)->b, 5);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ((int)last(0)->a, (int)ECAT_MON_WATCH_DC);     // the DC clock, read in OP
  CHECK_EQ((int)s.dc_max, 0);
  CHECK_EQ((int)s.dc_max_all, 6000);
  // a slave that is not watched for DC has no DC summary, and no DC in what is monitored
  ecat_mon_slave_init(&s, 0, 0, t);
  ecat_mon_slave_period(&L, &s, t + ECAT_MON_PERIOD_S * S);
  CHECK_EQ((int)L.next, 5);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ((int)last(0)->a, 0);
}

static void test_monitor_wc(void) {
  ecat_mon_master_t m;
  uint64_t t = 1000 * S;
  int i;

  ecat_events_init(&L, NULL);
  ecat_mon_master_init(&m, t);
  ecat_mon_master_period(&L, &m, t + 20 * S);
  CHECK_EQ((int)L.next, 1);                // nothing counted yet: monitored, nothing
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ((int)last(0)->a, 0);
  for (i = 0; i < 1000; i++) ecat_mon_wc(&m, 2);
  ecat_mon_master_period(&L, &m, t + ECAT_MON_PERIOD_S * S);
  CHECK_EQ((int)L.next, 2);                // all complete: only what is monitored
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ((int)last(0)->a, 1);
  CHECK_EQ((int)last(0)->b, ECAT_MON_PERIOD_S);
  ecat_mon_wc(&m, 0);
  ecat_mon_wc(&m, 1);
  ecat_mon_wc(&m, 1);
  ecat_mon_master_period(&L, &m, t + 2 * ECAT_MON_PERIOD_S * S);
  CHECK_EQ((int)L.next, 4);
  CHECK_EQ(last(1)->type, ECAT_EV_MON_WC);
  CHECK_EQ(last(1)->slave, -1);
  CHECK_EQ((int)last(1)->a, 1);
  CHECK_EQ((int)last(1)->b, 2);
  CHECK_EQ((int)m.wc_bad_all, 3);
  // the stop: the period begun
  ecat_mon_wc(&m, 1);
  ecat_mon_master_flush(&L, &m, t + 2 * ECAT_MON_PERIOD_S * S + 5 * S);
  CHECK_EQ((int)L.next, 6);
  CHECK_EQ(last(1)->type, ECAT_EV_MON_WC);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ((int)last(0)->b, 5);
}

static void test_monitor_frames_lost(void) {
  ecat_mon_master_t m;
  uint64_t t = 1000 * S;

  ecat_events_init(&L, NULL);
  ecat_mon_master_init(&m, t);
  ecat_mon_frames(&L, &m, t, 1000, 999);           // the base (one on its way)
  ecat_mon_frames(&L, &m, t + S, 2000, 2000);      // it came back: nothing lost
  CHECK_EQ((int)L.next, 0);
  ecat_mon_frames(&L, &m, t + 2 * S, 3000, 2997);  // three lost: an onset
  CHECK_EQ((int)L.next, 1);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_ONSET);
  CHECK_EQ(last(0)->slave, -1);
  CHECK_EQ(last(0)->a, ecat_mon_code(ECAT_MON_FRAMES_LOST, 0));
  CHECK_EQ((int)last(0)->b, 3);
  ecat_mon_frames(&L, &m, t + 3 * S, 4000, 3996);  // one more soon after: in the sum only
  CHECK_EQ((int)L.next, 1);
  CHECK_EQ((int)m.lost_all, 4);
  ecat_mon_master_period(&L, &m, t + ECAT_MON_PERIOD_S * S);
  CHECK_EQ((int)L.next, 3);
  CHECK_EQ(last(1)->type, ECAT_EV_MON_SUM);
  CHECK_EQ((int)last(1)->b, 4);
  CHECK_EQ(last(0)->type, ECAT_EV_MON_WATCH);
  CHECK_EQ((int)last(0)->a, 2);           // the lost frames, no working counter counted
}

static void test_single_miss_rule(void) {
  ecat_hold_t h;
  uint64_t s = 1000000000ull;
  memset(&h, 0, sizeof(h));
  // not held before the bus has had a complete cycle, nor outside OP
  CHECK_EQ(ecat_hold_cycle(&h, 0, 1), 0);
  CHECK_EQ(ecat_hold_cycle(&h, 2, 1), 0);
  CHECK_EQ(ecat_hold_cycle(&h, 0, 0), 0);
  CHECK_EQ(ecat_hold_cycle(&h, 2, 1), 0);
  // one alone is held; the second in a row is not
  CHECK_EQ(ecat_hold_cycle(&h, 0, 1), 1);
  CHECK_EQ(ecat_hold_cycle(&h, 1, 1), 0);
  CHECK_EQ(ecat_hold_cycle(&h, 2, 1), 0);
  CHECK_EQ(ecat_hold_cycle(&h, 1, 1), 1);
  CHECK_EQ((int)h.held_all, 2);
  // the first message at once with both, then at most one a minute
  CHECK_EQ((int)ecat_hold_report(&h, 10 * s), 2);
  CHECK_EQ((int)ecat_hold_report(&h, 11 * s), 0);
  ecat_hold_cycle(&h, 2, 1);
  ecat_hold_cycle(&h, 0, 1);
  CHECK_EQ((int)ecat_hold_report(&h, 69 * s), 0);
  CHECK_EQ((int)ecat_hold_report(&h, 70 * s), 1);
  CHECK_EQ((int)ecat_hold_report(&h, 200 * s), 0);  // nothing new
  CHECK_EQ((int)h.held_all, 3);
}

static void test_ready(void) {
  ecat_ready_t r;
  memset(&r, 0, sizeof(r));
  // the start: not ready, and nothing reported, until everything is there
  CHECK_EQ(ecat_ready_cycle(&r, 0, 0, 0, 0), 0);
  CHECK_EQ(r.cause, ECAT_READY_LINK);
  CHECK_EQ(ecat_ready_cycle(&r, 1, 0, 0, 0), 0);
  CHECK_EQ(r.cause, ECAT_READY_NOT_OP);
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 0, 0), 0);    // in OP, the working counter not yet complete
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 1, 0), 0);
  CHECK_EQ(r.cause, ECAT_READY_BUS_LOST);
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 2, 0), 0);
  CHECK(r.ready);
  // a single cycle without valid process data is held: still ready
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 0, 0), 0);
  CHECK(r.ready);
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 2, 0), 0);
  // two in a row: bus loss, reported once
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 1, 0), 0);
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 0, 0), 1);
  CHECK_EQ(r.cause, ECAT_READY_BUS_LOST);
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 0, 0), 0);
  CHECK(!r.ready);
  // back by itself (motion keeps the machine off until it is switched on again)
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 2, 0), 0);
  CHECK(r.ready);
  // a slave out of OP, DC, the link: each its own cause, the link first
  CHECK_EQ(ecat_ready_cycle(&r, 1, 0, 2, 0), 1);
  CHECK_EQ(r.cause, ECAT_READY_NOT_OP);
  ecat_ready_cycle(&r, 1, 1, 2, 0);
  CHECK_EQ(ecat_ready_cycle(&r, 1, 1, 2, 1), 1);
  CHECK_EQ(r.cause, ECAT_READY_DC);
  ecat_ready_cycle(&r, 1, 1, 2, 0);
  CHECK_EQ(ecat_ready_cycle(&r, 0, 0, 0, 1), 1);
  CHECK_EQ(r.cause, ECAT_READY_LINK);
}

static void test_warnings(void) {
  ecat_warn_t w;
  uint64_t s = 1000000000ull;
  uint32_t now[3] = {5, 7, 0}, base[3] = {5, 7, 0};
  int others = -1;
  memset(&w, 0, sizeof(w));
  // the first call takes the counter as it is: what came before is not told
  CHECK_EQ((int)ecat_warn_due(&w, 40, 1 * s, 1), 0);
  CHECK_EQ((int)ecat_warn_due(&w, 40, 2 * s, 1), 0);
  // the first growth at once, then at most once a minute with all since the last message
  CHECK_EQ((int)ecat_warn_due(&w, 43, 3 * s, 1), 3);
  CHECK_EQ((int)ecat_warn_due(&w, 44, 4 * s, 1), 0);
  CHECK_EQ((int)ecat_warn_due(&w, 46, 62 * s, 1), 0);
  CHECK_EQ((int)ecat_warn_due(&w, 46, 63 * s, 1), 3);
  // not ready: the growth is not kept for later
  CHECK_EQ((int)ecat_warn_due(&w, 90, 200 * s, 0), 0);
  CHECK_EQ((int)ecat_warn_due(&w, 90, 201 * s, 1), 0);
  CHECK_EQ((int)ecat_warn_due(&w, 91, 202 * s, 1), 1);
  // a counter that went back (reloaded) is taken anew
  CHECK_EQ((int)ecat_warn_due(&w, 2, 300 * s, 1), 0);
  CHECK_EQ((int)ecat_warn_due(&w, 4, 301 * s, 1), 2);
  // the slave that grew most is named, with how many more grew
  CHECK_EQ(ecat_warn_pick(now, base, 3, &others), -1);
  CHECK_EQ(others, 0);
  now[0] = 6;
  now[2] = 9;
  CHECK_EQ(ecat_warn_pick(now, base, 3, &others), 2);
  CHECK_EQ(others, 1);
  CHECK_EQ((int)base[0], 6);
  CHECK_EQ((int)base[2], 9);
  now[0] = 10;
  CHECK_EQ(ecat_warn_pick(now, base, 3, &others), 0);
  CHECK_EQ(others, 0);
  // a tie: the first
  now[0] = 13;
  now[1] = 10;
  CHECK_EQ(ecat_warn_pick(now, base, 3, &others), 0);
  CHECK_EQ(others, 1);
}

RUN_TESTS("monitor", test_warnings, test_ready, test_single_miss_rule, test_monitor_counters, test_monitor_ports, test_monitor_watchdogs_and_sync, test_monitor_dc, test_monitor_wc,
          test_monitor_frames_lost)
