//
//    ecat: which master a configuration asks for (master.variant).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

/// @file
/// @brief See ecat_variant.h.

#include "ecat_variant.h"
#include "ecat_iniconfig.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <yaml.h>

static char *read_file(const char *path) {
  FILE *f = fopen(path, "r");
  size_t len = 0, cap = 0, got;
  char *data = NULL, *more;
  if (f == NULL) return NULL;
  do {
    if (len + 4096 + 1 > cap) {
      cap = cap ? cap * 2 : 8192;
      if ((more = realloc(data, cap)) == NULL) {
        free(data);
        fclose(f);
        return NULL;
      }
      data = more;
    }
    got = fread(data + len, 1, cap - len - 1, f);
    len += got;
  } while (got > 0);
  fclose(f);
  data[len] = 0;
  return data;
}

static int is_ini(const char *path) {
  size_t n = strlen(path);
  return n > 4 && (!strcmp(path + n - 4, ".ini") || !strcmp(path + n - 4, ".INI"));
}

static const char *scalar(yaml_document_t *doc, yaml_node_t *n) {
  (void)doc;
  return (n != NULL && n->type == YAML_SCALAR_NODE) ? (const char *)n->data.scalar.value : NULL;
}

static yaml_node_t *get(yaml_document_t *doc, yaml_node_t *map, const char *key) {
  yaml_node_pair_t *p;
  if (map == NULL || map->type != YAML_MAPPING_NODE) return NULL;
  for (p = map->data.mapping.pairs.start; p < map->data.mapping.pairs.top; p++) {
    const char *k = scalar(doc, yaml_document_get_node(doc, p->key));
    if (k != NULL && !strcmp(k, key)) return yaml_document_get_node(doc, p->value);
  }
  return NULL;
}

int ecat_config_variant(const char *path, char *out, size_t outlen) {
  char *text, *yaml_text;
  yaml_parser_t parser;
  yaml_document_t doc;
  const char *v;
  int ret = 0;

  if (outlen == 0) return 0;
  out[0] = 0;
  if (path == NULL || !path[0] || (text = read_file(path)) == NULL) return 0;
  if (is_ini(path)) {
    char err[256];
    int *where = NULL, nwhere = 0;
    yaml_text = ecat_ini_has_config(text) ? ecat_ini_to_yaml(text, &where, &nwhere, err, sizeof(err)) : NULL;
    free(where);
    free(text);
    if (yaml_text == NULL) return 0;
  } else {
    free(text);     // not an INI file: the component refuses it and says why
    return 0;
  }
  yaml_parser_initialize(&parser);
  yaml_parser_set_input_string(&parser, (const unsigned char *)yaml_text, strlen(yaml_text));
  if (yaml_parser_load(&parser, &doc)) {
    v = scalar(&doc, get(&doc, get(&doc, yaml_document_get_root_node(&doc), "master"), "variant"));
    if (v != NULL && v[0]) {
      snprintf(out, outlen, "%s", v);
      if (strcmp(v, ECAT_VARIANT_USPACE) && strcmp(v, ECAT_VARIANT_KERNEL)) ret = -1;
    }
    yaml_document_delete(&doc);
  }
  yaml_parser_delete(&parser);
  free(yaml_text);
  return ret;
}

const char *ecat_variant_choose(const char *want, int have_uspace, int have_kernel, int kernel_loaded) {
  if (want != NULL && !strcmp(want, ECAT_VARIANT_USPACE)) return have_uspace ? ECAT_VARIANT_USPACE : NULL;
  if (want != NULL && !strcmp(want, ECAT_VARIANT_KERNEL)) return have_kernel ? ECAT_VARIANT_KERNEL : NULL;
  if (have_uspace && have_kernel) return kernel_loaded ? ECAT_VARIANT_KERNEL : ECAT_VARIANT_USPACE;
  if (have_uspace) return ECAT_VARIANT_USPACE;
  if (have_kernel) return ECAT_VARIANT_KERNEL;
  return NULL;
}

const char *ecat_kernel_fork(void *(*lookup)(void *ctx, const char *name), void *ctx) {
  // functions only the fork's libethercat has (1.7.0-rc1 to dev-1.7, 2026-12)
  static const char *const own[] = {"ecrt_slave_config_reinit_done", "ecrt_master_sii_read", "ecrt_master_rescan"};
  size_t i;

  for (i = 0; i < sizeof(own) / sizeof(own[0]); i++)
    if (lookup(ctx, own[i]) != NULL) return own[i];
  return NULL;
}

int ecat_kernel_too_old(const char *path, char *version, size_t versionlen) {
  char line[128];
  int major, minor;
  FILE *f = fopen(path, "r");

  if (f == NULL) return -1;
  if (fgets(line, sizeof(line), f) == NULL) line[0] = 0;
  fclose(f);
  if (sscanf(line, "%d.%d", &major, &minor) != 2) return -1;
  if (version != NULL && versionlen > 0) snprintf(version, versionlen, "%d.%d", major, minor);
  return major < ECAT_KERNEL_MIN_MAJOR || (major == ECAT_KERNEL_MIN_MAJOR && minor < ECAT_KERNEL_MIN_MINOR);
}
