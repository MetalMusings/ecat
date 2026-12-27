# Getting started

ecat connects LinuxCNC's HAL to EtherCAT slaves. It has two parts:

- **`ecat`**, a HAL component that runs the EtherCAT master inside LinuxCNC and
  gives each slave's inputs, outputs and drive functions as HAL pins;
- **EtherCAT Setup** (`ecatsetup`), the configuration program: it reads the bus,
  proposes and checks the configuration, tests the slaves, and writes the result
  into the LinuxCNC configuration.

ecat works with two EtherCAT masters:

- **IgH's kernel master**, the traditional one: a kernel module and a service
  that keep running beside LinuxCNC. This page describes installation and use
  with it.
- **The userspace master** (`linuxcnc-ethercat-uspace`), developed with ecat: it
  runs inside LinuxCNC only. What differs is in [With the userspace
  master](#with-the-userspace-master).

ecat is experimental. Try it on a machine that already works, keeping your
LinuxCNC configurations. Every step can be undone.

Next:

- [EtherCAT Setup](ecatsetup.md): the window, the workbench, writing into
  LinuxCNC, troubleshooting.
- [What the slaves give in
  LinuxCNC](ecatsetup.md#what-the-slaves-give-in-linuxcnc): the HAL pins of each
  kind of slave.
- [Reference](reference.md): the configuration format and every command-line
  option.

## What gets installed, and what does not change

| Package | Files | |
|---|---|---|
| `linuxcnc-ecat` | `/usr/lib/linuxcnc/modules/ecat.so` (with `ecat_kernel.so` and `ecat_uspace.so`, one per master), `/usr/bin/ecatsetup`, `/usr/bin/ecat-take-down`, the Python package `ecatsetup`, documents in `/usr/share/doc/linuxcnc-ecat/` | The `ecat` HAL component and EtherCAT Setup. |

The package does **not**:

- touch your LinuxCNC configurations, `ethercat.service`, `/etc/ethercat.conf`,
  the kernel or the network configuration;
- load or start anything: `ecat` loads only from a HAL file with `loadrt ecat`;
- conflict with `lcec`: the component is called `ecat`.

EtherCAT Setup keeps a few files of its own:

- `~/.config/ecatsetup/`: the ESI folders you gave, your device files;
- `~/.local/state/ecatsetup/drive-limits.json`: only while a drive test has
  written limits to a drive;
- `/dev/shm/ecat-events`: the event log, gone at the next boot.

## Install

Requirements:

- Debian 12 or 13.
- LinuxCNC 2.9 (2.9.4 or newer) or 2.10 (2.10.0~pre2 or newer). A `2.10.0~pre1`
  predates 2.10's HAL API change: ecat does not load in it ("HAL: ERROR:
  component -1 not found").
- IgH's kernel master 1.7 or newer, installed and running. Install and set it up
  as [IgH's documentation](https://gitlab.com/etherlab.org/ethercat) describes.
  ecat uses the master as it is and changes none of its settings.
  Do not use the IgH master from linuxcnc-ethercat
  (github.com/linuxcnc-ethercat/ethercat): ecat refuses it.

### The network card

Give the kernel master the IgH driver of your card. Set it in
`/etc/ethercat.conf` without `ec_`, for example `DEVICE_MODULES="igc"` for
`ec_igc`:

- Intel i225/i226: `ec_igc`.
- Intel i210/i211: `ec_igb`.
- Realtek RTL8111/8168: `ec_r8169`.
- A card without an IgH driver: `ec_generic`, tuned after each start
  ([Tuning `ec_generic`](ecatsetup.md#tuning-ec_generic-ighs-kernel-master);
  [why it helps](ecatsetup.md#why-the-cards-work-belongs-on-the-servo-threads-cpu)).

With `ec_generic` on a Realtek card, in this order:

1. `r8169`, tuned.
2. `r8168` (Debian's `r8168-dkms`), not tuned: turn-around 2 cycles only. Switch
   EEE off (`ethtool --set-eee <card> eee off`).

Do not use `ec_generic` with `r8169` untuned.

This is a general advice from one computer and one bus; yours can differ.
Measure your own on the *Real-time* tab ([Real-time
timing](ecatsetup.md#real-time-timing), [Servo period
check](ecatsetup.md#servo-period-check)).
The measurements behind this advice: [Network drivers on the kernel
master](measurements.md#network-drivers-on-the-kernel-master-2026-12-27).

### Install ecat

Check that the kernel master sees the slaves (in PREOP):

```
ethercat slaves
```

Then install ecat for your LinuxCNC ([README](../README.md#install) says where
to download).

**LinuxCNC 2.9 as a package** (Debian 13's own `linuxcnc-uspace`, or
linuxcnc.org's on Debian 12 or 13). Install the package with `+lcnc2.9` in its
name:

```
sudo apt install ./linuxcnc-ecat_*+lcnc2.9~debian13_amd64.deb
```

- It puts `ecat.so` in `/usr/lib/linuxcnc/modules` and `ecatsetup` in
  `/usr/bin`.
- The status bar shows which LinuxCNC EtherCAT Setup works with.
- 2.9's HAL names take 47 characters instead of 55: `ecatsetup --check` names a
  pin that is too long.
- 2.9's integer pins have 32 bits: a 64-bit entry is proposed as a `real` pin,
  and 32-bit counters are not extended ([which
  LinuxCNC](ecatsetup.md#which-linuxcnc)).

**LinuxCNC 2.10 built run-in-place** (2.10 has no packages yet). Unpack the
archive for your Debian and run its installer:

```
tar xzf ecat-rip-*-debian13.tar.gz
cd ecat-rip-*-debian13
./install
```

- `./install` finds your run-in-place tree (`~/src/linuxcnc*`, or `--rip DIR`),
  puts `ecat.so` in its `rtlib` and `ecatsetup` in `~/.local/bin`.
- `ecatsetup` reads the tree's `rip-environment` itself for what it starts.
- `ecat.so` is built against one LinuxCNC, named in the release notes and in
  `BUILD-INFO`. The installer **refuses to install if your HAL headers differ**:
  a different HAL API could crash a machine. Use the release's LinuxCNC, or
  build ecat for yours ([Developing ecat](development.md#build-and-test)).
- It never touches your configurations. `./install --uninstall` removes it.

**LinuxCNC 2.10 as a package** (once 2.10 has Debian packages). Install the
package without `+lcnc2.9` in its name:

```
sudo apt install ./linuxcnc-ecat_*~debian13_amd64.deb
```

To remove ecat: `./install --uninstall` (run-in-place), or

```
sudo apt remove linuxcnc-ecat
```

## Try it in steps, from the safest

**1. Without a bus.** Nothing is read from the bus and nothing can move.

```
ecatsetup --gui
ecatsetup --check path/to/machine.ini
ecatsetup --import path/to/ethercat-conf.xml --ini machine.ini --write /tmp/ethercat.ini
```

- The window opens on the *Start* tab ([the window](ecatsetup.md#the-window)).
- *Step-by-step guide* leads to a running machine, one step and one page at a
  time ([the guide](ecatsetup.md#the-guide)).
- The window starts in the simple view; *Advanced* shows everything ([the two
  views](ecatsetup.md#the-simple-and-the-advanced-view)).
- `--import` turns an lcec XML file into an INI file of the bus alone
  (`[ETHERCAT]`); `--check` checks one ([file
  format](reference.md#the-configuration)).

**2. Reading the bus.** Start the kernel master if it is not running, and open
the window:

```
sudo systemctl start ethercat
ecatsetup --gui
```

When no master answers, the window shows `sudo systemctl start ethercat` and
runs it once you confirm. The header's *Master (kernel)* shows which master the
window uses.

Get the **ESI files** of your devices before you read the bus:

- They are the XML files each vendor publishes, on its web site or with the
  device.
- They give the PDOs to choose from, the vendor's PDO sets, the DC modes, and
  the names and ranges of the settings. They are not required.
- Put them in a folder (one per vendor is fine) and choose it with *File > Add
  ESI files...* ([ESI files](ecatsetup.md#esi-files)).

This step only reads.

**3a. A configuration of its own, to try the bus in.** Use it when you have no
LinuxCNC configuration yet, or one you do not want to touch.

1. After reading the bus, click *Make a configuration to try...* (the guide's
   step *Machine*, or the *LinuxCNC* tab).
2. It makes `~/linuxcnc/configs/ecat-try` (or a folder you choose): AXIS, one
   axis per drive in bus order, scales guessed, slow, e-stop only in the
   program.
3. Click *Start LinuxCNC* (Start tab). Home (nothing moves), then jog each axis
   a little: check the axis, the direction and the distance, and correct what is
   wrong.
4. Close AXIS to give the bus back to the workbench, and go back and forth as
   needed ([a configuration to try the bus
   in](ecatsetup.md#a-configuration-to-try-the-bus-in)).

Use the workbench (step 4) first if a drive has never moved.

**3b. Writing into a copy of your configuration.** Work on a copy, never on the
configuration that runs your machine:

```
cp -r ~/linuxcnc/configs/mymachine ~/linuxcnc/configs/mymachine-ecat
ecatsetup --gui --ini ~/linuxcnc/configs/mymachine-ecat/mymachine.ini
```

The *LinuxCNC* tab shows what it writes before it writes, and keeps each changed
file as `.bak`:

- the bus in the INI file's `[ETHERCAT]`, `ecatsetup-load.hal`, `ecatsetup.hal`,
  the other INI changes;
- the lines of your HAL files that stand in for hardware (the simulation's,
  lcec's), commented out. Your other lines stay and apply.

A copy with an `ethercat.yaml` from an earlier ecat is offered into its INI file
when you open it ([a configuration with
ethercat.yaml](ecatsetup.md#a-configuration-with-ethercatyaml)). [Writing into
LinuxCNC](ecatsetup.md#writing-the-configuration-into-linuxcnc) describes what
is written and how your HAL files are checked.

**4. The workbench.** It runs the `ecat` component in `halrun` without LinuxCNC
and shows the slaves' pins live.

- Its servo period is the INI file's `SERVO_PERIOD`. Without a machine
  configuration, type it on the *Master* page (1 ms until then).
- Stop LinuxCNC first. The kernel master keeps running: the workbench takes the
  slaves to OP, and back to PREOP when it stops.
- Read and set the inputs and outputs of I/O slaves.
- A drive moves only while you hold a button. The workbench sets limits in the
  drive and puts them back afterwards.

Before you move a drive:

- keep the emergency stop within reach and the axis away from its ends;
- set the scale (counts per mm) first;
- check what the drive's homing method (`0x6098`) does before you use *Home*:
  only method 35 leaves the axis where it is;
- read [the workbench](ecatsetup.md#the-workbench).

**5. In LinuxCNC.** Only now run the copy of your configuration.

- Start with the machine unable to do harm: no power to the axes, spindle or
  torch off.
- *Watch LinuxCNC* (*LinuxCNC* tab) shows the pins live in *Run* (Bus tab).
  Nothing moves from the window.
- If something is wrong, use *Diagnose* (Bus tab, the master chosen), the event
  log and *Save report...* for what to send when you ask for help ([event
  log](ecatsetup.md#event-log-and-report)). The report includes the kernel
  master's messages from the kernel log.

## Going back

- Your own configuration was never changed: delete the copy.
- The kernel master was never changed: it runs as before.
- Package: `sudo apt remove linuxcnc-ecat`.
- A drive left with a limit from an interrupted drive test: the next `ecatsetup`
  start offers to write the drive's own values back, from
  `~/.local/state/ecatsetup/drive-limits.json`.
- Settings and device files: remove `~/.config/ecatsetup/`.

## When something does not work

The usual causes:

- the kernel master not running, or on the wrong card (see IgH's documentation);
- two masters on one network card.

To find the cause:

- When the kernel master does not answer, the window names what is wrong with
  it ([When IgH's kernel master does not
  answer](ecatsetup.md#when-ighs-kernel-master-does-not-answer)).
- Bus tab, the master chosen, *Diagnose*: the usual symptoms and what they come
  from.
- `ecatsetup --diagnose`: why each slave is not in OP.
- [Troubleshooting a slave](ecatsetup.md#troubleshooting-a-slave): step by step.

## With the userspace master

The userspace master runs inside LinuxCNC (or the workbench) only: no kernel
module, no service, nothing starts at boot. Everything above applies, except:

**Install** `linuxcnc-ethercat-uspace` 1.7 or newer from the master's
[releases](https://github.com/MetalMusings/ethercat/releases), before ecat. Use
1.9 or newer for a servo period under 1 ms ([The master's own traffic at short
periods](ecatsetup.md#the-masters-own-traffic-at-short-periods)).

```
sudo apt install ./linuxcnc-ethercat-uspace_*_amd64.deb
```

It installs `/opt/linuxcnc-ethercat-uspace/` (the master, its tool, headers) and
`/usr/bin/ethercat-uspace`. Remove it with `sudo apt remove
linuxcnc-ethercat-uspace`.

**The network card.** Use an Intel card with XDP (igb, igc: transport
`xdp-native`). On a Realtek card set *Network card's interrupts* (`irq-cpu`) to
the servo thread's CPU ([A card whose interrupt has no
thread](ecatsetup.md#a-card-whose-interrupt-has-no-thread)).

**One master per network card.** Stop the kernel master on that card first;
`ecat` refuses to start while the kernel master has it. With two cards, give
each master its own.

**Reading the bus** (step 2). Start the master on the card the slaves are on
(`ip link`), or let the window offer the command:

```
sudo systemctl stop ethercat                  # only if a kernel master runs on the card
sudo ethercat-uspace start -- -i enp2s0
ethercat-uspace slaves
ecatsetup --gui
```

To go back afterwards:

```
sudo ethercat-uspace stop
sudo systemctl start ethercat                 # only if you stopped it above
```

**The workbench and LinuxCNC** (steps 4 and 5) take the bus over from the idle
master and give it back when they stop.

**Both masters installed.** The configuration chooses: the Master page's
*EtherCAT master* ([master: variant](reference.md#master)). Switching shows the
commands and runs none.

**When something does not work**, also check that the network card has XDP;
without it, use the transport `raw`. [Starting the
master](ecatsetup.md#starting-the-master) has the details.
