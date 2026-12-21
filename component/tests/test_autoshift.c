//
//    Unit tests of the automatic SYNC0 shift (lcec_autoshift.c).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include "../lcec_autoshift.h"
#include "fake.h"

/// Runs n cycles with send offsets cycling through the given values; returns
/// how many of them chose a new shift.
static int feed(lcec_autoshift_t *a, int ready, const int32_t *offsets, int count, int n) {
  int i, changes = 0;
  for (i = 0; i < n; i++) changes += lcec_autoshift_update(a, ready, offsets[i % count]);
  return changes;
}

/// Measured for the full time with send offsets lo..hi.
static void measure(lcec_autoshift_t *a, uint32_t period, int32_t lo, int32_t hi) {
  int32_t offs[] = {hi, (lo + hi) / 2, lo};  // the first is not the smallest
  feed(a, 1, offs, 3, (int)(LCEC_AUTOSHIFT_MEASURE_NS / period) + 1);
  (void)period;
}

static void test_autoshift_waits_for_the_bus(void) {
  lcec_autoshift_t a;
  int32_t offs[] = {60000};

  lcec_autoshift_init(&a, 1000000, 500000);
  CHECK_EQ(feed(&a, 0, offs, 1, 10000), 0);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_WAIT);
  CHECK_EQ((int)a.shift, 500000);
  // ready: measures 2 s, then chooses once
  CHECK_EQ(feed(&a, 1, offs, 1, 1999), 0);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_MEASURE);
  CHECK_EQ(feed(&a, 1, offs, 1, 1), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ(feed(&a, 1, offs, 1, 10000), 0);

}

static void test_autoshift_two_cycles_in_the_middle(void) {
  lcec_autoshift_t a;

  // 1 ms, frames 50..80 us: window 130 us .. 1000 + 50 - 50 us
  lcec_autoshift_init(&a, 1000000, 500000);
  measure(&a, 1000000, 50000, 80000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.send_min, 50000);
  CHECK_EQ((int)a.send_max, 80000);
  CHECK_EQ((int)a.shift, 565000);
  CHECK_EQ(a.fits, 1);

  // 500 us, frames 40..60 us: 110 .. 490 us (the first is not the largest)
  lcec_autoshift_init(&a, 500000, 250000);
  {
    int32_t offs[] = {40000, 50000, 60000};
    feed(&a, 1, offs, 3, 4001);
  }
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.shift, 300000);

}

static void test_autoshift_wraps_into_the_period(void) {
  lcec_autoshift_t a;

  // late frames, 300..320 us of 500: two cycles at 370 .. 750 us, the
  // middle 560 us is 60 us into the next period
  lcec_autoshift_init(&a, 500000, 250000);
  measure(&a, 500000, 300000, 320000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.pos, 560000);
  CHECK_EQ((int)a.shift, 60000);

}

static void test_autoshift_three_cycles_when_two_do_not_fit(void) {
  lcec_autoshift_t a;

  // 250 us with a slow input: two cycles need 210 .. 200 us (empty),
  // three fit at -40 .. 0 us: the middle, -20 us, is 230 us
  lcec_autoshift_init(&a, 250000, 125000);
  a.margin = 50000;  // these windows are worked out for 50 us
  a.input_margin = 100000;
  measure(&a, 250000, 50000, 160000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_THREE);
  CHECK_EQ(a.fits, 1);
  CHECK_EQ((int)a.pos, -20000);
  CHECK_EQ((int)a.shift, 230000);

  // just within the window for two
  lcec_autoshift_init(&a, 250000, 125000);
  a.margin = 50000;  // these windows are worked out for 50 us
  a.input_margin = 100000;
  measure(&a, 250000, 50000, 150000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.shift, 200000);

}

static void test_autoshift_nothing_fits(void) {
  lcec_autoshift_t a;
  int32_t far[] = {0, 249000};

  // frames all over the period: three cycles as well as can be, and no
  // more changes, as nothing would be better
  lcec_autoshift_init(&a, 250000, 125000);
  measure(&a, 250000, 20000, 230000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_THREE);
  CHECK_EQ(a.fits, 0);
  CHECK_EQ(feed(&a, 1, far, 2, 100), 0);

}

static void test_autoshift_follows_later_frames(void) {
  lcec_autoshift_t a;
  int32_t a_bit_later[] = {300000};
  int32_t much_later[] = {560000};
  int32_t early[] = {10000};

  lcec_autoshift_init(&a, 1000000, 500000);
  measure(&a, 1000000, 50000, 80000);
  CHECK_EQ((int)a.shift, 565000);
  // later frames that keep half the margin: no change
  CHECK_EQ(feed(&a, 1, a_bit_later, 1, 10), 0);
  CHECK_EQ((int)a.send_max, 300000);
  CHECK_EQ((int)a.shift, 565000);
  // one too close to SYNC0: a new choice, once
  CHECK_EQ(feed(&a, 1, much_later, 1, 10), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  // 610 .. 1000 us
  CHECK_EQ((int)a.shift, 805000);
  // an early frame that leaves the inputs too little time
  CHECK_EQ(feed(&a, 1, early, 1, 10), 0);  // 805 <= 1000 + 10 - 50 + 25
  CHECK_EQ((int)a.send_min, 10000);

}

static void test_autoshift_input_side(void) {
  lcec_autoshift_t a;
  int32_t early[] = {0};

  // frames 400..420 us: 470 .. 1350 us, SYNC0 at 910 us
  lcec_autoshift_init(&a, 1000000, 500000);
  measure(&a, 1000000, 400000, 420000);
  CHECK_EQ((int)a.shift, 910000);
  a.input_margin = 200000;
  // frames at 0 us leave the inputs 90 us, they need 200: 910 > 1000 + 0
  // - 200 + 100, a new choice once they repeat
  CHECK_EQ(feed(&a, 1, early, 1, LCEC_AUTOSHIFT_OUTLIERS), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  // 470 .. 800 us
  CHECK_EQ((int)a.shift, 635000);

}

static void test_autoshift_two_to_three(void) {
  lcec_autoshift_t a;
  int32_t late[] = {160000};

  // 250 us with a slow input: two cycles at 150 .. 200 us
  lcec_autoshift_init(&a, 250000, 125000);
  a.margin = 50000;  // these windows are worked out for 50 us
  a.input_margin = 100000;
  measure(&a, 250000, 50000, 100000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.shift, 175000);
  // the frames now spread 50..160 us: two cycles no longer fit, three at
  // -40 .. 0 us
  CHECK_EQ(feed(&a, 1, late, 1, LCEC_AUTOSHIFT_OUTLIERS), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_THREE);
  CHECK_EQ(a.fits, 1);
  CHECK_EQ((int)a.shift, 230000);

}

static void test_autoshift_keeps_half_the_margins(void) {
  lcec_autoshift_t a;
  int32_t later[] = {530000};
  int32_t too_late[] = {545000};
  int32_t early[] = {0};
  int32_t three_late[] = {185000};
  int32_t three_early[] = {25000};

  // two cycles at 565 us; a frame at 530 us leaves 35 us, more than half
  // the margin: kept, so that SYNC0 does not wander with every new frame
  lcec_autoshift_init(&a, 1000000, 500000);
  measure(&a, 1000000, 50000, 80000);
  CHECK_EQ(feed(&a, 1, later, 1, 1), 0);
  CHECK_EQ((int)a.shift, 565000);
  CHECK_EQ(feed(&a, 1, too_late, 1, LCEC_AUTOSHIFT_OUTLIERS), 1);  // 20 us left

  // the input side: SYNC0 at 910 us, inputs need 100 us; a frame at 0 us
  // leaves them 90 us, more than half: kept
  lcec_autoshift_init(&a, 1000000, 500000);
  measure(&a, 1000000, 400000, 420000);
  a.margin = 50000;  // these windows are worked out for 50 us
  a.input_margin = 100000;
  CHECK_EQ(feed(&a, 1, early, 1, 1), 0);
  CHECK_EQ((int)a.shift, 910000);

  // three cycles at -20 us (-40 .. 0 us): frames at 185 and 25 us leave
  // SYNC0 inside the window widened by half the margin
  lcec_autoshift_init(&a, 250000, 125000);
  a.margin = 50000;  // these windows are worked out for 50 us
  a.input_margin = 100000;
  measure(&a, 250000, 50000, 160000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_THREE);
  CHECK_EQ(feed(&a, 1, three_late, 1, 1), 0);
  CHECK_EQ(feed(&a, 1, three_early, 1, 1), 0);
  CHECK_EQ((int)a.shift, 230000);

}

static void test_autoshift_margins_follow_a_short_period(void) {
  lcec_autoshift_t a;
  int32_t offs[] = {8000, 30000, 51000};

  CHECK_EQ((int)lcec_autoshift_default_margin(1000000), 50000);
  CHECK_EQ((int)lcec_autoshift_default_margin(300000), 50000);  // as it was from here up
  CHECK_EQ((int)lcec_autoshift_default_margin(250000), 41666);
  CHECK_EQ((int)lcec_autoshift_default_margin(125000), 20833);
  CHECK_EQ((int)lcec_autoshift_default_margin(100000), 16666);
  lcec_autoshift_init(&a, 125000, 70000);
  CHECK_EQ((int)a.margin, 20833);
  CHECK_EQ((int)a.input_margin, 20833);
  lcec_autoshift_init(&a, 1000000, 500000);
  CHECK_EQ((int)a.margin, 50000);
  // 125 us, frames 8..51 us (a spread of 43 us, as seen at 06:37 on the plasma bus):
  // two cycles fit with the margins of 20.8 us ...
  lcec_autoshift_init(&a, 125000, 70000);
  feed(&a, 1, offs, 3, (int)(LCEC_AUTOSHIFT_MEASURE_NS / 125000) + 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ(a.fits, 1);
  CHECK_EQ((int)a.shift, 92000);  // the middle of 71.8 .. 112.2 us (the shift the plasma bus got at 06:37)
  // ... and did not with the old 50 us margins
  lcec_autoshift_init(&a, 125000, 70000);
  a.margin = a.input_margin = 50000;
  feed(&a, 1, offs, 3, (int)(LCEC_AUTOSHIFT_MEASURE_NS / 125000) + 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_THREE);
}

static void test_autoshift_a_single_late_frame(void) {
  lcec_autoshift_t a;
  int32_t late[] = {100000};
  int32_t usual[] = {50000};
  int cycles_10s = (int)(LCEC_AUTOSHIFT_OUTLIER_NS / 125000);

  // 125 us, frames 8..51 us: two cycles at 92 us (as test_autoshift_margins_follow_a_short_period, test_autoshift_a_single_late_frame, test_autoshift_one_cycle_between_the_frames, test_autoshift_one_cycle_does_not_fit, test_autoshift_measured_margins)
  lcec_autoshift_init(&a, 125000, 70000);
  measure(&a, 125000, 8000, 51000);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.shift, 92000);
  // one frame at 100 us (a servo cycle that ran long once): no new choice,
  // and what was measured stays as it was
  CHECK_EQ(feed(&a, 1, late, 1, 1), 0);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.shift, 92000);
  CHECK_EQ((int)a.send_max, 51000);
  CHECK_EQ((int)a.ignored, 1);
  // another 10 s later: they did not repeat within the time, still no choice
  CHECK_EQ(feed(&a, 1, usual, 1, cycles_10s + 1), 0);
  CHECK_EQ(feed(&a, 1, late, 1, 1), 0);
  CHECK_EQ(feed(&a, 1, usual, 1, cycles_10s + 1), 0);
  CHECK_EQ(feed(&a, 1, late, 1, 1), 0);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.ignored, 3);
  // three within 10 s: they repeat, a new choice (three cycles: 8..100 us does not fit two)
  CHECK_EQ(feed(&a, 1, usual, 1, cycles_10s / 2), 0);
  CHECK_EQ(feed(&a, 1, late, 1, 1), 0);
  CHECK_EQ(feed(&a, 1, usual, 1, cycles_10s / 4), 0);
  CHECK_EQ(feed(&a, 1, late, 1, 1), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_THREE);
  CHECK_EQ((int)a.send_max, 100000);
  CHECK_EQ(a.outliers, 0);
}

/// Two frames a cycle: write frames at send, input frames at read, n cycles.
static int feed_read(lcec_autoshift_t *a, const int32_t *send, const int32_t *read, int count, int n) {
  int i, changes = 0;
  for (i = 0; i < n; i++) changes += lcec_autoshift_update_read(a, 1, send[i % count], read[i % count]);
  return changes;
}

static void test_autoshift_one_cycle_between_the_frames(void) {
  lcec_autoshift_t a;
  int32_t send[] = {60000, 50000, 40000}, read[] = {6000, 4000, 2000};

  // 500 us: writes 40..60 us, reads 2..6 us: SYNC0 in 110 .. 500 + 2 - 50 us
  lcec_autoshift_init(&a, 500000, 250000);
  a.one = 1;
  CHECK_EQ(feed_read(&a, send, read, 3, 4001), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_ONE);
  CHECK_EQ((int)a.shift, 281000);
  CHECK_EQ(lcec_autoshift_cycles(a.state), 1);
  // a later input frame (a thread that woke late) is further from SYNC0: nothing
  {
    int32_t s1[] = {50000}, r1[] = {90000};
    CHECK_EQ(feed_read(&a, s1, r1, 1, 10), 0);
    CHECK_EQ((int)a.read_min, 2000);
  }
  // an earlier one within half the margin: taken, kept
  {
    int32_t s1[] = {50000}, r1[] = {-20000};
    CHECK_EQ(feed_read(&a, s1, r1, 1, 1), 0);
    CHECK_EQ((int)a.read_min, -20000);
    CHECK_EQ(a.state, LCEC_AUTOSHIFT_ONE);
  }
  // much earlier ones, repeated: a new choice
  {
    int32_t s1[] = {50000}, r1[] = {-250000};
    CHECK_EQ(feed_read(&a, s1, r1, 1, LCEC_AUTOSHIFT_OUTLIERS - 1), 0);
    CHECK_EQ(feed_read(&a, s1, r1, 1, 1), 1);
    CHECK_EQ((int)a.read_min, -250000);
    // 110 .. 500 - 250 - 50 us
    CHECK_EQ(a.state, LCEC_AUTOSHIFT_ONE);
    CHECK_EQ((int)a.shift, 155000);
  }

  // without two frames a cycle the input frame is not looked at
  lcec_autoshift_init(&a, 500000, 250000);
  feed_read(&a, send, read, 3, 4001);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.shift, 300000);
  CHECK_EQ(lcec_autoshift_cycles(a.state), 2);
}

static void test_autoshift_one_cycle_does_not_fit(void) {
  lcec_autoshift_t a;
  int32_t send[] = {180000, 170000}, read[] = {5000, 5000};

  // 250 us, margins 41.666 us: one cycle 221.7 .. 213.3 us is empty, two
  // cycles 221.7 .. 250 + 170 - 41.7 us is not
  lcec_autoshift_init(&a, 250000, 125000);
  a.one = 1;
  feed_read(&a, send, read, 2, 8001);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ(lcec_autoshift_cycles(a.state), 2);
  // no input frame came back at all: as two
  lcec_autoshift_init(&a, 500000, 250000);
  a.one = 1;
  {
    int32_t s1[] = {50000}, r1[] = {LCEC_AUTOSHIFT_NO_READ};
    feed_read(&a, s1, r1, 1, 4001);
  }
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  // an input frame comes later and one cycle would fit: not chosen for the same margins
  {
    int32_t s1[] = {50000}, r1[] = {2000};
    CHECK_EQ(feed_read(&a, s1, r1, 1, 1), 0);
    CHECK_EQ(lcec_autoshift_margins(&a, a.margin, a.input_margin), 0);
    CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  }
  CHECK_EQ(lcec_autoshift_cycles(LCEC_AUTOSHIFT_MEASURE), 0);
  CHECK_EQ(lcec_autoshift_cycles(LCEC_AUTOSHIFT_THREE), 3);
}

static void test_autoshift_measured_margins(void) {
  lcec_autoshift_t a;
  int32_t send[] = {180000, 170000}, read[] = {5000, 5000};

  // before the first choice: only taken
  lcec_autoshift_init(&a, 250000, 125000);
  a.one = 1;
  CHECK_EQ(lcec_autoshift_margins(&a, 20000, 20000), 0);
  CHECK_EQ((int)a.margin, 20000);
  // 250 us, default margins: one cycle does not fit, two do (221.7 .. 378.3 us)
  lcec_autoshift_init(&a, 250000, 125000);
  a.one = 1;
  feed_read(&a, send, read, 2, 8001);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.pos, 300000);
  // the same margins: nothing
  CHECK_EQ(lcec_autoshift_margins(&a, a.margin, a.input_margin), 0);
  // larger, the place still inside (230 .. 370 us): SYNC0 stays
  CHECK_EQ(lcec_autoshift_margins(&a, 50000, 50000), 0);
  CHECK_EQ((int)a.pos, 300000);
  // a large output margin puts it outside (320 .. 400 us): a new choice
  CHECK_EQ(lcec_autoshift_margins(&a, 140000, 20000), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_TWO);
  CHECK_EQ((int)a.pos, 360000);
  // the slaves need little (10 us): one cycle fits, 190 .. 245 us
  CHECK_EQ(lcec_autoshift_margins(&a, 10000, 10000), 1);
  CHECK_EQ(a.state, LCEC_AUTOSHIFT_ONE);
  CHECK_EQ((int)a.shift, 217500);
  // smaller still: one cycle stays where it is
  CHECK_EQ(lcec_autoshift_margins(&a, 8000, 8000), 0);
  CHECK_EQ((int)a.shift, 217500);
}

static void test_sync0_lead(void) {
  const int64_t p = 250000;
  const uint64_t a = 1000000000000ull;   // a SYNC0
  // a frame 40 us before a SYNC0, after the anchor and before it
  CHECK_EQ(lcec_sync0_lead(a, a + 10 * p - 40000, p), 40000);
  CHECK_EQ(lcec_sync0_lead(a, a - 3 * p - 40000, p), 40000);
  // just after a SYNC0: negative
  CHECK_EQ(lcec_sync0_lead(a, a + 2 * p + 5000, p), -5000);
  CHECK_EQ(lcec_sync0_lead(a, a - p + 5000, p), -5000);
  // at SYNC0, and the half period either way
  CHECK_EQ(lcec_sync0_lead(a, a + 7 * p, p), 0);
  CHECK_EQ(lcec_sync0_lead(a, a + p / 2, p), 125000);
  CHECK_EQ(lcec_sync0_lead(a, a + p / 2 - 1, p), -124999);
  CHECK_EQ(lcec_sync0_lead(a, a - p / 2 + 1, p), 124999);
  CHECK_EQ(lcec_sync0_lead(a, a + 5, 0), 0);
}

RUN_TESTS("autoshift", test_sync0_lead, test_autoshift_waits_for_the_bus, test_autoshift_two_cycles_in_the_middle, test_autoshift_wraps_into_the_period, test_autoshift_three_cycles_when_two_do_not_fit, test_autoshift_nothing_fits, test_autoshift_follows_later_frames, test_autoshift_input_side, test_autoshift_two_to_three, test_autoshift_keeps_half_the_margins, test_autoshift_margins_follow_a_short_period, test_autoshift_a_single_late_frame, test_autoshift_one_cycle_between_the_frames, test_autoshift_one_cycle_does_not_fit, test_autoshift_measured_margins)
