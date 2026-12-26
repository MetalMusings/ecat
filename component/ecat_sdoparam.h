//
//    A setting whose value comes from a HAL parameter (a setting with
//    `ini:` in the configuration, which ecatsetup.hal sets from the INI file):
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

/// Or'ed into the kind in the configuration record: the setting has no value in the file; the
/// parameter starts with the slave's own value, read at load, and nothing is written at start
/// unless the HAL files changed it (the user's design, 2026-12-07).
#define ECAT_SDOPARAM_FROM_SLAVE 0x80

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

/// A setting from a parameter changed while LinuxCNC runs (the user's design, 2026-12-07): written
/// only when the value changed, not more often than once per ECAT_SDOPARAM_MIN_NS (a setting, not a
/// live value; some drives keep each SDO write in their EEPROM), the latest value still arriving
/// after that time. A refused value is not tried again until the parameter changes. When the slave
/// went through PREOP again, the master has written the start value: the current one is written
/// back.
#define ECAT_SDOPARAM_MIN_NS 5000000000LL

typedef struct {
  uint8_t applied[8];  ///< what the slave has, as far as is known
  uint8_t sent[8];     ///< being written
  uint8_t refused[8];  ///< the value the slave refused last
  int busy;            ///< a write is under way
  int refused_valid;   ///< refused holds a value
  int have_last;       ///< last_ns holds the start of the last write
  long long last_ns;
} ecat_sdolive_t;

/// At the start: the slave has the start value, written with the configuration.
void ecat_sdolive_init(ecat_sdolive_t *l, size_t len, const uint8_t *start);
/// 1 when now (the parameter's bytes) is to be written at now_ns.
int ecat_sdolive_due(const ecat_sdolive_t *l, size_t len, const uint8_t *now, long long now_ns);
/// The write of now started at now_ns.
void ecat_sdolive_started(ecat_sdolive_t *l, size_t len, const uint8_t *now, long long now_ns);
/// The write ended: ok 1 written, 0 refused.
void ecat_sdolive_done(ecat_sdolive_t *l, size_t len, int ok);
/// The slave went through PREOP again and has the start value: the current one is due at once.
void ecat_sdolive_restart(ecat_sdolive_t *l, size_t len, const uint8_t *start);

/// A setting's bytes as text, as HAL shows the parameter of that kind (1, -5, 0.25, true).
void ecat_sdoparam_format(int kind, size_t len, const uint8_t *data, char *out, size_t size);

#endif
