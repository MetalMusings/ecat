// Tests of ecat_slavetime.c: a slave's timing around SYNC0 from its ESC's
// latched sync manager event times.

#include <string.h>

#include "../ecat_slavetime.h"
#include "fake.h"

static const int64_t P = 250000;

// 0x09F0..0x09FF for events at these DC times (local = DC - offset)
static void events(uint8_t *ev, uint32_t offset, uint64_t frame, uint64_t start, uint64_t done) {
  uint32_t v[4];
  int i, k;
  v[0] = frame ? (uint32_t)frame - offset : 0;
  v[1] = 0;
  v[2] = (uint32_t)start - offset;
  v[3] = (uint32_t)done - offset;
  for (i = 0; i < 4; i++)
    for (k = 0; k < 4; k++) ev[4 * i + k] = (uint8_t)(v[i] >> (8 * k));
}

static void test_inputs(void) {
  ecat_slavetime_t t;
  uint8_t ev[16];
  const uint64_t anchor = 5000000000000ull;  // a SYNC0
  const uint32_t off = 0x9a000123u;
  uint64_t sync0 = anchor + 1000 * P;
  int i, r = 0;

  ecat_slavetime_init(&t);
  CHECK_EQ(t.in_time, -1);
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += 7 * P) {
    uint64_t done = sync0 + 39000 + (i == 5 ? 150 : 0);
    events(ev, off, 0, done - 2500, done);
    r = ecat_slavetime_sample(&t, ECAT_ST_IN, ev, off, sync0 + P, anchor, P);
    if (i < ECAT_ST_SAMPLES - 1) CHECK_EQ(r, 1);
  }
  CHECK_EQ(r, 2);
  CHECK_EQ(t.in_time, 39150);
  CHECK_EQ(t.out_time, -1);
  // a later round that needs less keeps the most seen
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += 3 * P) {
    events(ev, off, 0, sync0 + 30000, sync0 + 32000);
    ecat_slavetime_sample(&t, ECAT_ST_IN, ev, off, sync0 + P / 2, anchor, P);
  }
  CHECK_EQ(t.in_time, 39150);
  // inputs written before SYNC0 are ready by it
  ecat_slavetime_init(&t);
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += P) {
    events(ev, off, 0, sync0 - 12000, sync0 - 10000);
    r = ecat_slavetime_sample(&t, ECAT_ST_IN, ev, off, sync0, anchor, P);
  }
  CHECK_EQ(r, 2);
  CHECK_EQ(t.in_time, 0);
  // read back before the DC time the master has of the frame (the event after it)
  ecat_slavetime_init(&t);
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += P) {
    events(ev, off, 0, sync0 + 30000, sync0 + 31000);
    r = ecat_slavetime_sample(&t, ECAT_ST_IN, ev, off, sync0 + 20000, anchor, P);
  }
  CHECK_EQ(r, 2);
  CHECK_EQ(t.in_time, 31000);
}

static void test_no_new_event(void) {
  ecat_slavetime_t t;
  uint8_t ev[16];
  const uint64_t anchor = 1000000000ull;
  uint64_t sync0 = anchor + 40 * P;
  int i;

  ecat_slavetime_init(&t);
  events(ev, 0, 0, sync0 + 1000, sync0 + 3000);
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0 + P, anchor, P), 1);
  // the same event again: not this cycle's
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0 + 2 * P, anchor, P), 0);
  // an old one
  events(ev, 0, 0, sync0 + 2000, sync0 + 4000);
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0 + 4000 + ECAT_ST_FRESH_NS + 1, anchor, P), 0);
  // zero: the ESC latches nothing; ECAT_ST_MISSES in a row: not measurable
  memset(ev, 0, sizeof(ev));
  for (i = 3; i < ECAT_ST_MISSES; i++) {  // two misses above
    CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0, anchor, P), 0);
    CHECK(!t.unmeasurable);
  }
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0, anchor, P), 0);
  CHECK(t.unmeasurable);
  // a good one in between starts the count again
  ecat_slavetime_init(&t);
  for (i = 0; i < ECAT_ST_MISSES - 1; i++) ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0, anchor, P);
  events(ev, 0, 0, sync0 + 1000, sync0 + 3000);
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0 + P, anchor, P), 1);
  memset(ev, 0, sizeof(ev));
  ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0, anchor, P);
  CHECK(!t.unmeasurable);
  // the side asked for no period
  events(ev, 0, 0, sync0 + 5000, sync0 + 7000);
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_IN, ev, 0, sync0 + P, anchor, 0), 0);
}

static void test_outputs_taken_when_the_frame_comes(void) {
  ecat_slavetime_t t;
  uint8_t ev[16];
  const uint64_t anchor = 7000000000000ull;
  const uint32_t off = 0xfffff000u;  // local times wrap
  uint64_t sync0 = anchor + 77 * P;
  int i, r = 0;

  ecat_slavetime_init(&t);
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += 5 * P) {
    // the frame 60..106 us before SYNC0; read from 17.1 us after it (once
    // 37 us), done 35..45 us after it (as an ECT60)
    uint64_t frame = sync0 - 60000 - (uint64_t)(i * 3100);
    uint64_t start = frame + (i == 9 ? 37000 : 17100);
    events(ev, off, frame, start, frame + (i == 4 ? 45000 : i == 9 ? 39000 : 35000 + (uint64_t)(i * 100)));
    r = ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, off, sync0 + 2 * P, anchor, P);
  }
  CHECK_EQ(r, 2);
  CHECK(!t.out_by_sync0);
  CHECK_EQ(t.out_time, 45000);
  CHECK_EQ(t.in_time, -1);
  // a reading with its PDI change before its start, or no frame event: not counted
  events(ev, off, sync0 - 50000, sync0 - 30000, sync0 - 40000);
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, off, sync0, anchor, P), 0);
  events(ev, off, 0, sync0 - 30000, sync0 - 28000);
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, off, sync0, anchor, P), 0);
  // read between the frame and its read: the PDI events are the last cycle's; not counted, not a miss
  t.misses = 0;
  events(ev, off, sync0 - 60000, sync0 - 60000 - P + 17000, sync0 - 60000 - P + 40000);
  CHECK_EQ(ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, off, sync0, anchor, P), 0);
  CHECK_EQ(t.misses, 0);
  CHECK_EQ(t.side[ECAT_ST_OUT].n, 0);
}

static void test_outputs_taken_at_sync0(void) {
  ecat_slavetime_t t;
  uint8_t ev[16];
  const uint64_t anchor = 9000000000ull;
  uint64_t sync0 = anchor + 3 * P;
  int i, r = 0;

  // every read begins after SYNC0, whenever the frame came: only before SYNC0
  ecat_slavetime_init(&t);
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += P) {
    uint64_t frame = sync0 - 30000 - (uint64_t)(i * 4000);
    events(ev, 0, frame, sync0 + 4000, sync0 + 6000);
    r = ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, 0, sync0 + P / 4, anchor, P);
  }
  CHECK_EQ(r, 2);
  CHECK(t.out_by_sync0);
  CHECK_EQ(t.out_time, 0);
  // one read began before SYNC0: as the frame comes, all of the read before SYNC0
  ecat_slavetime_init(&t);
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += P) {
    uint64_t frame = sync0 - 30000;
    uint64_t start = i == 6 ? sync0 - 1000 : sync0 + 4000;
    events(ev, 0, frame, start, start + 2000);
    ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, 0, sync0 + P / 4, anchor, P);
  }
  CHECK(!t.out_by_sync0);
  CHECK_EQ(t.out_time, 36000);
  // a later round that needs nothing keeps the most seen
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += P) {
    events(ev, 0, sync0 - 30000, sync0 + 4000, sync0 + 6000);
    ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, 0, sync0 + P / 4, anchor, P);
  }
  CHECK(t.out_by_sync0);
  CHECK_EQ(t.out_time, 36000);
  // reads that begin at SYNC0 itself: taken at SYNC0
  ecat_slavetime_init(&t);
  for (i = 0; i < ECAT_ST_SAMPLES; i++, sync0 += P) {
    events(ev, 0, sync0 - 30000, sync0, sync0 + 2000);
    ecat_slavetime_sample(&t, ECAT_ST_OUT, ev, 0, sync0 + P / 4, anchor, P);
  }
  CHECK(t.out_by_sync0);
  CHECK_EQ(t.out_time, 0);
}

static void test_margin(void) {
  CHECK_EQ((int)ecat_slavetime_margin(39000), 39000 + 3900 + 5000);
  CHECK_EQ((int)ecat_slavetime_margin(0), 5000);
  CHECK_EQ(ecat_slavetime_latch_bits(ECAT_ST_IN), 0x80);
  CHECK_EQ(ecat_slavetime_latch_bits(ECAT_ST_OUT), 0xC0);
}

RUN_TESTS("slavetime", test_inputs, test_no_new_event, test_outputs_taken_when_the_frame_comes,
          test_outputs_taken_at_sync0, test_margin)
