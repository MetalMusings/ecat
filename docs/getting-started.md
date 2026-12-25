# Getting started

ecat is experimental. This is for trying it on a machine that already
works, with LinuxCNC configurations and perhaps another EtherCAT master
that you want to keep. Everything below can be undone.

Where to go next: [EtherCAT Setup](ecatsetup.md) for the program (its
window, the workbench, writing into LinuxCNC, troubleshooting) and
[What the slaves give in LinuxCNC](ecatsetup.md#what-the-slaves-give-in-linuxcnc) for what
each kind of slave gives you in HAL; the [reference](reference.md) has the
configuration file's format and every command-line option.

## What gets installed, and what does not change

| Package | Files | |
|---|---|---|
| `linuxcnc-ethercat-uspace` | `/opt/linuxcnc-ethercat-uspace/` (the master, its tool, headers), `/usr/bin/ethercat-uspace` | The userspace master. Not a service: nothing starts by itself. |
| `linuxcnc-ecat` | `/usr/lib/linuxcnc/modules/ecat.so`, `/usr/bin/ecatsetup`, `/usr/bin/ecat-take-down`, the Python package `ecatsetup`, documents in `/usr/share/doc/linuxcnc-ecat/` | The `ecat` HAL component and EtherCAT Setup. |

The packages do **not**:

- touch your LinuxCNC configurations, `ethercat.service`, the kernel
  master, the kernel or the network configuration;
- load or start anything: `ecat` is loaded only by a HAL file that says
  `loadrt ecat`, and the master runs only inside LinuxCNC, on the
  workbench of `ecatsetup`, or when you start it yourself;
- conflict with the kernel master or with `lcec`: the component is called
  `ecat`, and the two masters are separate installs.

One thing to know:

- **Only one master can use a network interface at a time.** The kernel
  master (`sudo systemctl stop ethercat`) must be stopped while ecat's
  master runs on the same interface, and `ecat` refuses to start while
  the kernel master has it. With two network cards, give ecat the one
  your kernel master does not use.

The program keeps a little of its own, all in your home directory:
`~/.config/ecatsetup/` (the ESI folders you gave, your device files),
`~/.local/state/ecatsetup/drive-limits.json` (only while a drive test has
written limits to a drive), and `/dev/shm/ecat-events` (the event log,
gone at the next boot).

## Install

ecat needs LinuxCNC 2.9 (2.9.4 or newer) or 2.10 (2.10.0~pre2 or newer: a
`2.10.0~pre1` is from before 2.10's HAL API change, and ecat does not load in
it, "HAL: ERROR: component -1 not found"), and an EtherCAT master: the userspace master
`linuxcnc-ethercat-uspace` (1.7 or newer, from the
[releases](https://github.com/MetalMusings/ethercat/releases) of the master;
1.9 or newer at a servo period under 1 ms, see
[The master's own traffic at short periods](ecatsetup.md#the-masters-own-traffic-at-short-periods)),
or IgH's kernel master, 1.6 or newer, if the computer already has one set up
(`libethercat` and `ethercat.service`, such as EtherLab's packages; ecat
uses it as it is and changes none of its settings). Both are for Debian 12
or 13. With both installed, the configuration chooses (the Master page's
*EtherCAT master*). Install the userspace master first, unless IgH's is used:

```
sudo apt install ./linuxcnc-ethercat-uspace_*_amd64.deb
```

Then ecat, one of three ways ([README](../README.md#install) says where to
download):

**LinuxCNC 2.9 as a package** (Debian 13's own `linuxcnc-uspace`, or
linuxcnc.org's on Debian 12 or 13). Install the package with `+lcnc2.9` in its
name, for your Debian:

```
sudo apt install ./linuxcnc-ecat_*+lcnc2.9~debian13_amd64.deb
```

It puts `ecat.so` in `/usr/lib/linuxcnc/modules` and `ecatsetup` in
`/usr/bin`. EtherCAT Setup sees that it works with 2.9 (the status bar says
which LinuxCNC): 2.9's integer pins have 32 bits, so it proposes a 64-bit
entry as a `real` pin and does not extend 32-bit counters
([which LinuxCNC](ecatsetup.md#which-linuxcnc)).

**LinuxCNC 2.10 built run-in-place** (there are no 2.10 packages yet). Unpack
`ecat-rip-<version>-debian13.tar.gz` (or `-debian12`) and run its installer:

```
tar xzf ecat-rip-*-debian13.tar.gz
cd ecat-rip-*-debian13
./install
```

`./install` finds your run-in-place tree (`~/src/linuxcnc*`, or `--rip DIR`),
puts `ecat.so` in its `rtlib`, and puts `ecatsetup` in `~/.local/bin` (it reads the
tree's `rip-environment` itself for what it starts, so you do not have to).
`ecat.so` is built against one LinuxCNC, named in the release notes and in
`BUILD-INFO`. The installer compares the HAL headers of your tree with those it
was built against and **refuses to install if they differ**, since a different
HAL API could crash a machine; it then says what to do: use the LinuxCNC of
the release, or build ecat for yours
([Developing ecat](development.md#build-and-test)). It never touches your
configurations. `./install --uninstall` takes it away again.

**LinuxCNC 2.10 as a package** (when 2.10 has Debian packages). Install the
package without `+lcnc2.9` in its name:

```
sudo apt install ./linuxcnc-ecat_*~debian13_amd64.deb
```

To remove ecat again: `./install --uninstall` (run-in-place), or

```
sudo apt remove linuxcnc-ecat linuxcnc-ethercat-uspace
```

## Try it in steps, from the safest

**1. Without a bus.** Nothing is read from the bus and nothing can move:

```
ecatsetup --gui
ecatsetup --check path/to/machine.ini
ecatsetup --import path/to/ethercat-conf.xml --ini machine.ini --write /tmp/ethercat.ini
```

The window opens on a *Start* tab (a tour of it: [the window](ecatsetup.md#the-window)).
*Step-by-step guide* there leads through the way to a running
machine, one step and one page at a time ([the guide](ecatsetup.md#the-guide)).
The window starts in the simple view; *Advanced* on top shows everything
([the two views](ecatsetup.md#the-simple-and-the-advanced-view)). `--import` turns an lcec XML file
into an EtherCAT configuration (an INI file of the bus alone, `[ETHERCAT]`);
`--check` checks one (see
[file format](reference.md#the-configuration)). Open the result and look at what
it proposes.

**2. Reading the bus.** Reading needs a master. Stop the kernel master
and start ecat's, on the interface the slaves are on (`ip link`):

```
sudo systemctl stop ethercat
sudo ethercat-uspace start -- -i enp2s0
ethercat-uspace slaves
ecatsetup --gui
```

(You can skip the two commands: when no master answers, the window shows
the same command and runs it with sudo once you have confirmed it.)

Before you read the bus, get the **ESI files** of your devices: the XML
files each vendor publishes (on its web site, or with the device). They
are not required, but they make the work much easier: the PDOs to choose
from, the vendor's PDO sets, the DC modes and the names and ranges of the
settings come from them. Put them in a folder (one per vendor is fine) and
choose it with *File > Add ESI files...*; the window remembers
it ([ESI files](ecatsetup.md#esi-files)).

This only reads. When you are done:

```
sudo ethercat-uspace stop
sudo systemctl start ethercat
```

**3a. A configuration of its own, to try the bus in.** With no LinuxCNC
configuration yet, or one you do not want to touch: after reading the bus,
*Make a configuration to try...* (the guide's step *Machine*, or
the *LinuxCNC* tab) makes `~/linuxcnc/configs/ecat-try` (or a folder you choose): AXIS with an axis
per drive in bus order, the scales guessed, slow, and the e-stop only in
the program. Start it, home (nothing moves) and jog each axis a little to
see whether it is the right axis, the right way and the right distance;
put right what is not. *Start LinuxCNC* in the window (Start tab) starts it and
watches it; closing AXIS gives the bus back to the workbench, so you can go
back and forth ([a configuration to try the bus
in](ecatsetup.md#a-configuration-to-try-the-bus-in)). Do the workbench
(step 4) first if a drive has never moved.

**3b. Writing into a copy of your configuration.** Work on a copy, never
on the configuration that runs your machine:

```
cp -r ~/linuxcnc/configs/mymachine ~/linuxcnc/configs/mymachine-ecat
ecatsetup --gui --ini ~/linuxcnc/configs/mymachine-ecat/mymachine.ini
```

*LinuxCNC* then shows what would be written (the bus in the INI file's
`[ETHERCAT]`, `ecatsetup-load.hal`, `ecatsetup.hal`, the other INI changes, and the lines of
your HAL files that stand in for hardware, the simulation's and lcec's,
which are commented out; your other lines stay and apply) before it writes,
and keeps each changed file as `.bak`. A copy that already has an
`ethercat.yaml` from an earlier ecat is offered into its INI file when it
is opened ([a configuration with ethercat.yaml](ecatsetup.md#a-configuration-with-ethercatyaml)). [writing into LinuxCNC](ecatsetup.md#writing-the-configuration-into-linuxcnc) says what is written and how
the check of your HAL files works.

**4. The workbench.** It runs the `ecat` component in `halrun` without
LinuxCNC and shows the slaves' pins live. Its servo period is the INI
file's `SERVO_PERIOD`; to try slaves without a machine configuration, type
it on the *Master* page (1 ms until then). The kernel master and LinuxCNC
must be stopped, and the idle master hands the bus over to the
workbench; afterwards start the kernel master again as above. Inputs and
outputs of I/O slaves can be read and set; a drive does not move until
you hold a button, and the workbench sets limits in the drive (and puts them
back). Before moving a drive:

- keep the emergency stop within reach and the axis away from its ends;
- set the scale (counts per mm) first;
- check what the drive's homing method (`0x6098`) does before using
  *Home*: only method 35 leaves the axis where it is;
- read [the workbench](ecatsetup.md#the-workbench).

**5. In LinuxCNC.** Only now run the copy of your configuration. Start
with the machine unable to do harm (no power to the axes, the
spindle or the torch off). *Watch LinuxCNC* on the
*LinuxCNC* tab shows the pins live in *Run* (Bus tab); nothing moves from the
window, and if something is wrong *Diagnose* (Bus tab, the master
chosen), the event log and *Save report...* give what to send when you ask for help
([event log](ecatsetup.md#event-log-and-report)).

## Going back

- Your own configuration was never changed: delete the copy.
- Kernel master: `sudo systemctl start ethercat`.
- Packages: `sudo apt remove linuxcnc-ecat linuxcnc-ethercat-uspace`.
- A drive left with a limit from an interrupted drive test: the next
  `ecatsetup` start offers to write the drive's own values back, from
  `~/.local/state/ecatsetup/drive-limits.json`.
- Settings and device files: remove `~/.config/ecatsetup/`.

## When something does not work

Most problems are the two masters on one interface, the wrong network
interface in the file, or a network card without XDP (use the transport
`raw`). The
list of the usual symptoms and what they come from is in the window's
Bus tab, the master chosen, *Diagnose*, and `ecatsetup --diagnose` reports
per slave why it is not in OP. [Troubleshooting a
slave](ecatsetup.md#troubleshooting-a-slave) goes through it step by step.
