//
//    Unit tests of raising the network card's interrupt threads
//    (ecat_irqprio.c), against a fake /sys and /proc in a temporary
//    directory.
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#define _GNU_SOURCE
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "../ecat_irqprio.h"

static int failures;

#define CHECK(cond)                                                   \
  do {                                                                \
    if (!(cond)) {                                                    \
      printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);          \
      failures++;                                                     \
    }                                                                 \
  } while (0)

static char root[256];

static void mkdirs(const char *rel) {
  char path[512], *p;
  snprintf(path, sizeof path, "%s/%s", root, rel);
  for (p = path + strlen(root) + 1; *p; p++)
    if (*p == '/') {
      *p = 0;
      mkdir(path, 0755);
      *p = '/';
    }
  mkdir(path, 0755);
}

static void put(const char *rel, const char *text) {
  char path[512];
  FILE *f;
  snprintf(path, sizeof path, "%s/%s", root, rel);
  f = fopen(path, "w");
  fputs(text, f);
  fclose(f);
}

static void thread(int pid, const char *comm) {
  char rel[64], text[64];
  snprintf(rel, sizeof rel, "proc/%d", pid);
  mkdirs(rel);
  snprintf(rel, sizeof rel, "proc/%d/comm", pid);
  snprintf(text, sizeof text, "%s\n", comm);
  put(rel, text);
}

static int set_pids[16], set_prios[16], nset, fail_pid;

static int fake_set(int pid, int prio, void *arg) {
  (void)arg;
  if (pid == fail_pid) return -EPERM;
  set_pids[nset] = pid;
  set_prios[nset] = prio;
  nset++;
  return 0;
}

static int was_set(int pid) {
  for (int i = 0; i < nset; i++)
    if (set_pids[i] == pid) return set_prios[i];
  return 0;
}

int main(void) {
  char sys[300], proc[300];
  int irqs[8], found, n;

  snprintf(root, sizeof root, "/tmp/test_irqprio.XXXXXX");
  if (mkdtemp(root) == NULL) return 1;
  snprintf(sys, sizeof sys, "%s/sys", root);
  snprintf(proc, sizeof proc, "%s/proc", root);

  // an igc card: five MSI-X vectors; another card and other interrupts beside it
  mkdirs("sys/class/net/enp2s0/device/msi_irqs");
  for (int i = 133; i <= 137; i++) {
    char rel[64];
    snprintf(rel, sizeof rel, "sys/class/net/enp2s0/device/msi_irqs/%d", i);
    put(rel, "msix\n");
  }
  put("sys/class/net/enp2s0/device/irq", "18\n");
  mkdirs("sys/class/net/eno1/device");
  put("sys/class/net/eno1/device/irq", "18\n");
  mkdirs("proc/self");
  thread(1, "systemd");
  thread(3448, "irq/134-enp2s0-");
  thread(3449, "irq/135-enp2s0-");
  thread(3447, "irq/133-enp2s0");
  thread(3450, "irq/136-s-enp2s");  // a second thread of the same interrupt
  thread(3451, "irq/13-acpi");      // irq 13: a prefix of 133..137, not one of them
  thread(3452, "irq/1340-other");
  thread(900, "irq/18-eno1");
  thread(901, "napi/enp2s0-8");

  n = ecat_irq_numbers(sys, "enp2s0", irqs, 8);
  CHECK(n == 5);  // the MSI vectors, not the legacy line
  n = ecat_irq_numbers(sys, "eno1", irqs, 8);
  CHECK(n == 1 && irqs[0] == 18);  // no MSI: the one line
  CHECK(ecat_irq_numbers(sys, "wlan0", irqs, 8) == 0);
  CHECK(ecat_irq_numbers(sys, "", irqs, 8) == 0);
  CHECK(ecat_irq_numbers(sys, "../x", irqs, 8) == 0);
  CHECK(ecat_irq_numbers(sys, "enp2s0", irqs, 2) == 2);  // cut at max

  // enp2s0: the four threads of its interrupts, at the priority given
  nset = 0;
  fail_pid = 0;
  CHECK(ecat_irq_raise(sys, proc, "enp2s0", 99, fake_set, NULL, &found) == 4);
  CHECK(found == 4 && nset == 4);
  CHECK(was_set(3447) == 99 && was_set(3448) == 99 && was_set(3449) == 99 && was_set(3450) == 99);
  CHECK(was_set(3451) == 0 && was_set(3452) == 0 && was_set(900) == 0 && was_set(901) == 0 && was_set(1) == 0);

  // one refused: the others are still set; all refused: the error
  nset = 0;
  fail_pid = 3448;
  CHECK(ecat_irq_raise(sys, proc, "enp2s0", 99, fake_set, NULL, &found) == 3);
  CHECK(found == 4 && was_set(3448) == 0);
  nset = 0;
  fail_pid = 900;
  CHECK(ecat_irq_raise(sys, proc, "eno1", 99, fake_set, NULL, &found) == -EPERM);
  CHECK(found == 1 && nset == 0);

  // a card whose interrupt has no thread (r8169 asks for none, or no PREEMPT_RT): nothing found
  mkdirs("sys/class/net/enp3s0/device");
  put("sys/class/net/enp3s0/device/irq", "140\n");
  nset = 0;
  fail_pid = 0;
  CHECK(ecat_irq_raise(sys, proc, "enp3s0", 99, fake_set, NULL, &found) == 0);
  CHECK(found == 0 && nset == 0);

  {
    char cmd[300];
    snprintf(cmd, sizeof cmd, "rm -rf '%s'", root);
    if (system(cmd) != 0) printf("could not remove %s\n", root);
  }
  if (failures == 0) printf("test_irqprio: all passed\n");
  return failures != 0;
}
