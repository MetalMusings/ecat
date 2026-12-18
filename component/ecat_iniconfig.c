//
//    ecat: the configuration in the INI file's [ETHERCAT] section.
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

/// @file
/// @brief The [ETHERCAT] section's lines turned into the YAML text of the same
/// configuration (experiment, branch ini-config). ecatsetup/iniconfig.py
/// to_yaml() does the same, line for line: keep the two in step
/// (tests/test_iniconfig.py compares them through tests/ini2yaml).

#include "ecat_iniconfig.h"
#include "ecat_terms.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define SECTION "ETHERCAT"
#define ECAT_INI_FORMAT "1"

typedef struct {
  char *data;
  size_t len, cap;
} str_t;

typedef struct {
  char **v;
  int n, cap;
} strs_t;

typedef struct {
  int n;          // INI line
  strs_t keys, vals;
} items_t;

typedef struct {
  items_t *v;
  int n, cap;
} itemlist_t;

typedef struct {
  int n;
  char *pdo;      // unquoted
  items_t items;
  itemlist_t entries;
} pdo_t;

typedef struct {
  pdo_t *v;
  int n, cap;
} pdolist_t;

enum { L_SETTINGS, L_INIT, L_ENCODERS, L_SERIAL, N_SLAVE_LISTS };
static const char *slave_list_kind[N_SLAVE_LISTS] = {"SETTING", "INIT_CMD", "ENCODER", "SERIAL"};
static const char *slave_list_key[N_SLAVE_LISTS] = {"settings", "init-cmds", "encoders", "serial"};

enum { C_JOINTS, C_NETS, C_PARAMS, C_OLD, N_LCNC_LISTS };
static const char *lcnc_list_kind[N_LCNC_LISTS] = {"JOINT", "NET", "PARAM", "OLD_PIN"};
static const char *lcnc_list_key[N_LCNC_LISTS] = {"joints", "nets", "params", "old-pins"};

typedef struct {
  int n;
  char *name;     // unquoted
  items_t items;
  pdolist_t pdos[2];   // outputs, inputs
  itemlist_t lists[N_SLAVE_LISTS];
} slave_t;

typedef struct {
  const char *kind;
  const char *fields[6];   // "=name": a number, written as it is
  int required;
} kind_t;

static const kind_t kinds[] = {
  {"FORMAT", {"=ecat"}, 1},
  {"MASTER", {NULL}, 0},
  {"SLAVE", {"=position", "name"}, 2},
  {"PDO", {"slave", "dir", "pdo"}, 3},
  {"ENTRY", {"slave", "pdo", "object", "=bits", "type"}, 3},
  {"SETTING", {"slave", "object"}, 1},
  {"INIT_CMD", {"slave"}, 1},
  {"ENCODER", {"slave"}, 1},
  {"SERIAL", {"slave"}, 1},
  {"JOINT", {"=joint", "slave"}, 2},
  {"NET", {"signal"}, 1},
  {"PARAM", {"pin", "=value"}, 2},
  {"OLD_PIN", {"old", "new"}, 1},
  {"LINUXCNC", {NULL}, 0},
};
#define N_KINDS ((int)(sizeof(kinds) / sizeof(kinds[0])))

typedef struct {
  char *err;
  size_t errlen;
  int failed;
  str_t out;
  int *where;
  int nwhere, capwhere;
} ctx_t;

// ---- small helpers ----

static void fail(ctx_t *c, const char *fmt, ...) {
  va_list ap;
  if (c->failed) return;
  c->failed = 1;
  va_start(ap, fmt);
  vsnprintf(c->err, c->errlen, fmt, ap);
  va_end(ap);
}

static void *grow(void *p, int *cap, int need, size_t size) {
  if (need <= *cap) return p;
  int n = *cap ? *cap * 2 : 8;
  while (n < need) n *= 2;
  p = realloc(p, n * size);
  if (p == NULL) abort();
  *cap = n;
  return p;
}

static void str_add(str_t *s, const char *text, size_t len) {
  if (s->len + len + 1 > s->cap) {
    size_t n = s->cap ? s->cap * 2 : 256;
    while (n < s->len + len + 1) n *= 2;
    s->data = realloc(s->data, n);
    if (s->data == NULL) abort();
    s->cap = n;
  }
  memcpy(s->data + s->len, text, len);
  s->len += len;
  s->data[s->len] = 0;
}

static void strs_add(strs_t *s, char *v) {
  s->v = grow(s->v, &s->cap, s->n + 1, sizeof(char *));
  s->v[s->n++] = v;
}

static void strs_free(strs_t *s) {
  int i;
  for (i = 0; i < s->n; i++) free(s->v[i]);
  free(s->v);
}

static void items_free(items_t *it) {
  strs_free(&it->keys);
  strs_free(&it->vals);
}

static void itemlist_free(itemlist_t *l) {
  int i;
  for (i = 0; i < l->n; i++) items_free(&l->v[i]);
  free(l->v);
}

static items_t *itemlist_add(itemlist_t *l, int n) {
  l->v = grow(l->v, &l->cap, l->n + 1, sizeof(items_t));
  memset(&l->v[l->n], 0, sizeof(items_t));
  l->v[l->n].n = n;
  return &l->v[l->n++];
}

static void items_put(items_t *it, const char *k, const char *v) {
  strs_add(&it->keys, strdup(k));
  strs_add(&it->vals, strdup(v));
}

static char *dupn(const char *s, size_t n) {
  char *p = malloc(n + 1);
  if (p == NULL) abort();
  memcpy(p, s, n);
  p[n] = 0;
  return p;
}

static void rtrim(char *s) {
  size_t n = strlen(s);
  while (n > 0 && isspace((unsigned char)s[n - 1])) s[--n] = 0;
}

static char *ltrim(char *s) {
  while (*s && isspace((unsigned char)*s)) s++;
  return s;
}

// ---- the section's lines ----

typedef struct {
  int n;
  char *key, *value;
} line_t;

typedef struct {
  line_t *v;
  int n, cap;
} lines_t;

static void lines_free(lines_t *l) {
  int i;
  for (i = 0; i < l->n; i++) {
    free(l->v[i].key);
    free(l->v[i].value);
  }
  free(l->v);
}

/// The lines of every [ETHERCAT] section, continuations joined (as LinuxCNC
/// joins them), comments left out: iniconfig.section_lines().
static void section_lines(ctx_t *c, const char *text, lines_t *out) {
  const char *p = text;
  int n = 0, start = 0, in_section = 0;
  str_t pending = {NULL, 0, 0};
  int has_pending = 0;

  while (*p) {
    const char *eol = strchr(p, '\n');
    size_t len = eol ? (size_t)(eol - p) : strlen(p);
    char *line = dupn(p, len), *s;
    p += len + (eol ? 1 : 0);
    n++;
    rtrim(line);
    if (has_pending) {
      str_add(&pending, line, strlen(line));
      free(line);
      if (pending.len && pending.data[pending.len - 1] == '\\') {
        pending.data[--pending.len] = 0;
        continue;
      }
      line = pending.data;
      pending.data = NULL;
      pending.len = pending.cap = 0;
      has_pending = 0;
    } else {
      size_t l = strlen(line);
      s = ltrim(line);
      if (l && line[l - 1] == '\\' && in_section && *s && !strchr("#;[", *s)) {
        line[l - 1] = 0;
        str_add(&pending, line, l - 1);
        has_pending = 1;
        start = n;
        free(line);
        continue;
      }
      start = n;
    }
    s = ltrim(line);
    if (!*s || *s == '#' || *s == ';') {
      free(line);
      continue;
    }
    if (*s == '[') {
      char *e = strchr(s, ']');
      in_section = 0;
      if (e != NULL) {
        char *name = s + 1;
        *e = 0;
        name = ltrim(name);
        rtrim(name);
        in_section = !strcmp(name, SECTION);
      }
      free(line);
      continue;
    }
    if (in_section && strchr(s, '=') != NULL) {
      char *eq = strchr(s, '=');
      char *key = dupn(s, eq - s), *value = strdup(ltrim(eq + 1));
      rtrim(key);
      rtrim(value);
      out->v = grow(out->v, &out->cap, out->n + 1, sizeof(line_t));
      out->v[out->n].n = start;
      out->v[out->n].key = key;
      out->v[out->n].value = value;
      out->n++;
    }
    free(line);
  }
  if (has_pending) {
    fail(c, "line %d: the last line ends in a continuation (\\)", start);
    free(pending.data);
  }
}

// ---- one line's fields ----

/// The value split at blanks outside quotes and brackets: iniconfig.tokens().
static void tokens(ctx_t *c, int n, const char *value, strs_t *out) {
  str_t cur = {NULL, 0, 0};
  int depth = 0;
  char quote = 0;
  size_t i, len = strlen(value);
  for (i = 0; i < len; i++) {
    char ch = value[i];
    if (quote) {
      str_add(&cur, &ch, 1);
      if (ch == quote) {
        if (quote == '\'' && i + 1 < len && value[i + 1] == '\'') {
          str_add(&cur, "'", 1);
          i++;
        } else {
          quote = 0;
        }
      } else if (ch == '\\' && quote == '"' && i + 1 < len) {
        str_add(&cur, &value[i + 1], 1);
        i++;
      }
    } else if (ch == '\'' || ch == '"') {
      quote = ch;
      str_add(&cur, &ch, 1);
    } else if (ch == '{' || ch == '[') {
      depth++;
      str_add(&cur, &ch, 1);
    } else if (ch == '}' || ch == ']') {
      if (--depth < 0) {
        fail(c, "line %d: '%c' without its opening bracket", n, ch);
        break;
      }
      str_add(&cur, &ch, 1);
    } else if ((ch == ' ' || ch == '\t') && depth == 0) {
      if (cur.len) strs_add(out, dupn(cur.data, cur.len));
      cur.len = 0;
    } else {
      str_add(&cur, &ch, 1);
    }
  }
  if (!c->failed && quote) fail(c, "line %d: a quote (%c) is not closed", n, quote);
  if (!c->failed && depth) fail(c, "line %d: a bracket is not closed", n);
  if (cur.len) strs_add(out, dupn(cur.data, cur.len));
  free(cur.data);
}

/// A positional text as a YAML scalar: as it is when already quoted.
static char *quote(const char *t) {
  str_t s = {NULL, 0, 0};
  if (t[0] == '\'' || t[0] == '"') return strdup(t);
  str_add(&s, "'", 1);
  for (; *t; t++) {
    if (*t == '\'') str_add(&s, "'", 1);
    str_add(&s, t, 1);
  }
  str_add(&s, "'", 1);
  return s.data;
}

/// A quoted YAML scalar's text (positional fields that name things).
static char *unquote(const char *y) {
  size_t n = strlen(y);
  str_t s = {NULL, 0, 0};
  size_t i;
  if (n >= 2 && y[0] == '\'' && y[n - 1] == '\'') {
    for (i = 1; i + 1 < n; i++) {
      str_add(&s, &y[i], 1);
      if (y[i] == '\'' && y[i + 1] == '\'') i++;
    }
    if (s.data == NULL) return strdup("");
    return s.data;
  }
  if (n >= 2 && y[0] == '"' && y[n - 1] == '"') {
    for (i = 1; i + 1 < n; i++) {
      if (y[i] == '\\' && i + 2 < n) i++;
      str_add(&s, &y[i], 1);
    }
    if (s.data == NULL) return strdup("");
    return s.data;
  }
  return strdup(y);
}

static int key_ok(const char *k) {
  if (!(islower((unsigned char)*k) || isdigit((unsigned char)*k))) return 0;
  for (k++; *k; k++) {
    if (!(islower((unsigned char)*k) || isdigit((unsigned char)*k) || *k == '_' || *k == '-')) return 0;
  }
  return 1;
}

typedef struct {
  strs_t pos_names, pos_vals;   // positional fields as YAML
  items_t kv;
  strs_t extra;                 // NET's pins
} fields_t;

static void fields_free(fields_t *f) {
  strs_free(&f->pos_names);
  strs_free(&f->pos_vals);
  items_free(&f->kv);
  strs_free(&f->extra);
}

static const char *pos_get(fields_t *f, const char *name) {
  int i;
  for (i = 0; i < f->pos_names.n; i++) {
    if (!strcmp(f->pos_names.v[i], name)) return f->pos_vals.v[i];
  }
  return NULL;
}

/// iniconfig._split()
static void split(ctx_t *c, const kind_t *k, int n, const char *value, fields_t *f) {
  strs_t t = {NULL, 0, 0};
  int i, j, nfields = 0;
  while (nfields < 6 && k->fields[nfields] != NULL) nfields++;
  tokens(c, n, value, &t);
  for (i = 0; i < t.n && !c->failed; i++) {
    const char *tok = t.v[i];
    const char *eq = strchr(tok, '=');
    int is_kv = 0;
    if (eq != NULL && eq != tok) {
      const char *q;
      is_kv = 1;
      for (q = tok; q < eq; q++) {
        if (strchr("'\"{}[]", *q)) is_kv = 0;
      }
    }
    if (is_kv) {
      char *key = dupn(tok, eq - tok);
      if (!key_ok(key)) {
        fail(c, "line %d: '%s' is not a key", n, key);
      }
      for (j = 0; j < nfields && !c->failed; j++) {
        const char *fn = k->fields[j][0] == '=' ? k->fields[j] + 1 : k->fields[j];
        if (!strcmp(fn, key)) fail(c, "line %d: %s given twice", n, key);
      }
      for (j = 0; j < f->kv.keys.n && !c->failed; j++) {
        if (!strcmp(f->kv.keys.v[j], key)) fail(c, "line %d: %s given twice", n, key);
      }
      items_put(&f->kv, key, eq + 1);
      free(key);
    } else if (f->kv.keys.n) {
      fail(c, "line %d: '%s' after key=value: the positional fields come first", n, tok);
    } else if (f->pos_names.n < nfields) {
      const char *fn = k->fields[f->pos_names.n];
      if (fn[0] == '=') {
        strs_add(&f->pos_names, strdup(fn + 1));
        strs_add(&f->pos_vals, strdup(tok));
      } else {
        strs_add(&f->pos_names, strdup(fn));
        strs_add(&f->pos_vals, quote(tok));
      }
    } else {
      strs_add(&f->extra, quote(tok));
    }
  }
  strs_free(&t);
  if (c->failed) return;
  if (f->pos_names.n < k->required) {
    fail(c, "line %d: %s needs %d fields", n, k->kind, k->required);
  } else if (f->extra.n && strcmp(k->kind, "NET")) {
    fail(c, "line %d: %s has %d fields before key=value, not %d", n, k->kind, nfields + f->extra.n, nfields);
  }
}

// ---- the YAML text ----

static void emit(ctx_t *c, int n, const char *fmt, ...) {
  char buf[64];
  va_list ap;
  int len;
  va_start(ap, fmt);
  len = vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  if (len >= (int)sizeof(buf)) {
    char *big = malloc(len + 1);
    if (big == NULL) abort();
    va_start(ap, fmt);
    vsnprintf(big, len + 1, fmt, ap);
    va_end(ap);
    str_add(&c->out, big, len);
    free(big);
  } else {
    str_add(&c->out, buf, len);
  }
  str_add(&c->out, "\n", 1);
  c->where = grow(c->where, &c->capwhere, c->nwhere + 1, sizeof(int));
  c->where[c->nwhere++] = n;
}

/// Block mapping lines, the first with "- ": iniconfig._Out.mapping(dash=True).
static void emit_item(ctx_t *c, int indent, items_t *it) {
  int i;
  for (i = 0; i < it->keys.n; i++) {
    if (i == 0) emit(c, it->n, "%*s- %s: %s", indent, "", it->keys.v[i], it->vals.v[i]);
    else emit(c, it->n, "%*s%s: %s", indent + 2, "", it->keys.v[i], it->vals.v[i]);
  }
}

// Lines with ETG's terms: MAINDEVICE and SUBDEVICE, read as MASTER and SLAVE;
// one of them gives the component ETG's terms (ecat_terms.h).
// ecatsetup/iniconfig.py ALIASES: keep in step.
static const char *const renamed_kinds[][2] = {{"MAINDEVICE", "MASTER"}, {"SUBDEVICE", "SLAVE"}};

static const kind_t *find_kind(const char *key) {
  int i;
  for (i = 0; i < (int)(sizeof(renamed_kinds) / sizeof(renamed_kinds[0])); i++) {
    if (!strcmp(renamed_kinds[i][0], key)) {
      key = renamed_kinds[i][1];
      ecat_terms_etg = 1;
    }
  }
  for (i = 0; i < N_KINDS; i++) {
    if (!strcmp(kinds[i].kind, key)) return &kinds[i];
  }
  return NULL;
}

static int index_of(const char **list, int n, const char *key) {
  int i;
  for (i = 0; i < n; i++) {
    if (!strcmp(list[i], key)) return i;
  }
  return -1;
}

static void add_kv(items_t *dst, items_t *src) {
  int i;
  for (i = 0; i < src->keys.n; i++) items_put(dst, src->keys.v[i], src->vals.v[i]);
}

static pdo_t *find_pdo(slave_t *s, const char *pdo) {
  int d, i;
  for (d = 0; d < 2; d++) {
    for (i = 0; i < s->pdos[d].n; i++) {
      if (!strcmp(s->pdos[d].v[i].pdo, pdo)) return &s->pdos[d].v[i];
    }
  }
  return NULL;
}

int ecat_ini_has_config(const char *text) {
  char err[16];
  ctx_t c = {err, sizeof(err), 0, {NULL, 0, 0}, NULL, 0, 0};
  lines_t l = {NULL, 0, 0};
  int i, found = 0;
  section_lines(&c, text, &l);
  for (i = 0; i < l.n; i++) {
    if (find_kind(l.v[i].key) != NULL) found = 1;
  }
  lines_free(&l);
  return found;
}

char *ecat_ini_to_yaml(const char *text, int **where, int *nwhere, char *err, size_t errlen) {
  ctx_t c = {err, errlen, 0, {NULL, 0, 0}, NULL, 0, 0};
  lines_t l = {NULL, 0, 0};
  slave_t *slaves = NULL;
  int nslaves = 0, capslaves = 0;
  items_t master = {0}, lcnc_kv = {0};
  int master_n = 0, lcnc_kv_n = 0;
  itemlist_t lcnc[N_LCNC_LISTS] = {{0}};
  int fmt_n = -1;
  char *fmt = NULL;
  int i, j, d;

  ecat_terms_etg = 0;            // ETG's terms only with their lines

  err[0] = 0;
  section_lines(&c, text, &l);
  for (i = 0; i < l.n && !c.failed; i++) {
    line_t *ln = &l.v[i];
    const kind_t *k;
    fields_t f;
    int li;
    if (!strcmp(ln->key, "CONFIG")) continue;   // the old format's [ETHERCAT]CONFIG
    if ((k = find_kind(ln->key)) == NULL) {
      fail(&c, "line %d: %s is not a key of [" SECTION "]", ln->n, ln->key);
      break;
    }
    memset(&f, 0, sizeof(f));
    split(&c, k, ln->n, ln->value, &f);
    if (c.failed) {
      fields_free(&f);
      break;
    }
    if (!strcmp(k->kind, "FORMAT")) {
      if (fmt != NULL) fail(&c, "line %d: FORMAT given twice", ln->n);
      else {
        fmt = strdup(pos_get(&f, "ecat"));
        fmt_n = ln->n;
      }
    } else if (!strcmp(k->kind, "MASTER") || !strcmp(k->kind, "LINUXCNC")) {
      // key: value lines of master: or linuxcnc:, each with its own INI line
      // (kept before the value: "n<TAB>value")
      items_t *dst = !strcmp(k->kind, "MASTER") ? &master : &lcnc_kv;
      int *first = !strcmp(k->kind, "MASTER") ? &master_n : &lcnc_kv_n;
      if (dst->keys.n == 0) *first = ln->n;
      for (j = 0; j < f.kv.keys.n; j++) {
        size_t sz = strlen(f.kv.vals.v[j]) + 16;
        char *nv = malloc(sz);
        if (nv == NULL) abort();
        snprintf(nv, sz, "%d\t%s", ln->n, f.kv.vals.v[j]);
        strs_add(&dst->keys, strdup(f.kv.keys.v[j]));
        strs_add(&dst->vals, nv);
      }
    } else if (!strcmp(k->kind, "SLAVE")) {
      char *name = unquote(pos_get(&f, "name"));
      for (j = 0; j < nslaves; j++) {
        if (!strcmp(slaves[j].name, name)) {
          fail(&c, ECAT_T("line %d: a slave named %s is on line %d already", "line %d: a SubDevice named %s is on line %d already"), ln->n, name, slaves[j].n);
        }
      }
      if (c.failed) {
        free(name);
      } else {
        slave_t *s;
        slaves = grow(slaves, &capslaves, nslaves + 1, sizeof(slave_t));
        s = &slaves[nslaves++];
        memset(s, 0, sizeof(*s));
        s->n = ln->n;
        s->name = name;
        s->items.n = ln->n;
        items_put(&s->items, "position", pos_get(&f, "position"));
        items_put(&s->items, "name", pos_get(&f, "name"));
        add_kv(&s->items, &f.kv);
      }
    } else if ((li = index_of(lcnc_list_kind, N_LCNC_LISTS, k->kind)) >= 0) {
      items_t *it = itemlist_add(&lcnc[li], ln->n);
      for (j = 0; j < f.pos_names.n; j++) items_put(it, f.pos_names.v[j], f.pos_vals.v[j]);
      if (li == C_NETS) {
        str_t pins = {NULL, 0, 0};
        str_add(&pins, "[", 1);
        for (j = 0; j < f.extra.n; j++) {
          if (j) str_add(&pins, ", ", 2);
          str_add(&pins, f.extra.v[j], strlen(f.extra.v[j]));
        }
        str_add(&pins, "]", 1);
        items_put(it, "pins", pins.data);
        free(pins.data);
      }
      add_kv(it, &f.kv);
    } else {
      char *name = unquote(pos_get(&f, "slave"));
      slave_t *s = NULL;
      for (j = 0; j < nslaves; j++) {
        if (!strcmp(slaves[j].name, name)) s = &slaves[j];
      }
      if (s == NULL) {
        fail(&c, "line %d: no SLAVE line before it names %s", ln->n, name);
      } else if (!strcmp(k->kind, "PDO")) {
        char *dir = unquote(pos_get(&f, "dir"));
        char *pdo = unquote(pos_get(&f, "pdo"));
        int di = !strcmp(dir, "out") ? 0 : !strcmp(dir, "in") ? 1 : -1;
        if (di < 0) {
          fail(&c, "line %d: the direction is out or in, not %s", ln->n, dir);
          free(pdo);
        } else if (find_pdo(s, pdo) != NULL) {
          fail(&c, "line %d: PDO %s of %s is given twice", ln->n, pdo, name);
          free(pdo);
        } else {
          pdo_t *p;
          pdolist_t *pl = &s->pdos[di];
          pl->v = grow(pl->v, &pl->cap, pl->n + 1, sizeof(pdo_t));
          p = &pl->v[pl->n++];
          memset(p, 0, sizeof(*p));
          p->n = ln->n;
          p->pdo = pdo;
          p->items.n = ln->n;
          items_put(&p->items, "pdo", pos_get(&f, "pdo"));
          add_kv(&p->items, &f.kv);
        }
        free(dir);
      } else if (!strcmp(k->kind, "ENTRY")) {
        char *pdo = unquote(pos_get(&f, "pdo"));
        pdo_t *p = find_pdo(s, pdo);
        if (p == NULL) {
          fail(&c, "line %d: no PDO line before it gives PDO %s of %s", ln->n, pdo, name);
        } else {
          static const char *ef[] = {"object", "bits", "type"};
          items_t *it = itemlist_add(&p->entries, ln->n);
          for (j = 0; j < 3; j++) {
            const char *v = pos_get(&f, ef[j]);
            if (v != NULL) items_put(it, ef[j], v);
          }
          add_kv(it, &f.kv);
        }
        free(pdo);
      } else {
        int sl = index_of(slave_list_kind, N_SLAVE_LISTS, k->kind);
        items_t *it = itemlist_add(&s->lists[sl], ln->n);
        for (j = 1; j < 6 && k->fields[j] != NULL; j++) {
          const char *fn = k->fields[j][0] == '=' ? k->fields[j] + 1 : k->fields[j];
          const char *v = pos_get(&f, fn);
          if (v != NULL) items_put(it, fn, v);
        }
        add_kv(it, &f.kv);
      }
      free(name);
    }
    fields_free(&f);
  }

  if (!c.failed) {
    emit(&c, fmt ? fmt_n : 0, "ecat: %s", fmt ? fmt : ECAT_INI_FORMAT);
    if (master.keys.n) {
      emit(&c, master_n, "master:");
      for (j = 0; j < master.keys.n; j++) {
        char *tab = strchr(master.vals.v[j], '\t');
        emit(&c, atoi(master.vals.v[j]), "  %s: %s", master.keys.v[j], tab + 1);
      }
    }
    if (nslaves) emit(&c, slaves[0].n, "slaves:");
    else emit(&c, 0, "slaves: []");
    for (i = 0; i < nslaves; i++) {
      slave_t *s = &slaves[i];
      static const char *dirs[2] = {"outputs", "inputs"};
      emit_item(&c, 0, &s->items);
      if (s->pdos[0].n || s->pdos[1].n) {
        emit(&c, s->n, "  process-data:");
        for (d = 0; d < 2; d++) {
          if (!s->pdos[d].n) continue;
          emit(&c, s->pdos[d].v[0].n, "    %s:", dirs[d]);
          for (j = 0; j < s->pdos[d].n; j++) {
            pdo_t *p = &s->pdos[d].v[j];
            int e;
            emit_item(&c, 4, &p->items);
            emit(&c, p->n, p->entries.n ? "      entries:" : "      entries: []");
            for (e = 0; e < p->entries.n; e++) emit_item(&c, 6, &p->entries.v[e]);
          }
        }
      }
      for (d = 0; d < N_SLAVE_LISTS; d++) {
        int e;
        if (!s->lists[d].n) continue;
        emit(&c, s->lists[d].v[0].n, "  %s:", slave_list_key[d]);
        for (e = 0; e < s->lists[d].n; e++) emit_item(&c, 2, &s->lists[d].v[e]);
      }
    }
    {
      int any = lcnc_kv.keys.n > 0, first = lcnc_kv.keys.n ? lcnc_kv_n : 1 << 30;
      for (d = 0; d < N_LCNC_LISTS; d++) {
        if (lcnc[d].n) {
          any = 1;
          if (lcnc[d].v[0].n < first) first = lcnc[d].v[0].n;
        }
      }
      if (any) {
        emit(&c, first, "linuxcnc:");
        for (d = 0; d < N_LCNC_LISTS; d++) {
          int e;
          if (!lcnc[d].n) continue;
          emit(&c, lcnc[d].v[0].n, "  %s:", lcnc_list_key[d]);
          for (e = 0; e < lcnc[d].n; e++) emit_item(&c, 2, &lcnc[d].v[e]);
        }
        for (j = 0; j < lcnc_kv.keys.n; j++) {
          char *tab = strchr(lcnc_kv.vals.v[j], '\t');
          emit(&c, atoi(lcnc_kv.vals.v[j]), "  %s: %s", lcnc_kv.keys.v[j], tab + 1);
        }
      }
    }
  }

  for (i = 0; i < nslaves; i++) {
    slave_t *s = &slaves[i];
    free(s->name);
    items_free(&s->items);
    for (d = 0; d < 2; d++) {
      for (j = 0; j < s->pdos[d].n; j++) {
        free(s->pdos[d].v[j].pdo);
        items_free(&s->pdos[d].v[j].items);
        itemlist_free(&s->pdos[d].v[j].entries);
      }
      free(s->pdos[d].v);
    }
    for (d = 0; d < N_SLAVE_LISTS; d++) itemlist_free(&s->lists[d]);
  }
  free(slaves);
  for (d = 0; d < N_LCNC_LISTS; d++) itemlist_free(&lcnc[d]);
  items_free(&master);
  items_free(&lcnc_kv);
  free(fmt);
  lines_free(&l);

  if (c.failed) {
    free(c.out.data);
    free(c.where);
    return NULL;
  }
  *where = c.where;
  *nwhere = c.nwhere;
  return c.out.data;
}
