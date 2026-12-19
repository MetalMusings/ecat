//
//    Unit tests of the frame probe's logic (ecat_frameprobe.c, branch two-frames).
//

#include <string.h>

#include "../ecat_frameprobe.h"
#include "fake.h"

static ecat_fprobe_shm_t P;

#define DISABLED 0x0250   // switch on disabled
#define ON 0x0233         // switched on
#define ENABLED 0x0237    // operation enabled

static void test_frames(void) {
  ecat_fprobe_init(&P, 500000);
  ecat_fprobe_frame(&P, 1, 42000, 3000);
  ecat_fprobe_frame(&P, 1, 61000, 2000);
  ecat_fprobe_frame(&P, 0, 125000, 4000);
  CHECK_EQ((int)P.frames, 2);
  CHECK_EQ((int)P.timeouts, 1);
  CHECK_EQ((int)P.delta_min, 42000);
  CHECK_EQ((int)P.delta_max, 61000);
  CHECK_EQ((int)P.delta_sum, 103000);
  CHECK_EQ((int)P.hist[8], 1);
  CHECK_EQ((int)P.hist[12], 1);
  CHECK_EQ((int)P.start_min, 2000);
  CHECK_EQ((int)P.start_max, 4000);
  ecat_fprobe_frame(&P, 1, 900000, 0);
  CHECK_EQ((int)P.hist[ECAT_FPROBE_BINS], 1);     // beyond the last bin
}

/// One servo cycle as lcec_main.c runs it: the read (cycle, the probe's echo,
/// the normal frame's echo), then the write (the command). probe/main: what
/// the frames show: the mode commanded that many cycles back (cmds[]).
static int8_t cmds[64];
static int cyc;

static int8_t one_cycle(ecat_fprobe_drive_t *d, int probe_after, int main_after, uint16_t status) {
  int8_t m;

  ecat_fprobe_cycle(d);
  ecat_fprobe_seen(d, ECAT_FPROBE_PROBE, cyc >= probe_after ? cmds[(cyc - probe_after) % 64] : 8);
  ecat_fprobe_seen(d, ECAT_FPROBE_MAIN, cyc >= main_after ? cmds[(cyc - main_after) % 64] : 8);
  m = ecat_fprobe_command(d, 8, status, status == DISABLED ? 0x0006 : 0x000F, 1);
  cmds[cyc % 64] = m ? m : 8;
  cyc++;
  return m;
}

static void test_echo_cycles(void) {
  ecat_fprobe_drive_t *d;
  int i, switches = 0;
  int8_t last = 0, m;

  ecat_fprobe_init(&P, 500000);
  d = ecat_fprobe_add(&P, 1, 1);
  CHECK_EQ(d->position, 1);
  memset(cmds, 8, sizeof(cmds));
  cyc = 0;
  // the probe shows a command one cycle later, the normal frame two
  for (i = 0; i < 4 * (ECAT_FPROBE_EVERY + ECAT_FPROBE_HOLD) + 10; i++) {
    m = one_cycle(d, 1, 2, DISABLED);
    if (m != last) switches++;
    last = m;
  }
  CHECK_EQ(switches, 8);
  CHECK_EQ((int)d->toggled, 8);
  CHECK_EQ((int)d->echo[ECAT_FPROBE_PROBE][1], 8);
  CHECK_EQ((int)d->echo[ECAT_FPROBE_MAIN][2], 8);
  CHECK_EQ((int)d->echo[ECAT_FPROBE_PROBE][2], 0);
}

static void test_a_drive_that_does_not_follow(void) {
  ecat_fprobe_drive_t *d;
  int i;

  ecat_fprobe_init(&P, 500000);
  d = ecat_fprobe_add(&P, 0, 1);
  memset(cmds, 8, sizeof(cmds));
  cyc = 0;
  // the display never changes: counted as later or never, and the switch waits for it
  for (i = 0; i < ECAT_FPROBE_EVERY + 20; i++) one_cycle(d, 1000, 1000, DISABLED);
  CHECK_EQ((int)d->toggled, 1);
  CHECK_EQ((int)d->echo[ECAT_FPROBE_PROBE][ECAT_FPROBE_ECHO_MAX], 1);
  CHECK_EQ((int)d->echo[ECAT_FPROBE_MAIN][ECAT_FPROBE_ECHO_MAX], 1);
}

static void test_never_while_the_drive_is_on(void) {
  ecat_fprobe_drive_t *d;
  int i, m = 0;

  ecat_fprobe_init(&P, 500000);
  d = ecat_fprobe_add(&P, 0, 1);
  for (i = 0; i < 3 * ECAT_FPROBE_EVERY; i++) m |= ecat_fprobe_command(d, 8, i % 2 ? ON : ENABLED, 0x000F, 1);
  CHECK_EQ(m, 0);
  CHECK_EQ((int)d->toggled, 0);
  // switched, then the drive is switched on: back to the profile's mode at once
  for (i = 0; i <= ECAT_FPROBE_EVERY; i++) m = ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1);
  CHECK_EQ(m, 1);
  CHECK_EQ(ecat_fprobe_command(d, 8, ON, 0x000F, 1), 0);
  CHECK_EQ((int)d->want, 0);
  CHECK_EQ((int)d->pending, 0);
  // the profile has let go (shutdown), the drive still reports switched on: not yet
  d = ecat_fprobe_add(&P, 3, 9);
  for (i = 0; i < 3 * ECAT_FPROBE_EVERY; i++) CHECK_EQ(ecat_fprobe_command(d, 8, i % 2 ? ON : ENABLED, 0x0006, 1), 0);
  // no toggle mode, or the profile's own: nothing
  d = ecat_fprobe_add(&P, 1, 0);
  for (i = 0; i < 2 * ECAT_FPROBE_EVERY; i++) CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 0);
  d = ecat_fprobe_add(&P, 2, 8);
  for (i = 0; i < 2 * ECAT_FPROBE_EVERY; i++) CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 0);
}

static void test_the_profiles_control_word_first(void) {
  ecat_fprobe_drive_t *d;
  int i;

  ecat_fprobe_init(&P, 500000);
  d = ecat_fprobe_add(&P, 0, 9);
  for (i = 0; i < ECAT_FPROBE_EVERY; i++) ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1);
  CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 9);
  // the profile asks to switch on: the status word still says disabled (two cycles
  // old), the mode goes back in the same cycle
  CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0007, 1), 0);
  CHECK_EQ((int)d->want, 0);
  // the request dropped again: a whole wait before the next switch
  for (i = 0; i < ECAT_FPROBE_EVERY; i++) CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 0);
  CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 9);
  // a control word that asked to switch on only just now: not until it was quiet a while
  ecat_fprobe_init(&P, 500000);
  d = ecat_fprobe_add(&P, 0, 9);
  d->idle = 0;
  CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 0);
  CHECK_EQ((int)d->toggled, 0);
  for (i = 0; i < ECAT_FPROBE_QUIET; i++) ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1);
  CHECK_EQ((int)d->toggled, 1);
}

static void test_not_until_all_op(void) {
  ecat_fprobe_drive_t *d;
  int i, m = 0;

  ecat_fprobe_init(&P, 500000);
  d = ecat_fprobe_add(&P, 0, 9);
  for (i = 0; i < 3 * ECAT_FPROBE_EVERY; i++) m |= ecat_fprobe_command(d, i < 100 ? 0 : 8, DISABLED, 0x0006, 0);
  CHECK_EQ(m, 0);
  CHECK_EQ((int)d->toggled, 0);
  // all in OP: after a whole wait
  for (i = 0; i < ECAT_FPROBE_EVERY; i++) CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 0);
  CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 1), 9);
  // a slave leaves OP: back at once, the switch not measured
  CHECK_EQ(ecat_fprobe_command(d, 8, DISABLED, 0x0006, 0), 0);
  CHECK_EQ((int)d->pending, 0);
}

static void test_position(void) {
  ecat_fprobe_drive_t *d;
  int k;

  ecat_fprobe_init(&P, 500000);
  d = ecat_fprobe_add(&P, 0, 0);
  // moving 10 counts a cycle; the probe shows a position one cycle before the normal frame
  for (k = 0; k < 20; k++) {
    ecat_fprobe_position(d, ECAT_FPROBE_PROBE, 10 * (k + 1));
    ecat_fprobe_position(d, ECAT_FPROBE_MAIN, 10 * k);
  }
  CHECK_EQ((int)d->pos_ahead, 19);
  CHECK_EQ((int)d->pos_same, 0);
  // standing still: nothing counted (the step to 500 is neither)
  for (k = 0; k < 20; k++) {
    ecat_fprobe_position(d, ECAT_FPROBE_PROBE, 500);
    ecat_fprobe_position(d, ECAT_FPROBE_MAIN, 500);
  }
  CHECK_EQ((int)d->pos_ahead, 19);
  CHECK_EQ((int)d->pos_other, 1);
  // the probe no newer than the normal frame: no gain
  for (k = 0; k < 20; k++) {
    ecat_fprobe_position(d, ECAT_FPROBE_PROBE, 1000 + 10 * k);
    ecat_fprobe_position(d, ECAT_FPROBE_MAIN, 1000 + 10 * k);
  }
  CHECK_EQ((int)d->pos_same, 20);
  CHECK_EQ((int)d->pos_ahead, 19);
  CHECK_EQ((int)d->pos_other, 1);
}

RUN_TESTS("frame probe", test_frames, test_echo_cycles, test_a_drive_that_does_not_follow, test_never_while_the_drive_is_on, test_not_until_all_op, test_the_profiles_control_word_first, test_position)
