//
//    A setting whose value comes from a HAL parameter: the parameter's value
//    as the setting's bytes, and back. ecat_config.c gives such a setting
//    (param: in ethercat.yaml) its kind; lcec_main.c makes the parameter
//    <slave>.<param> of HAL's type for it (bool, sint, uint, real) with the
//    file's value, and writes the setting from it once, just before the master
//    is activated, after the HAL files have set it. HAL itself refuses what is
//    not a number of the parameter's type; what is, but does not fit the
//    setting (70000 for a UINT), is refused here.
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include "ecat_sdoparam.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static void put(size_t len, uint64_t u, uint8_t *out) {
  size_t n;
  for (n = 0; n < len; n++) out[n] = (u >> (8 * n)) & 0xff;
}

int ecat_sdoparam_uint(size_t len, uint64_t v, uint8_t *out) {
  if (len != 1 && len != 2 && len != 4 && len != 8) return -1;
  if (len < 8 && v > (1ULL << (8 * len)) - 1) return -1;
  put(len, v, out);
  return 0;
}

int ecat_sdoparam_sint(size_t len, int64_t v, uint8_t *out) {
  if (len != 1 && len != 2 && len != 4 && len != 8) return -1;
  if (len < 8 && (v < -(1LL << (8 * len - 1)) || v > (1LL << (8 * len - 1)) - 1)) return -1;
  put(len, (uint64_t)v, out);
  return 0;
}

int ecat_sdoparam_real(size_t len, double v, uint8_t *out) {
  if (!isfinite(v)) return -1;
  if (len == 4) {
    float f = (float)v;
    if (!isfinite(f)) return -1;
    memcpy(out, &f, 4);  // little endian on the machines LinuxCNC runs on
    return 0;
  }
  if (len == 8) {
    memcpy(out, &v, 8);
    return 0;
  }
  return -1;
}

uint64_t ecat_sdoparam_get_uint(size_t len, const uint8_t *data) {
  uint64_t u = 0;
  size_t n;
  for (n = 0; n < len && n < 8; n++) u |= (uint64_t)data[n] << (8 * n);
  return u;
}

int64_t ecat_sdoparam_get_sint(size_t len, const uint8_t *data) {
  uint64_t u = ecat_sdoparam_get_uint(len, data);
  if (len >= 1 && len < 8 && (u >> (8 * len - 1)) & 1) u |= ~0ULL << (8 * len);
  return (int64_t)u;
}

double ecat_sdoparam_get_real(size_t len, const uint8_t *data) {
  if (len == 4) {
    float f;
    memcpy(&f, data, 4);
    return f;
  }
  if (len == 8) {
    double d;
    memcpy(&d, data, 8);
    return d;
  }
  return 0.0;
}

void ecat_sdoparam_format(int kind, size_t len, const uint8_t *data, char *out, size_t size) {
  switch (kind) {
    case ECAT_SDOPARAM_BOOL:
      snprintf(out, size, "%s", ecat_sdoparam_get_uint(len, data) ? "true" : "false");
      break;
    case ECAT_SDOPARAM_SIGNED:
      snprintf(out, size, "%lld", (long long)ecat_sdoparam_get_sint(len, data));
      break;
    case ECAT_SDOPARAM_UNSIGNED:
      snprintf(out, size, "%llu", (unsigned long long)ecat_sdoparam_get_uint(len, data));
      break;
    case ECAT_SDOPARAM_FLOAT:
      snprintf(out, size, "%g", ecat_sdoparam_get_real(len, data));
      break;
    default:
      snprintf(out, size, "?");
  }
}

void ecat_sdolive_init(ecat_sdolive_t *l, size_t len, const uint8_t *start) {
  memset(l, 0, sizeof(*l));
  memcpy(l->applied, start, len);
}

int ecat_sdolive_due(const ecat_sdolive_t *l, size_t len, const uint8_t *now, long long now_ns) {
  if (l->busy) return 0;
  if (memcmp(now, l->applied, len) == 0) return 0;
  if (l->refused_valid && memcmp(now, l->refused, len) == 0) return 0;
  if (l->have_last && now_ns - l->last_ns < ECAT_SDOPARAM_MIN_NS) return 0;
  return 1;
}

void ecat_sdolive_started(ecat_sdolive_t *l, size_t len, const uint8_t *now, long long now_ns) {
  memcpy(l->sent, now, len);
  l->busy = 1;
  l->have_last = 1;
  l->last_ns = now_ns;
}

void ecat_sdolive_done(ecat_sdolive_t *l, size_t len, int ok) {
  l->busy = 0;
  if (ok) {
    memcpy(l->applied, l->sent, len);
    l->refused_valid = 0;
  } else {
    memcpy(l->refused, l->sent, len);
    l->refused_valid = 1;
  }
}

void ecat_sdolive_restart(ecat_sdolive_t *l, size_t len, const uint8_t *start) {
  memcpy(l->applied, start, len);
  l->refused_valid = 0;
  l->have_last = 0;
}
