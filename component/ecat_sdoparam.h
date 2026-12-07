//
//    A setting whose value comes from a HAL parameter (a setting with
//    `ini:` in ethercat.yaml, which ecatsetup.hal sets from the INI file):
//    the parameter's value as the setting's bytes (ecat_sdoparam.c).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#ifndef ECAT_SDOPARAM_H
#define ECAT_SDOPARAM_H

#include <stddef.h>
#include <stdint.h>

/// What a setting's type is, for its parameter (LCEC_CONF_SDOCONF_T.kind).
enum {
  ECAT_SDOPARAM_NONE = 0,  ///< not from a parameter: written as it is in the file
  ECAT_SDOPARAM_BOOL,      ///< BOOL: a bool parameter
  ECAT_SDOPARAM_UNSIGNED,  ///< USINT, UINT, UDINT, ULINT: a uint parameter
  ECAT_SDOPARAM_SIGNED,    ///< SINT, INT, DINT, LINT: a sint parameter
  ECAT_SDOPARAM_FLOAT,     ///< REAL, LREAL: a real parameter
};

/// At most this many settings of a slave from parameters.
#define ECAT_SDOPARAM_MAX 16

/// A parameter's value as a setting of len bytes, little endian, into out
/// (unsigned: USINT 1, UINT 2, UDINT 4, ULINT 8; signed alike; real: REAL 4,
/// LREAL 8). 0, or -1 when the value does not fit (HAL's integers have 64
/// bits on 2.10, 32 on 2.9; a UINT 16), and out is left as it was.
int ecat_sdoparam_uint(size_t len, uint64_t v, uint8_t *out);
int ecat_sdoparam_sint(size_t len, int64_t v, uint8_t *out);
int ecat_sdoparam_real(size_t len, double v, uint8_t *out);

/// A setting's bytes as a number: the parameter's value at start, the file's.
uint64_t ecat_sdoparam_get_uint(size_t len, const uint8_t *data);
int64_t ecat_sdoparam_get_sint(size_t len, const uint8_t *data);
double ecat_sdoparam_get_real(size_t len, const uint8_t *data);

/// A setting's bytes as text, as HAL shows the parameter of that kind (1, -5, 0.25, true).
void ecat_sdoparam_format(int kind, size_t len, const uint8_t *data, char *out, size_t size);

#endif
