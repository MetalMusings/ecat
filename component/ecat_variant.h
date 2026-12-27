//
//    ecat: which master a configuration asks for (master.variant).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

/// @file
/// @brief ecat.so is a loader: the component itself is built once for each
/// master, ecat_uspace.so (the userspace master, linuxcnc-ethercat-uspace)
/// and ecat_kernel.so (IgH's kernel master, 1.7 or newer), and the loader
/// opens the one the configuration's master.variant names. Without
/// master.variant it takes the part there is; with both, the kernel master's
/// when that master is loaded (/dev/EtherCAT0), else the userspace master's.
/// No HAL, no RTAPI and no master here (ecat_loader.c has those).

#ifndef ECAT_VARIANT_H
#define ECAT_VARIANT_H

#include <stddef.h>

#define ECAT_VARIANT_USPACE "uspace"
#define ECAT_VARIANT_KERNEL "kernel"

/// master.variant of the configuration file at path (an INI file's
/// [ETHERCAT], or a YAML file) into out: "uspace", "kernel", or "" when the
/// file has none or cannot be read (the component itself then says what is
/// wrong with it). Returns 0, or -1 for a variant that is neither (out holds it).
int ecat_config_variant(const char *path, char *out, size_t outlen);

/// The part to open: want ("" or a variant), which parts there are, and
/// whether the kernel master is loaded. NULL when want names a part that is
/// not there, or there is none.
const char *ecat_variant_choose(const char *want, int have_uspace, int have_kernel, int kernel_loaded);
/// IgH's oldest kernel master ecat runs on: 1.7 (a mailbox buffer per protocol;
/// 1.6's EoE thread drops CoE answers while an EoE device is up).
#define ECAT_KERNEL_MIN_MAJOR 1
#define ECAT_KERNEL_MIN_MINOR 7
/// Whether the loaded kernel master's version, as in path
/// (/sys/module/ec_master/version: "1.7.0 1.7.0.g16a51c3"), is too old for ecat:
/// 1 too old (major.minor into version), 0 new enough, -1 unknown (no file,
/// or not "major.minor...").
int ecat_kernel_too_old(const char *path, char *version, size_t versionlen);

/// Whether the kernel master's library is the linuxcnc-ethercat IgH fork's
/// (github.com/linuxcnc-ethercat/ethercat): lookup(ctx, name) is dlsym on the
/// part's handle. The fork calls itself 1.7.0 but changed the layout of
/// ec_slave_config_state_t and ec_slave_info_t under the same libethercat.so.1:
/// ecat, built against IgH's headers, would read wrong fields and overwrite
/// memory. Returns the first of its own functions found (name), or NULL.
const char *ecat_kernel_fork(void *(*lookup)(void *ctx, const char *name), void *ctx);

#endif
