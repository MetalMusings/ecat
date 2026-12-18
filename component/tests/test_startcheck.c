//
//    Unit tests of the start check (ecat_startcheck.c).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include <stdio.h>
#include <string.h>

#include "../ecat_startcheck.h"
#include "fake.h"

static char said[8][1024];
static int said_level[8], n_said;

static void collect(int level, const char *text, void *arg) {
  (void)arg;
  if (n_said < 8) {
    said_level[n_said] = level;
    snprintf(said[n_said], sizeof(said[0]), "%s", text);
  }
  n_said++;
}

static const ecat_expect_t plasma[] = {
    {0, 0xA88, 0x0A880002, 0x202, "ECT60V202(COE)", "x"},
    {1, 0xA88, 0x0A880002, 0x202, "ECT60V202(COE)", "y"},
    {2, 0xD0BED1D0, 0x7000, 0, "EaserCAT 7000", "io"},
};

static ecat_found_t bus[] = {
    {0xA88, 0x0A880002, 0x202, "ECT60V202(COE)"},
    {0xA88, 0x0A880002, 0x202, "ECT60V202(COE)"},
    {0xD0BED1D0, 0x7000, 2, "EaserCAT 7000"},
    {0x2, 0x07D83052, 0x110000, "EL2008"},
};

static void test_startcheck_matching_bus(void) {
  n_said = 0;
  // revision 0 in the file: not checked
  CHECK_EQ(ecat_startcheck_compare(plasma, 3, bus, 3, collect, NULL), 0);
  CHECK_EQ(n_said, 0);
}

static void test_startcheck_other_slave(void) {
  ecat_found_t b[3];
  memcpy(b, bus, sizeof(b));
  b[2] = bus[3];
  n_said = 0;
  CHECK_EQ(ecat_startcheck_compare(plasma, 3, b, 3, collect, NULL), 1);
  CHECK_EQ(n_said, 1);
  CHECK_EQ(said_level[0], ECAT_CHECK_ERROR);
  CHECK(strcmp(said[0], "SubDevice 2 is EL2008 (vendor 0x00000002, product 0x07D83052); the configuration expects "
                        "EaserCAT 7000 there (vendor 0xD0BED1D0, product 0x00007000) as io") == 0);
}

static void test_startcheck_same_vendor_other_product(void) {
  ecat_found_t b[3];
  memcpy(b, bus, sizeof(b));
  b[1].pid = 0x0A880003;
  n_said = 0;
  CHECK_EQ(ecat_startcheck_compare(plasma, 3, b, 3, collect, NULL), 1);
  CHECK(strstr(said[0], "SubDevice 1 is ECT60V202(COE) (vendor 0x00000A88, product 0x0A880003)") == said[0]);
}

static void test_startcheck_missing_slaves(void) {
  n_said = 0;
  CHECK_EQ(ecat_startcheck_compare(plasma, 3, bus, 1, collect, NULL), 2);
  CHECK_EQ(n_said, 2);
  CHECK(strcmp(said[0], "SubDevice 1 (y, ECT60V202(COE)) is not on the bus: the bus has 1 SubDevice") == 0);
  n_said = 0;
  CHECK_EQ(ecat_startcheck_compare(plasma, 3, bus, 0, collect, NULL), 3);
}

static void test_startcheck_revision_and_extra(void) {
  ecat_found_t b[4];
  memcpy(b, bus, sizeof(b));
  b[1].revision = 0x203;
  n_said = 0;
  CHECK_EQ(ecat_startcheck_compare(plasma, 3, b, 4, collect, NULL), 0);
  CHECK_EQ(n_said, 2);
  CHECK_EQ(said_level[0], ECAT_CHECK_WARN);
  CHECK(strstr(said[0], "SubDevice 1 (y) has revision 0x00000203, the configuration was made with 0x00000202") != NULL);
  CHECK_EQ(said_level[1], ECAT_CHECK_INFO);
  CHECK(strcmp(said[1], "the bus has 4 SubDevices; SubDevice 3 is not in the configuration and stays unused") == 0);
}

static void test_kernel_master_conf(void) {
  char what[64] = "";
  const char *conf =
      "# MASTER0_DEVICE=\"enp2s0\"\n"
      "MASTER0_DEVICE=\"a8:b8:e0:01:02:03\"\n"
      "MASTER0_BACKUP=\"\"\n"
      "DEVICE_MODULES=\"generic\"\n";

  CHECK_EQ(ecat_kernel_master_uses(conf, "enp2s0", "A8:B8:E0:01:02:03", what, sizeof(what)), 1);
  CHECK(strcmp(what, "MASTER0_DEVICE=a8:b8:e0:01:02:03") == 0);
  // another card: no conflict; a commented line does not count
  CHECK_EQ(ecat_kernel_master_uses(conf, "enp2s0", "a8:b8:e0:09:09:09", what, sizeof(what)), 0);
  CHECK_EQ(ecat_kernel_master_uses(conf, "enp2s0", NULL, what, sizeof(what)), 0);
  // by name, in a second master, and "any card"
  CHECK_EQ(ecat_kernel_master_uses("MASTER1_DEVICE = enp1s0 # the bus\n", "enp1s0", NULL, what, sizeof(what)), 1);
  CHECK_EQ(ecat_kernel_master_uses("MASTER0_DEVICE='ff:ff:ff:ff:ff:ff'", "enp1s0", NULL, what, sizeof(what)), 1);
  CHECK_EQ(ecat_kernel_master_uses("MASTER0_DEVICE=\"enp1s0\"\n", "enp1s0f1", NULL, what, sizeof(what)), 0);
  CHECK_EQ(ecat_kernel_master_uses("", "enp1s0", NULL, what, sizeof(what)), 0);
  CHECK_EQ(ecat_kernel_master_uses("#MASTER0_DEVICE=enp1s0\n", "enp1s0", NULL, what, sizeof(what)), 0);
}

static void test_own_pdos(void) {
  // the file has the A6's 0x1701 / 0x1B01; the slave has 0x1600 filled by a master before
  static const ecat_pdo_entry_t e1701[] = {{0x6040, 0, 16}, {0x607A, 0, 32}, {0x60B8, 0, 16}, {0x60FE, 1, 32}};
  static const ecat_pdo_entry_t e1b01[] = {{0x603F, 0, 16}, {0x6041, 0, 16}, {0x6064, 0, 32}};
  static const ecat_pdo_entry_t e1600[] = {{0x6040, 0, 16}, {0x607A, 0, 32}, {0x6060, 0, 8}};
  static const ecat_pdo_entry_t gap[] = {{0x6040, 0, 16}, {0, 0, 8}};
  static const ecat_pdo_entry_t gap2[] = {{0x6040, 0, 16}, {0, 3, 8}};
  ecat_pdo_t want[] = {{2, 0x1701, 4, e1701}, {3, 0x1B01, 3, e1b01}};
  ecat_pdo_t same[] = {{2, 0x1701, 4, e1701}, {3, 0x1B01, 3, e1b01}, {4, 0x1A10, 1, e1b01}};
  ecat_pdo_t other[] = {{2, 0x1600, 3, e1600}, {3, 0x1B01, 3, e1b01}};
  ecat_pdo_t g1[] = {{2, 0x1600, 2, gap}}, g2[] = {{2, 0x1600, 2, gap2}};

  n_said = 0;
  CHECK_EQ(ecat_startcheck_own_pdos(4, "a6", want, 2, same, 3, collect, NULL), 0);   // SM4 only the slave's
  CHECK_EQ(n_said, 0);
  CHECK_EQ(ecat_startcheck_own_pdos(4, "a6", want, 2, other, 2, collect, NULL), 1);  // SM2 differs, SM3 not
  CHECK_EQ(n_said, 1);
  CHECK_EQ(said_level[0], ECAT_CHECK_ERROR);
  CHECK(strstr(said[0], "SubDevice 4 (a6) runs on its own PDO mapping (configure-pdos: false), but on SM2 it has "
                        "0x1600 (0x6040:00 16, 0x607A:00 32, 0x6060:00 8) where the file has 0x1701 (") != NULL);
  CHECK(strstr(said[0], "choose the SubDevice's PDOs on its Process data card") != NULL);   // the advice, not cut off
  CHECK(strstr(said[0], "it can change at a power-off)") != NULL);
  n_said = 0;
  CHECK_EQ(ecat_startcheck_own_pdos(4, "a6", want, 2, other, 1, collect, NULL), 2);  // SM3 missing on the slave
  CHECK(strstr(said[1], "on SM3 it has none") != NULL);
  // a gap's subindex does not matter
  CHECK_EQ(ecat_startcheck_own_pdos(4, "a6", g1, 1, g2, 1, collect, NULL), 0);
  // the same entries in another order differ
  ecat_pdo_entry_t swapped[4] = {e1701[1], e1701[0], e1701[2], e1701[3]};
  ecat_pdo_t sw[] = {{2, 0x1701, 4, swapped}, {3, 0x1B01, 3, e1b01}};
  CHECK_EQ(ecat_startcheck_own_pdos(4, "a6", want, 2, sw, 2, collect, NULL), 1);
}

static void test_ref_clock_choice(void) {
  // today's test bus: slaves 0-3 unused (not among the configured ones),
  // slave 4 with dc: is the reference clock, not the master's slave 0
  int pos1[] = {4}, dc1[] = {1};
  CHECK_EQ(ecat_ref_clock_choice(pos1, dc1, 1), 0);
  // the plasma cutter: X, Y, Z with dc:, the E7000 without: X
  int pos2[] = {0, 1, 2, 3}, dc2[] = {1, 1, 1, 0};
  CHECK_EQ(ecat_ref_clock_choice(pos2, dc2, 4), 0);
  // turner: an EK1100, EL1008, EL2008, EL5101 without dc:, two ECT60 with
  // dc: the first ECT60 at position 4 (ETG.1020: the first device that
  // should be synchronized), not the coupler
  int pos3[] = {0, 1, 2, 3, 4, 5}, dc3[] = {0, 0, 0, 0, 1, 1};
  CHECK_EQ(ecat_ref_clock_choice(pos3, dc3, 6), 4);
  // the first on the bus, whatever the order in the file
  int pos4[] = {5, 2, 7}, dc4[] = {1, 1, 1};
  CHECK_EQ(ecat_ref_clock_choice(pos4, dc4, 3), 1);
  // no slave with dc: the master's own choice stands
  int pos5[] = {0, 1}, dc5[] = {0, 0};
  CHECK_EQ(ecat_ref_clock_choice(pos5, dc5, 2), -1);
  CHECK_EQ(ecat_ref_clock_choice(pos5, dc5, 0), -1);
}

RUN_TESTS("startcheck", test_startcheck_matching_bus, test_startcheck_other_slave, test_startcheck_same_vendor_other_product,
    test_startcheck_missing_slaves,
    test_startcheck_revision_and_extra, test_kernel_master_conf, test_ref_clock_choice, test_own_pdos)
