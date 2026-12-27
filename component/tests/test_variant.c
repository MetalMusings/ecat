//
//    Unit tests of the loader's choice of a part (ecat_variant.c).
//

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "../ecat_variant.h"
#include "fake.h"

static char dir[] = "/tmp/ecat-test-variant-XXXXXX";

static const char *file(const char *name, const char *text) {
  static char path[256];
  FILE *f;
  snprintf(path, sizeof(path), "%s/%s", dir, name);
  f = fopen(path, "w");
  fputs(text, f);
  fclose(f);
  return path;
}

static void test_choose(void) {
  // asked for: that part, or none when it is not there
  CHECK(!strcmp(ecat_variant_choose("kernel", 1, 1, 0), "kernel"));
  CHECK(!strcmp(ecat_variant_choose("uspace", 1, 1, 1), "uspace"));
  CHECK(ecat_variant_choose("kernel", 1, 0, 1) == NULL);
  CHECK(ecat_variant_choose("uspace", 0, 1, 0) == NULL);
  // not asked for: the part there is
  CHECK(!strcmp(ecat_variant_choose("", 0, 1, 0), "kernel"));
  CHECK(!strcmp(ecat_variant_choose("", 1, 0, 1), "uspace"));
  // both: the kernel master's while it is loaded, else the userspace master's
  CHECK(!strcmp(ecat_variant_choose("", 1, 1, 1), "kernel"));
  CHECK(!strcmp(ecat_variant_choose("", 1, 1, 0), "uspace"));
  CHECK(!strcmp(ecat_variant_choose(NULL, 1, 1, 0), "uspace"));
  CHECK(ecat_variant_choose("", 0, 0, 1) == NULL);
}

static void test_read(void) {
  char v[32];
  const char *p;

  // ethercat.yaml is not read (the component refuses it and says why)
  p = file("a.yaml", "ecat: 1\nmaster:\n  interface: enp2s0\n  variant: kernel\nslaves: []\n");
  CHECK_EQ(ecat_config_variant(p, v, sizeof(v)), 0);
  CHECK(!strcmp(v, ""));
  p = file("b.ini", "[ETHERCAT]\nMASTER = interface=enp2s0\nSLAVE = 3 io profile=generic\n");
  CHECK_EQ(ecat_config_variant(p, v, sizeof(v)), 0);
  CHECK(!strcmp(v, ""));
  p = file("c.ini", "[ETHERCAT]\nMASTER = variant=igh\nSLAVE = 3 io profile=generic\n");
  CHECK_EQ(ecat_config_variant(p, v, sizeof(v)), -1);
  CHECK(!strcmp(v, "igh"));
  // an INI file's [ETHERCAT]
  p = file("m.ini", "[EMCMOT]\nSERVO_PERIOD = 1000000\n[ETHERCAT]\nMASTER = interface=enp2s0 variant=uspace\n"
                    "SLAVE = 3 io profile=generic\n");
  CHECK_EQ(ecat_config_variant(p, v, sizeof(v)), 0);
  CHECK(!strcmp(v, "uspace"));
  // nothing to read: "" (the component says what is wrong)
  CHECK_EQ(ecat_config_variant("/nonexistent/x.ini", v, sizeof(v)), 0);
  CHECK(!strcmp(v, ""));
  p = file("bad.yaml", "master: [\n");
  CHECK_EQ(ecat_config_variant(p, v, sizeof(v)), 0);
  CHECK(!strcmp(v, ""));
  CHECK_EQ(ecat_config_variant(NULL, v, sizeof(v)), 0);
}

static void setup(void) {
  if (mkdtemp(dir) == NULL) abort();
}

static void cleanup(void) {
  const char *names[] = {"a.yaml", "b.ini", "c.ini", "m.ini", "bad.yaml", "v170", "v168", "v152", "v180", "v200", "vbad", "v09"};
  char path[256];
  size_t i;
  for (i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
    snprintf(path, sizeof(path), "%s/%s", dir, names[i]);
    unlink(path);
  }
  rmdir(dir);
}

static void test_kernel_version(void) {
  char v[32];
  // /sys/module/ec_master/version as IgH writes it
  CHECK(ecat_kernel_too_old(file("v170", "1.7.0 1.7.0.g16a51c3\n"), v, sizeof(v)) == 0);
  CHECK(!strcmp(v, "1.7"));
  CHECK(ecat_kernel_too_old(file("v168", "1.6.8 1.6.8.g2543cc5\n"), v, sizeof(v)) == 1);
  CHECK(!strcmp(v, "1.6"));
  CHECK(ecat_kernel_too_old(file("v152", "1.5.2\n"), v, sizeof(v)) == 1);
  CHECK(ecat_kernel_too_old(file("v180", "1.8.0\n"), v, sizeof(v)) == 0);
  CHECK(ecat_kernel_too_old(file("v09", "0.9\n"), v, sizeof(v)) == 1);
  CHECK(ecat_kernel_too_old(file("v200", "2.0.1\n"), v, sizeof(v)) == 0);
  // unknown: no file, or not a version
  CHECK(ecat_kernel_too_old("/nonexistent/version", v, sizeof(v)) == -1);
  CHECK(ecat_kernel_too_old(file("vbad", "stable\n"), v, sizeof(v)) == -1);
}

static const char *fork_has;
static void *lookup(void *ctx, const char *name) {
  (void)ctx;
  return fork_has != NULL && !strcmp(name, fork_has) ? (void *)name : NULL;
}

static void test_kernel_fork(void) {
  // IgH 1.7.0's library has none of the fork's functions
  fork_has = NULL;
  CHECK(ecat_kernel_fork(lookup, NULL) == NULL);
  fork_has = "ecrt_master_get_slave";
  CHECK(ecat_kernel_fork(lookup, NULL) == NULL);
  // the fork's (1.7.0-rc1 .. dev-1.7): each of them is enough
  fork_has = "ecrt_slave_config_reinit_done";
  CHECK(ecat_kernel_fork(lookup, NULL) != NULL && !strcmp(ecat_kernel_fork(lookup, NULL), fork_has));
  fork_has = "ecrt_master_sii_read";
  CHECK(ecat_kernel_fork(lookup, NULL) != NULL);
  fork_has = "ecrt_master_rescan";
  CHECK(ecat_kernel_fork(lookup, NULL) != NULL);
}

static void test_all(void) {
  setup();
  test_choose();
  test_read();
  test_kernel_version();
  test_kernel_fork();
  cleanup();
}

RUN_TESTS("variant", test_all)
