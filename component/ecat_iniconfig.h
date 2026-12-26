//
//    ecat: the configuration in the INI file's [ETHERCAT] section.
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

/// @file
/// @brief The [ETHERCAT] section of an INI file as the YAML text of the same
/// configuration (the format since 2026-12-14; ecatsetup/iniconfig.py).

#ifndef ECAT_INICONFIG_H
#define ECAT_INICONFIG_H

#include <stddef.h>

/// Whether the INI text's [ETHERCAT] holds the configuration itself (and not
/// only the old format's CONFIG = ethercat.yaml, which is not read since 1.0).
int ecat_ini_has_config(const char *text);

/// The YAML text (malloc'd) of the configuration in the INI text's [ETHERCAT]
/// section; *where (malloc'd, *nwhere entries) gives each YAML line's INI line
/// (0: none). NULL on an error, described in err.
char *ecat_ini_to_yaml(const char *text, int **where, int *nwhere, char *err, size_t errlen);

#endif
