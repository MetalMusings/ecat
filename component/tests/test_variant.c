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
  const char *names[] = {"a.yaml", "b.ini", "c.ini", "m.ini", "bad.yaml"};
  char path[256];
  size_t i;
  for (i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
    snprintf(path, sizeof(path), "%s/%s", dir, names[i]);
    unlink(path);
  }
  rmdir(dir);
}

static void test_all(void) {
  setup();
  test_choose();
  test_read();
  cleanup();
}

RUN_TESTS("variant", test_all)
