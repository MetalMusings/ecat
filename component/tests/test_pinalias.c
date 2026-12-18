//
//  ecat_pinalias: the pins renamed to SubDevice/MainDevice keep their old
//  names as HAL aliases.
//
#include <stdio.h>
#include <string.h>

#include "fake.h"
#include "../ecat_pinalias.h"

static int failed;
#define EXPECT(cond)                                          \
  do {                                                       \
    if (!(cond)) {                                           \
      fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #cond); \
      failed = 1;                                            \
    }                                                        \
  } while (0)

int main(void) {
  const ecat_pinalias_t *a;
  char name[64];
  void *p;
  int n = 0;

  // every old slave pin, made as the component makes it, gets the new name
  for (a = ecat_slave_pin_aliases; a->old_name; a++, n++) {
    EXPECT(lcec_pin_newf(HAL_BOOL, HAL_OUT, &p, "x.%s", a->old_name) == 0);
    EXPECT(strncmp(a->new_name, "subdevice-", 10) == 0);
  }
  EXPECT(n == 7);
  EXPECT(ecat_pinalias_apply(ecat_slave_pin_aliases, "x") == 0);
  for (a = ecat_slave_pin_aliases; a->old_name; a++) {
    snprintf(name, sizeof(name), "x.%s", a->new_name);
    p = fake_find(name);
    snprintf(name, sizeof(name), "x.%s", a->old_name);
    EXPECT(p != NULL && p == fake_find(name));
  }
  EXPECT(fake_find("x.subdevice-online") != NULL);
  EXPECT(fake_find("x.subdevice-state-op") != NULL);

  // the master's pin
  EXPECT(lcec_pin_newf(HAL_UINT, HAL_OUT, &p, "ecat.slaves-responding") == 0);
  EXPECT(ecat_pinalias_apply(ecat_master_pin_aliases, "ecat") == 0);
  EXPECT(fake_find("ecat.subdevices-responding") == fake_find("ecat.slaves-responding"));

  // a pin that was not made: HAL's error, passed on
  EXPECT(ecat_pinalias_apply(ecat_slave_pin_aliases, "y") != 0);

  EXPECT(strcmp(ecat_pinalias_new(ecat_slave_pin_aliases, "slave-oper"), "subdevice-oper") == 0);
  EXPECT(ecat_pinalias_new(ecat_slave_pin_aliases, "dc-diff-ns") == NULL);

  if (!failed) printf("test_pinalias: OK\n");
  return failed;
}
