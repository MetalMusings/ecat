//
//    ini2yaml: an INI file's [ETHERCAT] section as the YAML text the component
//    reads (ecat_iniconfig.c), for tests/test_iniconfig.py, which compares it
//    with ecatsetup/iniconfig.py's. Not a test of its own.
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include <stdio.h>
#include <stdlib.h>

#include "../ecat_iniconfig.h"

int main(int argc, char **argv) {
  FILE *f;
  char *text = NULL, *yaml, err[256];
  size_t len = 0, cap = 0, got;
  int *where = NULL, nwhere = 0, i;
  if (argc != 2 || (f = fopen(argv[1], "r")) == NULL) {
    fprintf(stderr, "usage: ini2yaml FILE.ini\n");
    return 2;
  }
  do {
    if (len + 4097 > cap) text = realloc(text, cap = cap ? cap * 2 : 8192);
    got = fread(text + len, 1, cap - len - 1, f);
    len += got;
  } while (got > 0);
  fclose(f);
  text[len] = 0;
  yaml = ecat_ini_to_yaml(text, &where, &nwhere, err, sizeof(err));
  if (yaml == NULL) {
    printf("ERROR %s\n", err);
    return 1;
  }
  fputs(yaml, stdout);
  printf("# where:");
  for (i = 0; i < nwhere; i++) printf(" %d", where[i]);
  printf("\n");
  free(yaml);
  free(where);
  free(text);
  return 0;
}
