//
//    The network card's interrupt threads above the servo thread.
//
//    On PREEMPT_RT every interrupt runs in a kernel thread irq/<n>-<name> at
//    SCHED_FIFO 50. With the master's irq-cpu on the servo thread's CPU those
//    threads share the CPU with the servo thread, which LinuxCNC runs at a
//    higher priority (98): a frame that comes back while the servo thread
//    runs waits until the servo thread is done, and at a short period that
//    is a lost cycle. Measured 2026-12-05 on an N100 at 125 us (igc): the
//    longest round trip 143 -> 89 us and no lost cycle with the threads at
//    99. docs/development.md, "A late frame".
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#include "ecat_irqprio.h"

#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int add(int *irqs, int n, int max, int irq) {
  for (int i = 0; i < n; i++)
    if (irqs[i] == irq) return n;
  if (n < max) irqs[n++] = irq;
  return n;
}

int ecat_irq_numbers(const char *sysroot, const char *ifname, int *irqs, int max) {
  char path[512];
  int n = 0;
  DIR *d;
  FILE *f;

  if (ifname == NULL || ifname[0] == 0 || strchr(ifname, '/') != NULL) return 0;
  snprintf(path, sizeof path, "%s/class/net/%s/device/msi_irqs", sysroot, ifname);
  if ((d = opendir(path)) != NULL) {
    struct dirent *e;
    while ((e = readdir(d)) != NULL)
      if (isdigit((unsigned char)e->d_name[0])) n = add(irqs, n, max, atoi(e->d_name));
    closedir(d);
  }
  if (n > 0) return n;
  snprintf(path, sizeof path, "%s/class/net/%s/device/irq", sysroot, ifname);
  if ((f = fopen(path, "r")) != NULL) {
    int irq;
    if (fscanf(f, "%d", &irq) == 1 && irq > 0) n = add(irqs, n, max, irq);
    fclose(f);
  }
  return n;
}

int ecat_irq_threads(const char *procroot, const int *irqs, int n, int *pids, int max) {
  char path[512], comm[64];
  int k = 0;
  DIR *d = opendir(procroot);
  struct dirent *e;

  if (d == NULL) return 0;
  while (k < max && (e = readdir(d)) != NULL) {
    FILE *f;
    int irq, len;
    if (!isdigit((unsigned char)e->d_name[0])) continue;
    snprintf(path, sizeof path, "%s/%s/comm", procroot, e->d_name);
    if ((f = fopen(path, "r")) == NULL) continue;
    comm[0] = 0;
    if (fgets(comm, sizeof comm, f) == NULL) comm[0] = 0;
    fclose(f);
    // "irq/<n>-<name>", and on some interrupts a second thread "irq/<n>-s-<name>"
    if (sscanf(comm, "irq/%d-%n", &irq, &len) != 1 || len == 0) continue;
    for (int i = 0; i < n; i++)
      if (irqs[i] == irq) {
        pids[k++] = atoi(e->d_name);
        break;
      }
  }
  closedir(d);
  return k;
}

int ecat_irq_raise(const char *sysroot, const char *procroot, const char *ifname, int prio, ecat_setprio_fn set,
                   void *arg, int *found) {
  int irqs[ECAT_IRQPRIO_MAX], pids[ECAT_IRQPRIO_MAX];
  int n = ecat_irq_numbers(sysroot, ifname, irqs, ECAT_IRQPRIO_MAX);
  int k = n > 0 ? ecat_irq_threads(procroot, irqs, n, pids, ECAT_IRQPRIO_MAX) : 0;
  int done = 0, err = 0;

  *found = k;
  for (int i = 0; i < k; i++) {
    int ret = set(pids[i], prio, arg);
    if (ret == 0)
      done++;
    else if (err == 0)
      err = ret;
  }
  return done > 0 || err == 0 ? done : err;
}

int ecat_irq_setprio(int pid, int prio, void *arg) {
  struct sched_param sp;
  (void)arg;
  memset(&sp, 0, sizeof sp);
  sp.sched_priority = prio;
  return sched_setscheduler(pid, SCHED_FIFO, &sp) == 0 ? 0 : -errno;
}
