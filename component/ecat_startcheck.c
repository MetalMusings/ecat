//
//  The start check, see ecat_startcheck.h.
//

#include "ecat_startcheck.h"
#include "ecat_terms.h"

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>

static void say(ecat_report_t report, void *arg, int level, const char *fmt, ...) {
  char text[1024];  // room for two PDO lists of 160 and the advice
  va_list ap;

  va_start(ap, fmt);
  vsnprintf(text, sizeof(text), fmt, ap);
  va_end(ap);
  report(level, text, arg);
}

static const char *or_unknown(const char *s) {
  return (s != NULL && s[0]) ? s : ECAT_T("a slave", "a SubDevice");
}

int ecat_startcheck_compare(const ecat_expect_t *expect, int n_expect, const ecat_found_t *found, int n_found,
    ecat_report_t report, void *arg) {
  int errors = 0, highest = -1, i;

  for (i = 0; i < n_expect; i++) {
    const ecat_expect_t *e = &expect[i];
    if (e->position > highest) highest = e->position;
    if (e->position < 0 || e->position >= n_found) {
      say(report, arg, ECAT_CHECK_ERROR,
          ECAT_T("slave %d (%s, %s) is not on the bus: the bus has %d slave%s", "SubDevice %d (%s, %s) is not on the bus: the bus has %d SubDevice%s"), e->position, e->name,
          or_unknown(e->device), n_found, n_found == 1 ? "" : "s");
      errors++;
      continue;
    }
    const ecat_found_t *f = &found[e->position];
    if (f->vid != e->vid || f->pid != e->pid) {
      say(report, arg, ECAT_CHECK_ERROR,
          ECAT_T("slave %d is %s (vendor 0x%08X, product 0x%08X); the configuration expects %s there "
          "(vendor 0x%08X, product 0x%08X) as %s", "SubDevice %d is %s (vendor 0x%08X, product 0x%08X); the configuration expects %s there "
          "(vendor 0x%08X, product 0x%08X) as %s"),
          e->position, or_unknown(f->name), f->vid, f->pid, or_unknown(e->device), e->vid, e->pid, e->name);
      errors++;
    } else if (e->revision != 0 && f->revision != e->revision) {
      say(report, arg, ECAT_CHECK_WARN,
          ECAT_T("slave %d (%s) has revision 0x%08X, the configuration was made with 0x%08X; "
          "check it with EtherCAT Setup if the slave behaves differently", "SubDevice %d (%s) has revision 0x%08X, the configuration was made with 0x%08X; "
          "check it with EtherCAT Setup if the SubDevice behaves differently"),
          e->position, e->name, f->revision, e->revision);
    }
  }
  if (n_found > highest + 1) {
    say(report, arg, ECAT_CHECK_INFO, ECAT_T("the bus has %d slaves; slave %d%s is not in the configuration and stays unused", "the bus has %d SubDevices; SubDevice %d%s is not in the configuration and stays unused"),
        n_found, highest + 1, n_found > highest + 2 ? " and later" : "");
  }
  return errors;
}

// The value of a shell-style assignment, without quotes and blanks.
static void value_of(const char *p, char *out, int len) {
  int n = 0;

  while (*p == ' ' || *p == '\t') p++;
  while (*p && *p != '\n' && *p != '#' && n < len - 1) {
    if (*p != '"' && *p != '\'' && *p != ' ' && *p != '\t' && *p != '\r') out[n++] = *p;
    p++;
  }
  out[n] = 0;
}

int ecat_kernel_master_uses(const char *conf_text, const char *ifname, const char *mac, char *what, int what_len) {
  const char *line = conf_text;

  while (line != NULL && *line) {
    const char *p = line, *eq;
    char key[64], value[128];
    int n = 0;

    while (*p == ' ' || *p == '\t') p++;
    eq = strchr(p, '=');
    if (*p != '#' && eq != NULL && (strchr(p, '\n') == NULL || eq < strchr(p, '\n'))) {
      while (p < eq && n < (int)sizeof(key) - 1 && !isspace((unsigned char)*p)) key[n++] = *p++;
      key[n] = 0;
      // MASTER0_DEVICE, MASTER1_DEVICE, ... and their _BACKUP
      if (!strncmp(key, "MASTER", 6) && isdigit((unsigned char)key[6]) &&
          (strstr(key, "_DEVICE") != NULL || strstr(key, "_BACKUP") != NULL)) {
        value_of(eq + 1, value, sizeof(value));
        if (value[0] && (!strcmp(value, ifname) || (mac != NULL && !strcasecmp(value, mac)) ||
                            !strcasecmp(value, "ff:ff:ff:ff:ff:ff"))) {
          if (what != NULL && what_len > 0) snprintf(what, what_len, "%s=%s", key, value);
          return 1;
        }
      }
    }
    line = strchr(line, '\n');
    if (line != NULL) line++;
  }
  return 0;
}

int ecat_ref_clock_choice(const int *position, const int *has_dc, int n) {
  int i, best = -1;
  for (i = 0; i < n; i++) {
    if (has_dc[i] && (best < 0 || position[i] < position[best])) best = i;
  }
  return best;
}

// "0x1600 (0x6040:00 16, 0x607A:00 32)", the PDOs of one sync manager
static void pdo_list(char *out, int len, const ecat_pdo_t *p, int n, int sm) {
  int used = 0, first = 1, i, j;

  out[0] = 0;
  for (i = 0; i < n && used < len - 1; i++) {
    if (p[i].sm != sm) continue;
    used += snprintf(out + used, len - used, "%s0x%04X (", first ? "" : ", ", p[i].index);
    for (j = 0; j < p[i].n_entries && used < len - 1; j++)
      used += snprintf(out + used, len - used, "%s0x%04X:%02X %d", j ? ", " : "", p[i].entries[j].index,
          p[i].entries[j].subindex, p[i].entries[j].bits);
    if (used < len - 1) used += snprintf(out + used, len - used, ")");
    first = 0;
  }
  if (first) snprintf(out, len, "none");
}

static int same_sm(const ecat_pdo_t *want, int n_want, const ecat_pdo_t *have, int n_have, int sm) {
  int i = 0, j = 0, k;

  for (;;) {
    while (i < n_want && want[i].sm != sm) i++;
    while (j < n_have && have[j].sm != sm) j++;
    if (i >= n_want || j >= n_have) return i >= n_want && j >= n_have;
    if (want[i].index != have[j].index || want[i].n_entries != have[j].n_entries) return 0;
    for (k = 0; k < want[i].n_entries; k++) {
      const ecat_pdo_entry_t *a = &want[i].entries[k], *b = &have[j].entries[k];
      if (a->index != b->index || a->bits != b->bits || (a->index != 0 && a->subindex != b->subindex)) return 0;
    }
    i++;
    j++;
  }
}

int ecat_startcheck_own_pdos(int position, const char *name, const ecat_pdo_t *want, int n_want,
    const ecat_pdo_t *have, int n_have, ecat_report_t report, void *arg) {
  int errors = 0, seen[256] = {0}, i;
  char w[160], h[160];

  for (i = 0; i < n_want; i++) {
    int sm = want[i].sm;
    if (seen[sm]) continue;
    seen[sm] = 1;
    if (same_sm(want, n_want, have, n_have, sm)) continue;
    pdo_list(w, sizeof(w), want, n_want, sm);
    pdo_list(h, sizeof(h), have, n_have, sm);
    say(report, arg, ECAT_CHECK_ERROR,
        ECAT_T("slave %d (%s) runs on its own PDO mapping (configure-pdos: false), but on SM%d it has %s "
        "where the file has %s: in EtherCAT Setup, choose the slave's PDOs on its Process data card, so that ecat "
        "writes them at every start (taking the slave's own again is not advised: it can change at a power-off)", "SubDevice %d (%s) runs on its own PDO mapping (configure-pdos: false), but on SM%d it has %s "
        "where the file has %s: in EtherCAT Setup, choose the SubDevice's PDOs on its Process data card, so that ecat "
        "writes them at every start (taking the SubDevice's own again is not advised: it can change at a power-off)"),
        position, name, sm, h, w);
    errors++;
  }
  return errors;
}
