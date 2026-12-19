//
//    Unit tests of two frames a cycle (ecat_inframe.c).
//

#include <string.h>

#include "../ecat_inframe.h"
#include "fake.h"

static ecat_inframe_t T;

static void test_sm_start(void) {
  // the first entry at the sync manager's start
  CHECK_EQ((int)ecat_inframe_sm_start(12, 0, 0), 12);
  // a 16-bit entry after 3 bytes
  CHECK_EQ((int)ecat_inframe_sm_start(15, 0, 24), 12);
  // a bit entry: byte 13 bit 2, after 10 bits
  CHECK_EQ((int)ecat_inframe_sm_start(13, 2, 10), 12);
  // not on a byte, or before the domain
  CHECK_EQ((int)ecat_inframe_sm_start(13, 3, 10), -1);
  CHECK_EQ((int)ecat_inframe_sm_start(0, 0, 8), -1);
  CHECK_EQ((int)ecat_inframe_sm_start(1, 8, 0), -1);
}

static void test_copy_and_age(void) {
  uint8_t main_data[16], in_data[8];
  int i;

  ecat_inframe_init(&T);
  CHECK_EQ(ecat_inframe_add(&T, 4, 0, 3), 0);
  CHECK_EQ(ecat_inframe_add(&T, 10, 3, 2), 0);
  CHECK_EQ(ecat_inframe_add(&T, 12, 5, 0), -1);
  memset(main_data, 0xAA, sizeof(main_data));
  for (i = 0; i < 8; i++) in_data[i] = (uint8_t)(i + 1);

  // late: the main frame's inputs stay, one cycle older
  CHECK_EQ(ecat_inframe_take(&T, main_data, in_data, 0, 1), 2);
  CHECK_EQ(main_data[4], 0xAA);
  CHECK_EQ((int)T.late, 1);
  CHECK_EQ(ecat_inframe_take(&T, main_data, in_data, 0, 1), 2);
  CHECK_EQ((int)T.late_run_max, 2);

  // back: only the sync managers' bytes are copied
  CHECK_EQ(ecat_inframe_take(&T, main_data, in_data, 1, 1), 1);
  CHECK_EQ(main_data[3], 0xAA);
  CHECK_EQ(main_data[4], 1);
  CHECK_EQ(main_data[6], 3);
  CHECK_EQ(main_data[7], 0xAA);
  CHECK_EQ(main_data[9], 0xAA);
  CHECK_EQ(main_data[10], 4);
  CHECK_EQ(main_data[11], 5);
  CHECK_EQ(main_data[12], 0xAA);
  CHECK_EQ((int)T.frames, 1);
  CHECK_EQ((int)T.late_run, 0);
  CHECK_EQ((int)T.late_run_max, 2);

  // back, but SYNC0 not yet between the frames: copied, the age stays 2
  in_data[0] = 9;
  CHECK_EQ(ecat_inframe_take(&T, main_data, in_data, 1, 0), 2);
  CHECK_EQ(main_data[4], 9);
}

static void test_full(void) {
  int i;

  ecat_inframe_init(&T);
  for (i = 0; i < ECAT_INFRAME_RANGES; i++) CHECK_EQ(ecat_inframe_add(&T, (uint32_t)i, (uint32_t)i, 1), 0);
  CHECK_EQ(ecat_inframe_add(&T, 0, 0, 1), -1);
  CHECK_EQ(T.n, ECAT_INFRAME_RANGES);
}

RUN_TESTS("input frame", test_sm_start, test_copy_and_age, test_full)
