//
//    config_compare: the component's configuration records from an
//    ethercat.yaml and from an INI file's [ETHERCAT] are the same bytes
//    (ecat_config_load), for tests/test_iniconfig.py. Not a test of its own.
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../ecat_config.h"
#include "fake.h"

int main(int argc, char **argv) {
  size_t la, lb;
  char *a, *b;
  if (argc != 3) {
    fprintf(stderr, "usage: config_compare FILE.yaml FILE.ini\n");
    return 2;
  }
  a = ecat_config_load_yaml(argv[1], &la);
  if (a == NULL) {
    printf("%s does not load:\n%s", argv[1], fake_msgs);
    return 1;
  }
  fake_msgs[0] = 0;
  b = ecat_config_load(argv[2], &lb);
  if (b == NULL) {
    printf("%s does not load:\n%s", argv[2], fake_msgs);
    return 1;
  }
  if (la != lb || memcmp(a, b, la)) {
    printf("different records: %zu and %zu bytes\n", la, lb);
    return 1;
  }
  printf("the same %zu bytes\n", la);
  free(a);
  free(b);
  return 0;
}
