//
//  Copyright (C) 2026 ecat authors
//
#include <stdio.h>
#include <string.h>

#include "hal.h"
#include "rtapi.h"
#include "ecat_pinalias.h"

const ecat_pinalias_t ecat_slave_pin_aliases[] = {
  {"slave-online", "subdevice-online"},
  {"slave-oper", "subdevice-oper"},
  {"slave-state-init", "subdevice-state-init"},
  {"slave-state-preop", "subdevice-state-preop"},
  {"slave-state-safeop", "subdevice-state-safeop"},
  {"slave-state-op", "subdevice-state-op"},
  {"slave-dc-sync-failed", "subdevice-dc-sync-failed"},
  {NULL, NULL},
};

const ecat_pinalias_t ecat_master_pin_aliases[] = {
  {"slaves-responding", "subdevices-responding"},
  {NULL, NULL},
};

const char *ecat_pinalias_new(const ecat_pinalias_t *list, const char *old_name) {
  for (; list->old_name != NULL; list++) {
    if (strcmp(list->old_name, old_name) == 0) return list->new_name;
  }
  return NULL;
}

int ecat_pinalias_apply(const ecat_pinalias_t *list, const char *pfx) {
  char name[HAL_NAME_LEN + 1], alias[HAL_NAME_LEN + 1];
  int err;

  for (; list->old_name != NULL; list++) {
    // HAL shows a pin by its alias and still finds it by the name it was
    // made with: the pin is made under the old name and given the new one as
    // its alias, so that halcmd and the window show the new name and a net
    // naming the old one still connects.
    snprintf(name, sizeof(name), "%s.%s", pfx, list->old_name);
    snprintf(alias, sizeof(alias), "%s.%s", pfx, list->new_name);
    if ((err = hal_pin_alias(name, alias)) != 0) {
      rtapi_print_msg(RTAPI_MSG_ERR, "ecat: the new name %s for %s: error %d\n", alias, name, err);
      return err;
    }
  }
  return 0;
}
