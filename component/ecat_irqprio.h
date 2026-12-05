//
//    The network card's interrupt threads above the servo thread
//    (ecat_irqprio.c).
//
//    This program is free software; you can redistribute it and/or modify
//    it under the terms of the GNU General Public License as published by
//    the Free Software Foundation; either version 2 of the License, or
//    (at your option) any later version.
//

#ifndef ECAT_IRQPRIO_H
#define ECAT_IRQPRIO_H

#define ECAT_IRQPRIO_MAX 64

/// Sets a thread's SCHED_FIFO priority; 0 or -errno.
typedef int (*ecat_setprio_fn)(int pid, int prio, void *arg);

/// The interrupt numbers of a network interface: its MSI vectors
/// (<sysroot>/class/net/<ifname>/device/msi_irqs), or its one line
/// (.../device/irq). Returns how many, up to max.
int ecat_irq_numbers(const char *sysroot, const char *ifname, int *irqs, int max);

/// The kernel threads of those interrupts (comm "irq/<n>-..." under
/// procroot). Returns how many, up to max.
int ecat_irq_threads(const char *procroot, const int *irqs, int n, int *pids, int max);

/// Gives every interrupt thread of ifname the SCHED_FIFO priority prio.
/// *found is the number of threads found; returns the number set, or the
/// first error (-errno) when none could be set.
int ecat_irq_raise(const char *sysroot, const char *procroot, const char *ifname, int prio, ecat_setprio_fn set,
                   void *arg, int *found);

/// ecat_setprio_fn with sched_setscheduler().
int ecat_irq_setprio(int pid, int prio, void *arg);

#endif
