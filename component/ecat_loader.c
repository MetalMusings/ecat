//
//    ecat: the loader. `loadrt ecat config=...` opens the component built for
//    the master the configuration asks for (ecat_variant.h).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "rtapi.h"
#include "rtapi_app.h"
#include "ecat_variant.h"

MODULE_LICENSE("GPL");
MODULE_AUTHOR("MetalMusings");
MODULE_DESCRIPTION("EtherCAT for LinuxCNC (loads the part for the userspace or IgH's kernel master)");

static char *config = "";
RTAPI_MP_STRING(config, "INI file with the configuration in [ETHERCAT]");

#define PFX "ecat: "
#define KERNEL_DEVICE "/dev/EtherCAT0"
#define MASTER_VERSION_FILE "/sys/module/ec_master/version"

static void *part = NULL;

/// The folder ecat.so was loaded from: the parts are beside it.
static void *part_symbol(void *handle, const char *name) {
  return dlsym(handle, name);   // the part and its libraries (libethercat.so.1)
}

static int own_dir(char *dir, size_t len) {
  Dl_info info;
  char *slash;
  if (!dladdr((void *)own_dir, &info) || info.dli_fname == NULL) return -1;
  snprintf(dir, len, "%s", info.dli_fname);
  if ((slash = strrchr(dir, '/')) == NULL) return -1;
  *slash = 0;
  return 0;
}

static void part_path(char *out, size_t len, const char *dir, const char *variant) {
  snprintf(out, len, "%s/ecat_%s.so", dir, variant);
}

int rtapi_app_main(void) {
  // static: rtapi_app_main runs once, and the frames of RTAPI modules are kept small
  static char dir[PATH_MAX], us[PATH_MAX + 32], k[PATH_MAX + 32], path[PATH_MAX + 32];
  char want[32];
  const char *variant;
  char ***part_config;    // rtapi_info_address_config holds &config (rtapi.h MODULE_PARM)
  int (*start)(void);
  int have_us, have_k, ret;

  if (own_dir(dir, sizeof(dir)) < 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, PFX "cannot tell where ecat.so is\n");
    return -EINVAL;
  }
  part_path(us, sizeof(us), dir, ECAT_VARIANT_USPACE);
  part_path(k, sizeof(k), dir, ECAT_VARIANT_KERNEL);
  have_us = access(us, R_OK) == 0;
  have_k = access(k, R_OK) == 0;
  if (ecat_config_variant(config, want, sizeof(want)) < 0) {
    rtapi_print_msg(RTAPI_MSG_ERR, PFX "%s: master.variant: %s is not uspace or kernel\n", config, want);
    return -EINVAL;
  }
  variant = ecat_variant_choose(want, have_us, have_k, access(KERNEL_DEVICE, F_OK) == 0);
  if (variant == NULL) {
    if (want[0])
      rtapi_print_msg(RTAPI_MSG_ERR, PFX "master.variant: %s, but ecat is installed without that part (%s)\n", want,
          !strcmp(want, ECAT_VARIANT_KERNEL) ? k : us);
    else
      rtapi_print_msg(RTAPI_MSG_ERR, PFX "neither %s nor %s is installed\n", us, k);
    return -ENOENT;
  }
  if (!strcmp(variant, ECAT_VARIANT_KERNEL)) {
    char v[32];
    if (ecat_kernel_too_old(MASTER_VERSION_FILE, v, sizeof(v)) == 1) {
      rtapi_print_msg(RTAPI_MSG_ERR, PFX "IgH's kernel master %s is loaded: ecat needs %d.%d or newer\n", v,
          ECAT_KERNEL_MIN_MAJOR, ECAT_KERNEL_MIN_MINOR);
      return -ENOENT;
    }
  }
  part_path(path, sizeof(path), dir, variant);
  // local: the two masters' libraries (both libethercat) never meet
  if ((part = dlopen(path, RTLD_NOW | RTLD_LOCAL)) == NULL) {
    if (!strcmp(variant, ECAT_VARIANT_KERNEL))
      rtapi_print_msg(RTAPI_MSG_ERR, PFX "IgH's kernel master is needed, version 1.7 or newer (its libethercat.so.1): %s\n",
          dlerror());
    else
      rtapi_print_msg(RTAPI_MSG_ERR, PFX "the userspace master is needed (package linuxcnc-ethercat-uspace 1.11 or newer): %s\n", dlerror());
    return -ENOENT;
  }
  if (!strcmp(variant, ECAT_VARIANT_KERNEL)) {
    const char *fork = ecat_kernel_fork(part_symbol, part);
    if (fork != NULL) {
      rtapi_print_msg(RTAPI_MSG_ERR, PFX "the linuxcnc-ethercat IgH master is installed (its libethercat has %s): "
          "ecat runs on IgH 1.7 or the userspace master, not on that one (another layout of its data)\n", fork);
      dlclose(part);
      part = NULL;
      return -ENOENT;
    }
  }
  part_config = dlsym(part, "rtapi_info_address_config");
  start = (int (*)(void))dlsym(part, "rtapi_app_main");
  if (part_config == NULL || *part_config == NULL || start == NULL || dlsym(part, "rtapi_app_exit") == NULL) {
    rtapi_print_msg(RTAPI_MSG_ERR, PFX "%s is not ecat's part\n", path);
    dlclose(part);
    part = NULL;
    return -EINVAL;
  }
  **part_config = config;
  rtapi_print_msg(RTAPI_MSG_INFO, PFX "the %s master's part (%s%s)\n",
      !strcmp(variant, ECAT_VARIANT_KERNEL) ? "IgH kernel" : "userspace", path, want[0] ? "" : ", chosen by what is there");
  if ((ret = start()) < 0) {
    dlclose(part);
    part = NULL;
  }
  return ret;
}

void rtapi_app_exit(void) {
  void (*stop)(void);
  if (part == NULL) return;
  if ((stop = (void (*)(void))dlsym(part, "rtapi_app_exit")) != NULL) stop();
  dlclose(part);
  part = NULL;
}
