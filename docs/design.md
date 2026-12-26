# How ecat works

This document describes the design of ecat as the code is now, and in
particular how it does what it does differently from linuxcnc-ethercat (lcec).
It is for readers who want to understand the component and EtherCAT Setup
beyond what the user documents say.

- Building, testing and releasing: [development.md](development.md).
- Why things are as they are, and what was tried and dropped:
  [decisions.md](decisions.md).
- The measurements behind the numbers here: [measurements.md](measurements.md).
- The configuration's format: [reference.md](reference.md); the window:
  [ecatsetup.md](ecatsetup.md).

## Goals and non-goals

ecat configures an EtherCAT bus for LinuxCNC without hand-written XML.

Goals:

- No hand-written bus configuration. The user picks and confirms; EtherCAT
  Setup writes the files.
- Bring up a slave that does not work: show where it stops, what it reports,
  the likely cause and what to do.
- Test a slave before it is used in a machine: I/O, SDOs, a CiA 402 drive
  enabled and moved safely, sync modes.
- Connect slaves to HAL from the window, with readable pin names.
- Write the result into a LinuxCNC configuration without the user editing
  files.
- Import an existing lcec XML configuration once.

Non-goals:

- Machine configuration (axes, kinematics, limits, GUI). That stays with
  LinuxCNC's configuration and its tools; EtherCAT Setup connects EtherCAT
  devices to the joints and pins that exist. (A *configuration to try*, a
  simple AXIS configuration made from the bus, is the one exception: guesses
  to try, not a machine.)
- Replacing HAL. ecat writes ordinary HAL lines that the user can read.
- One C driver per product.

## ecat against lcec

| Subject | lcec | ecat |
|---|---|---|
| Configuration | `ethercat-conf.xml`, written by hand, read by `lcec_conf` into shared memory | `[ETHERCAT]` in the machine's INI file, written by EtherCAT Setup, read by the component at `loadrt` |
| Devices | one C driver per product, with `modParam` options | profiles that follow standards (CiA 402, MDP), every other entry an ordinary pin; device knowledge as notes |
| Pin names | `lcec.0.<n>.<pin>` | names chosen in the window (`x-drive.pos-fb`) |
| DC shift | a number in the XML | `sync0-shift-ns: auto`: SYNC0 placed from measured frame times and slave margins |
| Turn-around | whatever the shift gives | always 2 cycles, or 1 with two frames a cycle |
| A missed frame | the cycle's data lost | a single one held, two in a row are bus loss |
| CiA 402 safety | in hal-cia402, outside the bus driver | in the profile, cycle by cycle, with the bus state |
| Stop | slaves lose process data in OP | stop guard and take-down: outputs zero, slaves to PREOP |
| Encoders | the driver may set the counter | the counter is never set; a reference moves |
| Masters | IgH's kernel master | IgH's kernel master (1.7 or newer) or the userspace master (1.11 or newer), from one package |
| Help | forum and source | EtherCAT Setup: proposal, check, diagnosis, event log, report |

ecat began as lcec's code (moved with its history) and keeps lcec's internal
record stream (`LCEC_CONF_*`), but keeps no compatibility with lcec: lcec's
XML files, type names and drivers do not apply. Existing configurations reach
ecat through the one-time import (see [From lcec](#from-lcec)).

## Architecture

### The two parts

- **EtherCAT Setup** (`ecatsetup/`, Python; window with PyQt5). Reads the bus
  (SII, CoE dictionary, the master's PDO view), ESI files and the machine's
  configuration; proposes, checks, updates and diagnoses a configuration;
  tests slaves; writes into LinuxCNC. `session.py` holds the window's state
  and actions without Qt, shared with the command line; `gui.py` is the
  window around it.
- **The `ecat` HAL component** (`component/`, C). Reads the configuration at
  `loadrt`, configures the master and the slaves, and runs the bus in the
  servo thread (`ecat.read-all`, `ecat.write-all`). Profiles live in
  `devices/ecat_*.c`; `lcec_generic.c` gives the ordinary pins.

Both read the same configuration with the same rules (see [The configuration
in the INI file](#the-configuration-in-the-ini-file)).

### Three ways to the bus

| Task | Way | Code |
|---|---|---|
| Scan, SDOs, SII, registers, diagnosis | the master's command-line tool (`ethercat-uspace` over the userspace master's IPC socket, or IgH's `ethercat` on `/dev/EtherCAT0`); also against the master inside a running LinuxCNC | `tool.py`, `masterkind.py` |
| Cyclic tests (I/O, drives, DC, response) | `halrun` with `ecat`, the configuration and a servo thread, no motion; pins read and set with `halcmd` | `testmode.py`, `drivetest.py`, `response.py` |
| Watching and changing a running machine | `halcmd` against LinuxCNC's own HAL | `testmode.py`, `livehal.py` |

What is tested is the code that runs the machine. EtherCAT Setup has no master
of its own and no C bindings. It uses `halcmd`, not LinuxCNC's Python `hal`
module: halrun's `unload all` would stop the window.

### The loader and the two masters

`ecat.so` is a small loader (`ecat_loader.c`, `ecat_variant.c`). The component
is built once per master whose headers are present: `ecat_uspace.so` against
the userspace master's `libethercat.so.2`, `ecat_kernel.so` against IgH's
`libethercat.so.1`. The loader opens one with `dlopen(RTLD_LOCAL)`, so the two
libraries never meet, sets its `config` parameter and calls its
`rtapi_app_main`.

Which part:

1. `master.variant` (`uspace` or `kernel`) in the configuration;
2. else the part that is installed;
3. with both, the kernel master's while `/dev/EtherCAT0` exists.

A part whose master library is missing does not open (dlopen names it); the
kernel part refuses IgH before 1.6 (`ecrt_version_magic()`). The package
contains all three files and only recommends the masters. What the kernel
master lacks, and how ecat makes up for it, is in [The IgH kernel
master](#the-igh-kernel-master).

### LinuxCNC 2.9 and 2.10

The code is written against LinuxCNC 2.10's HAL API (`bool`, `sint`, `uint`,
`real` pins; 64-bit integers; getters and setters). `component/ecat_hal.h` is
the only place with `#if HAL_API_VERSION`: on 2.9 it gives 2.10's types,
getters, setters, `hal_pin_new_*()`, `hal_param_new_*()` (with a `hal_malloc`ed
slot), `hal_extend_counter()` and the old `rtapi_task_new()`. Every feature is
in both builds.

Where the series differ, ecat behaves on 2.9's terms:

- Integer pins have 32 bits on 2.9. Commands are held within the PDO entry's
  range anyway, so entries up to 32 bits behave the same.
- LINT/ULINT entries and the encoder's 64-bit count are `float` pins on 2.9
  (exact to 2^53); the check refuses `sint`/`uint` on such an entry there.
- HAL names take at most 47 characters on 2.9 and 55 on 2.10; the check names
  each pin that is too long for the series.
- EtherCAT Setup finds the series at run time (`lcnc_env`) and adapts type
  names, INI keys (`HOME_SEARCH_DIST` only on 2.10) and component names
  (`conv_s32_float` against `conv_sint_real`).

## The configuration in the INI file

The configuration is the `[ETHERCAT]` section of the machine's INI file, one
line per master, slave, PDO, entry, setting and so on
([reference](reference.md)). The component is loaded with

```
loadrt ecat config=$(INI_FILE_NAME)
```

**Why the INI file.** One place for the configuration, beside LinuxCNC's own
files, with nothing written twice, and a hand change there applies. HAL itself
cannot hold it: pins must exist at `loadrt`, before any `setp` or `net`, so the
bus's structure (slaves, PDOs, pins and their types, DC) must be known to the
component when it loads. LinuxCNC sets `INI_FILE_NAME`, and halcmd substitutes
it.

**One reader, two languages.** The section is turned into the YAML text of the
same configuration, which is then read as an `ethercat.yaml` was before 1.0:

- in the component by `ecat_iniconfig.c`, before `ecat_config.c`'s YAML
  reader, which makes lcec's `LCEC_CONF_*` record stream in memory (so the
  rest of the code is lcec's as before; no `lcec_conf`, no shared memory);
- in EtherCAT Setup by `iniconfig.py`, before `config.check`.

`ecat_config.c` and `config.py` check the same rules with the same words. Tests
keep the two in step: `tests/test_iniconfig.py` runs the component's
translation (`component/tests/ini2yaml`) on the same texts as the Python one
and compares the YAML and the error lines; `component/tests/config_compare`
loads a YAML file and its INI form and compares the records byte for byte.
Each YAML line remembers its INI line, so an error names the INI line.

**Two differences from lcec's records**: the master's `appTimePeriod` is 0 (the
servo thread's period is used), and a slave's SYNC0 cycle is a number of servo
periods until that period is known.

**The wiring is HAL's.** Joints, nets, parameters and `hal-value` settings live
in ecat's two HAL files only, not in `[ETHERCAT]` (an INI file of a bus without
a machine keeps them in the section). `halwiring.py` reads them back. Instead
of a checksum, `halwiring.unknown_lines()` plans the configuration it read and
names the statements it would not make again: Write names them, Save refuses.
The window watches the files, so a hand edit is read again. The component never
reads the wiring.

Details:

- Only the main INI file's `[ETHERCAT]` is read and written, not `#INCLUDE`d
  ones. Writing replaces the section and puts it last in the file; the rest
  of the file stays as it was.
- With `[HAL]TWOPASS` the HAL files become Tcl, where `$(INI_FILE_NAME)` does
  not work; ecat's load file then names the INI file itself.
- Write sets `[EMCMOT]COMM_TIMEOUT` to at least 3 s (`MIN_COMM_TIMEOUT`): task
  starts before the HAL files and its first motion command waits only that
  long, while `loadrt ecat` starts the master and scans the bus.
- The Debian package's EtherCAT Setup has `ecatsetup/packaged.py` (the LinuxCNC
  series, written by `build-deb.sh`): it uses the installed LinuxCNC and its
  series for the checks (such as HAL's 47-character names on 2.9), not a
  run-in-place tree named in the settings or the shell.
- `ethercat.yaml` is not read since 1.0: the component refuses a `config=`
  file that does not end in `.ini` (`.yaml` with the move named), and
  EtherCAT Setup reads one only to move an `[ETHERCAT]CONFIG = ethercat.yaml`
  into the INI file (changes shown, the file kept as `.bak`). `config.write`,
  `Session.save` and `integrate.plan` refuse any other target. The reader's C
  tests load YAML text through `ecat_config_load_yaml` (tests only).
- The terms: `MAINDEVICE`/`SUBDEVICE` lines are read as `MASTER`/`SLAVE`, and
  a file written with them gives the component ETG's terms in its messages and
  aliases for the slave state pins (`ecat_terms.c`).

### Settings from HAL parameters

A setting (an SDO written at start) can take its value from a HAL parameter
(`param:`/`hal-value:`, for example from `[JOINT_0]KEY`), and may leave the
value out: the parameter then starts with the slave's own value, read at load,
and nothing is written unless the HAL files change it (`ecat_sdoparam.c`). The
order is `setp` before the file before the drive. A change while running is
written on change, at most once every 5 s, outside the servo thread (a
blocking SDO in the thread stalled it), and again after the slave has been in
PREOP. A bit pin's invert is a parameter too (`<pin>-invert`).

## Device support from data

lcec's drivers did three different things; ecat handles each differently:

| What a driver did | ecat |
|---|---|
| Data: PDO mapping, start-up SDOs, DC mode | read from the slave and its ESI file, written into the configuration |
| Pins: name, type, direction, scaling | made from the PDO entries: type from the data type, name from the ESI or the user |
| Behaviour every cycle (CiA 402 state machine, encoder overflow, latches, serial handshake) | profiles and functions in the component |

### Profiles, not product drivers

Devices are supported through profiles that follow standards, plus notes kept
as data. lcec's per-product drivers are not carried over, not even as a
fallback:

- About ten of lcec's 57 drivers implement CiA 402 for one vendor each; most
  Beckhoff I/O drivers do what the Modular Device Profile and the slave's own
  data already say.
- A new device that follows the standard works without C code or a release.
- The configuration holds everything written to a slave: nothing is added by
  hidden code at start, and the file can be posted when asking for help.
- `modParam`s fall into three groups: a setting under a name (a `settings`
  row), which PDOs and pins exist (the PDO choice and the profile's options),
  and logic every cycle (FSoE, SoE: not supported).

| Profile or function | Covers | Notes |
|---|---|---|
| `cia402` | CiA 402 drives; EL72xx/EL7411 in CiA 402 mode | one or more axes per slave (`cia402.axes`, objects 0x800 apart) |
| `mdp`, `generic` | digital I/O, status bits, passive slaves | every entry an ordinary pin; bit pins (`split`) |
| encoder (MDP 511) | EL5101, EL5151, EL5152, encoder channels of other terminals | see [Encoder channels](#encoder-channels) |
| serial (MDP 600) | EL6001, EL6002, EL6021, EL6022 | see [Serial channels](#serial-channels) |
| analog I/O | EL3xxx, EL4xxx | `generic` with a float pin scaled from the range in the device's name; channel settings offered by name |
| stepper terminals | EL7041, EL70x1 | `generic`; the EL7041's pin names and HAL lines in its device file |

Not supported: SoE drives (AX5000), safety devices (EL6900, EL1904, ...), and
special cases (EL6090, EL3403, ...). The import says so for each such slave.

### Data sources

In order: the slave itself (SII, CoE dictionary, the master's view of its
PDOs), which says what it is; the ESI file, which says what is possible and
what it means; and the user's choices. EtherCAT Setup uses ESI files the user
has (many vendors do not allow redistribution) and shows where each proposal
comes from (ESI, SII, CoE, device file), so that it is clear what is known and
what is guessed. A slave whose SII is older than its firmware needs its ESI
file: PDOs are taken from the ESI or the SII, not from 0x1C12/0x1C13.

### Profiles own their objects

An entry a profile or function uses is `use: profile` in the configuration and
gets no pin; the slave's other entries get ordinary pins. Both checkers enforce
which objects a profile needs. The cia402 pins follow hal-cia402's names, so a
HAL file that used lcec and cia402 needs few changes; the copies of what the
profile writes to the drive carry a `drv-` prefix (`drv-controlword`,
`drv-opmode`, `drv-target-position`) so that they do not read as pins to drive
it with.

A proposal made again (*Start over from the bus*, a new mode or PDO set) keeps
the user's pin names, bit pins, inverts, types and scales for objects that are
still mapped (`config.keep_pins`).

## Own PDO mapping

One ladder for every profile: device, then profile (from CoE 0x1000 or the
ESI's ProfileNo; preselected, always changeable, `generic` always offered),
then the profile's choices (cia402: `mode` and `modes`), then the process data
those need (the requirement), a verdict, and the ways to meet it. The profile
is never switched automatically, and a better PDO assignment is a
recommendation, applied only when the user chooses it.

**The requirement is data**: `ecatsetup/pdoreq/*.yaml` (cia402 per mode, what
several modes add, what is good to have; MDP encoder per use; MDP serial), with
a user's own folder laid over it.

**Verdicts** (`pdoreq.judge`):

- `ready`: a predefined set, the default assignment, or fixed PDOs (never two
  that exclude each other) hold what is needed;
- `build`: an open PDO exists, PdoConfig is on, every object may be mapped in
  that direction (the dictionary's PdoMapping R/T), and the entries fit the
  PDO's maximum;
- `impossible`, with the reasons by object (also when 0x6502 lacks the mode);
- `unknown`: no ESI file, or one without a dictionary.

**Ways**, in this order: the vendor's own combinations (a predefined set, the
default assignment), then an own mapping in the open PDOs, then fixed PDOs.
`fit_cia402` fills an open PDO with what it has by default and is needed, then
what is missing in the requirement's order, then what is good to have; the
PDO's limit cuts from the end, never what is needed. A direction already
covered is left alone, and an assignment the user chose is never replaced.

**The slave's own mapping** (`configure-pdos: false`): read from the master's
scan (`ethercat pdos`, no SDO traffic) and offered as a way of its own. ecat
writes nothing then; the component's start check compares the file's PDOs with
the slave's (`ecat_startcheck_own_pdos`).

**Checked against the ESI file** (`pdoreq.check_slave`, `--check --esi`, the
window): a fixed PDO with other entries than the ESI's, PDOs that exclude each
other, a PDO in the wrong direction, too many entries, an object that may be
mapped only the other way, a changed PDO where PdoConfig is off. What a mode
set lacks is an error of the ordinary check, which needs no ESI.

**Editing** (`pdoedit.py`): add an object (direction from the ESI, into the
first open PDO), remove an entry, add a PDO, add what the status line names.
Each refusal says why and, for a fixed PDO, the way out. Every PDO of the ESI
can be chosen in the *Output PDO* / *Input PDO* boxes, with what does not suit
marked.

**0x6061 with one mode.** Without the mode display the profile cannot see a
drive that is not in the mode. The fitting prefers a way that also maps 0x6061;
a vendor's predefined set without it is kept, with a warning.

**MDP channels.** An encoder channel at status index S needs S:11 for position,
S:01, S:12 and S+0x1000:01 for the index, S:02, S:12 and S+0x1000:02 for an
external latch; never "set counter". A serial channel needs a set of 22 data
bytes or fewer. A device whose default assignment has no channel of its kind
gets the predefined set that has one.

### PDOs on a mailbox sync manager

Some SIIs list optional PDOs on SM0 or SM1. The master copies the SII's PDO
lists into the slave configuration's default and `ecrt_slave_config_pdos()`
replaces only the sync managers it is given, so such PDOs swell the domain and
the slave does not reach OP. The component clears SM0/SM1 only when they lie
below the first sync manager the file configures and the master's default list
has PDOs on them (`ecat_syncs.c`), and records it in the event log. The master
writes PDO assignments only from SM2 on, so nothing is sent to the slave.

## ESI InitCmds

An ESI file's InitCmds are the vendor's statement of what must be written at
start. ecat keeps them apart from the user's settings, in an `init-cmds` block
written before `settings`, each row with a *Use* box (`disabled: true` is kept
so that *Update* does not bring a row back).

- `initcmds.py` with `pdoreq/initcmds.yaml` sorts them: rows to write
  (0x2000-0x8FFF and the like, typed from the dictionary or by length);
  templates (`0x1C32:02`/`0x1C33:02` = `from: cycle-time`, written by the
  component with the servo period where DC is configured); objects a profile
  owns (cia402's 0x6060 = `from: profile`, the mode's number); skipped (other
  0x1xxx communication objects the master fills in, 0xFxxx, states other than
  IP and PS).
- Complete access from subindex 0 or 1 is passed on; from subindex 1 needs the
  userspace master (IgH, 1.7 too, has only from 0).
- A new proposal takes the InitCmds directly (marked, removable); *Update* and
  *Add what the device needs* only recommend.

**The drive's mode is not hidden.** The component writes no SDO of its own for
the mode. With one mode, either a setting or init-cmd sets 0x6060 to that mode,
or 0x6060 is mapped, or 0x6061 is mapped (the profile then enables only in the
mode it sees); both checkers refuse "the drive's mode is neither set nor seen".
With several modes, 0x6060 and 0x6061 are process data.

**Other parts of the ESI file in use:**

- SYNC1: `dc.sync1-cycles` and `dc.sync1-shift-ns`; the master gets
  (n - 1) x SYNC0 as the SYNC1 cycle, made once the SYNC0 cycle is known, and the
  shift apart (IgH's start time grid; docs/decisions.md 2026-12-27). Proposed only
  where AssignActivate has 0x0400.
- State change timeouts (`Info/StateMachine/Timeout`, longer than the
  master's defaults in about a thousand devices): `state-timeouts-ms`, passed
  to `ecrt_slave_config_state_timeout()`.
- SDO response timeouts (`Info/Mailbox/Timeout`): `sdo-timeout-ms` (userspace
  master only; with IgH the master's 1000 ms apply and the component warns).
- Slots and modules (`slots.py`): the modules a coupler reports (0xF050) are
  matched to slot types, their PDOs, entries and InitCmds moved by the slot
  increments, and 0xF030 written as a setting where the device wants it. Not
  tried on a modular device.

## CiA 402 drives

The `cia402` profile (`devices/ecat_cia402.c`; its summary at the top of the
file) runs CSP, CSV, PV, PP and the drive's own homing (HM). CST is not built.

| Mode | Used for | Who plans the motion |
|---|---|---|
| CSP (8) | a joint | LinuxCNC |
| CSV (9) | a joint with the position loop in LinuxCNC, or a spindle | LinuxCNC |
| PV (3) | a spindle, a conveyor, a pump | the drive (its ramps) |
| PP (1) | positioning that is not coordinated motion: tool changer, indexer; jogging in the workbench | the drive |
| HM (6) | homing by the drive's own method | the drive |

Principles:

- **A joint stays in a cyclic mode.** LinuxCNC is the only one that plans a
  joint's motion; PP and PV are for drives that are not joints. Homing is the
  exception.
- **The modes are in the file**: `cia402: {mode: csp, modes: [hm]}`. `mode` is
  the mode when enabled, `modes` the others it may switch to. The checkers
  check them against 0x6502 and the mapping; the component refuses any other
  mode.
- **One way to change mode**, the same code for every mode (a table entry per
  mode: its number, its objects, how it is entered, what it writes each cycle,
  when it is done).

### Safety rules

Every cycle of the servo thread:

- The drive is enabled only while `enable` is true, and only in the configured
  mode (where the drive reports its mode).
- Until "Operation enabled" the target is the actual position (CSP) or
  velocity 0 (CSV), so enabling does not move the drive.
- In CSP, after every enable, mode change and homing, the drive holds its
  position until `pos-cmd` is within 10 counts of it (`SYNC_COUNTS`;
  `waiting-for-cmd` shows it). A drive that is not a joint has `pos-cmd` 0,
  and following it at once would be a jump to 0 in one cycle. A LinuxCNC joint
  is not affected: motion keeps `pos-cmd` at `pos-fb` while disabled. The held
  target is taken once, not every cycle: a target that moves with the drive
  keeps a drive with feedforward creeping.
- The drive is shut down, `drv-fault` set and `fault-reason` given, and it
  stays shut down until `enable` drops, on:
  - a drive fault;
  - leaving "Operation enabled" by itself;
  - not reaching it within `enable-timeout-ms`;
  - bus loss: no valid process data two cycles in a row (a single invalid
    cycle is held: [A late frame](#a-late-frame));
  - the `watchdog` pin not changing within `watchdog-ms` (0: off);
  - a command that is not a finite number;
  - the DC sync check for the drive timed out (its SYNC0 runs on an
    unsynchronised clock);
  - a mode the drive does not take or a mode change that fails;
  - a homing error, timeout or too much travel (`home-max-travel`), when
    homing was started by `index-enable` (with `home-hold` homing only stops);
    a PP move timeout;
  - in the workbench, a following error above `ferror-max`.
- PP and PV move only after a deliberate act: a rising edge of `pp-start`, or
  a non-zero velocity command after enable.
- A moving PV or PP drive that is to stop is halted first (control word bit 8)
  with its own deceleration, then switched off at zero speed or after
  `stop-timeout-ms`, instead of coasting.

The waits for a status bit to answer (halt answered, mode changed, at speed)
count against the cycle's input age, at most `STATUS_CYCLES` (2): see
[Turn-around](#turn-around).

### Changing modes

`opmode-cmd` chooses among `mode` (0) and `modes`. A running drive is stopped
first (halted in PV and PP, standstill waited for), 0x6060 written, and 0x6061
must follow within a second (a timeout is a fault); the new mode starts from
the actual values (CSP once `pos-cmd` is within `SYNC_COUNTS`, CSV once
`velocity-cmd` is 0). A mode is never changed during a move, and the drive does
not jump.

### PP and PV

| Mode | Process data | Settings at start | Bits |
|---|---|---|---|
| PP | 0x607A; 0x6081 (or a setting) | 0x6083/0x6084, 0x607D:01/:02 (required), 0x607F (warned about when the drive has it) | cw 4 new set-point, 5 change immediately (off by default), 6 relative, 8 halt; sw 10 target reached, 12 set-point acknowledge |
| PV | 0x60FF; 0x606C | 0x6083/0x6084 | cw 8 halt; sw 10 at speed, 12 speed zero |
| HM | control and status word | 0x6098, 0x6099:01/02, 0x609A, 0x607C | cw 4 start; sw 10, 12 homing attained, 13 homing error |

The PP set-point handshake is in the profile, including giving a set-point
again when a drive acknowledges without starting (`PP_RETRIES`). A PV spindle
connects `spindle.N.speed-out-rps` to `velocity-cmd` and `at-speed` to
`spindle.N.at-speed`.

### Homing by the drive

With `hm` in `modes`:

- **`index-enable`** (the default way): the joint homes on an index pulse with
  zero search velocity. When motion sets `index-enable`, the profile switches
  the drive to HM and starts it; `pos-fb` follows `pos-cmd` while the drive
  homes, so motion sees no following error. When the drive reports "homing
  attained" and "target reached", the profile switches back with the target at
  the actual position and clears `index-enable`; `pos-fb` then jumps to the
  drive's new position, as an encoder's count does at its index. The drive's
  own coordinate is the home: drive position 0 = `HOME_OFFSET`. A failure shuts
  the drive down, since motion learns of it only by the fault.
- **`home` with `home-hold`**, for the cia402_homecomp homing module (offered
  only when LinuxCNC has it; EtherCAT Setup never builds it): `home` is a level
  request, dropping it stops homing; `stat-homed` comes only when the drive
  follows again; a failure stops homing and sets `home-error`.
- `home-enable-again` with `home-again-ms`: some drives (the ECT60 after
  torque homing) follow only after being enabled again and a pause; the profile
  takes the drive down to "Switched on", enables it again and holds it before
  reporting done.

A gantry joint gets a warning to home through LinuxCNC: two drives homing on
their own search and stop independently and twist the gantry meanwhile.

### Zero at start

`cia402.zero-at-start`: for drives that keep their position from an earlier
run, positions count from where the drive stands when the bus first reaches OP.
That position is kept in `pos-zero`, taken off `pos-fb` and added to the
target; nothing is written to the drive. Homing by the drive sets `pos-zero`
back to 0.

### Feedforward

In CSP, with 0x60B1 (velocity offset) and/or 0x60B2 (torque offset) mapped as
`use: profile` and `cia402.feedforward` in the file, the profile works out the
command's velocity and acceleration from `pos-cmd`, cycle by cycle, and writes
`ff-velocity-gain` x velocity x `velo-scale` and `ff-torque-per-accel` x
acceleration (per mille of rated torque, within `ff-torque-max`). They come
with the target in the same frame, so they are always in step with it. Both
are 0 unless the drive follows `pos-cmd` in "Operation enabled"; the first
cycle of following starts from velocity 0 and the second from acceleration 0,
so they never kick. The drive must be told to use them (a vendor setting).
Write sets `velo-scale` beside `pos-scale` for such a drive.

### Drives that do not follow CiA 402

A deviation is handled at the lowest level that fixes it:

1. In pins HAL sees only (switch bits elsewhere in 0x60FD): bit pins on the
   right bits; LinuxCNC's `bitslice`/`weighted_sum` for worse layouts. The
   Switches card follows the slave's bit pins on 0x60FD.
2. Data represented wrongly in an object the profile owns: not built; a
   per-entry key would be the way, when a real case turns up.
3. A small, one-dimensional state machine deviation: a named profile parameter
   that describes the behaviour and makes sense for other drives too, off by
   default (`home-enable-again`, `home-again-ms`).
4. The profile cannot run the drive: it runs as `generic`, with hal-cia402 or
   an own component in HAL. What the profile guarantees (the shut-down rules,
   the hold until "Operation enabled", the stop guard) is then lost and must be
   carried by that component and LinuxCNC's amp fault and following error.

## Encoder channels

`devices/ecat_encoder.c` gives an MDP 511 channel the pins of LinuxCNC's
encoder component (counts, position, velocity, index, external latch). The
function owns the channel's entries; its other entries keep ordinary pins.

- The counter (16 or 32 bits) is extended to 64 bits, so it does not wrap as
  long as it moves less than half its range in one cycle.
- **The counter is never set.** Position is kept by moving a reference (the
  extended count at position 0), so position feedback never jumps except at an
  index or a reset.
- A latch is taken only after its valid bit was seen false since the latch was
  enabled, so a stale latch from before is never taken.
- A single held cycle keeps the last valid count (the single-miss rule).

Counters of other entries that wrap at 32 bits can be extended with `extend`
(`hal_extend_counter`).

## Serial channels

An EL600x/EL602x channel shows up as a serial port, so mb2hal and other
programs need no change:

- `devices/ecat_serial_core.c`: the terminal's handshake (transmit and receive
  request/accepted toggles, init), two lock-free byte queues, settings while
  running (0x8000:11 baud, :15 frame) by SDO requests once the queued bytes
  have left, then an init; error counters. No HAL, no master calls.
- `devices/ecat_serial.c`: `serial:` in the configuration (both checkers),
  the two PDOs owned by the channel, the file's baud rate and frame written at
  start, pins.
- `devices/ecat_serial_bridge.c`: a pty per channel, the configured port path
  a symbolic link to it (made as root, never replacing anything but an old link
  to a pty), and a thread that moves the bytes and turns the program's baud
  rate and stop bits (`tcsetattr`) into new settings before it passes on what
  the program wrote after them.

Parity and data bits come from the configuration: a pty does not pass them on
(Linux forces CS8 without parity), and the terminal makes the parity on the
wire itself. The channel gives the terminal no more than its 128-byte send
buffer holds, paced by the baud rate; `send-continuous` (0x8000:04) fills the
buffer and sends it on an edge. The channel is ecat's own (process data and
SDO requests), not IgH's tty module, so it works the same with either master.
The HAL check warns when an mb2hal transaction on the port asks for another
frame or a baud rate the terminals do not have.

## EoE

`eoe:` per slave (address, mask, gateway, DNS, MAC, `host-ip`). `ecat_config.c`
makes an EoE record and `lcec_main.c` calls `ecrt_slave_config_eoe_*` beside
the DC configuration. The master's library runs inside `ecat.so`, so these
calls only fill the slave configuration's request; the master sends it in the
slave's configuration. No HAL pins. Without `gateway`, `host-ip` is sent as the
gateway: only the computer reaches the slave.

With IgH 1.6 the EoE thread reads the slave's mailbox while `eoe0s<n>` is up
and drops other protocols' mail (`ethernet.c`, "FIXME mailbox handler
necessary"): the slave's SDOs fail, in ecat's load and in the master's
configuration, and the slave may not reach OP. Measured on an EaserCAT 3000:
0-8 of 20 downloads with the device up, 20 of 20 with it down; all slaves in OP
after 2.2 s instead of 10-21 s. IgH 1.7 keeps a buffer per protocol, so ecat
needs 1.7: the loader refuses an older kernel master
(`/sys/module/ec_master/version`), and `kernelcheck` names it.

- **Userspace master**: without application callbacks (ecat's case), the
  master's EoE thread only runs the EoE state machines; its datagrams ride in
  ecat's cyclic frames within the send interval's budget, and the replies come
  with `ecrt_master_receive()`. The EoE thread never sends a frame and never
  holds up the servo thread. One mailbox serves several protocols: a reader
  that fetches another's mail puts it aside for it. The host's address is set
  by the master on the TAP device it makes at every scan
  (`ecrt_slave_config_eoe_host_address()`).
- **IgH's kernel master** runs EoE in its own thread and makes
  `eoe<master>s<position>` itself, but has no host-address call: the
  computer's address is the system's. The component warns at load, naming the
  device, and the *Network settings for EoE* card shows the `/etc/network/interfaces`
  lines.

The checks (both checkers): the same address twice, a gateway outside the
subnet, an `eoe:` block on a slave whose SII has no EoE, a subnet the computer
already has. The window suggests the first free `192.168.N.0/24`.

## Timing

### The servo period

ecat has no period of its own: the bus runs at LinuxCNC's servo period
(`appTimePeriod` 0 in the records; SYNC0 cycles are multiples of it). The
shortest usable period is set by the slaves (a drive may refuse a SYNC0 cycle,
AL 0x0036, and its 0x1C32:05 is often wrong), the frame's round trip and the
servo thread's own time; [measurements.md](measurements.md) has what was found
on the test machines.

Two things about the network card matter for any period:

- **Its interrupts belong on the servo thread's CPU.** The userspace master
  reads the frame back in the servo thread; `master: irq-cpu` pins the card's
  interrupts there when the master starts (as root: ecat takes the fsuid for
  the call). On PREEMPT_RT the interrupt threads (`irq/<n>-<card>`, FIFO 50 by
  default) are raised above the servo thread, so a frame that comes back while
  the thread runs is not left waiting. Since master 1.10 the master does both
  and puts the affinity and priorities back when it closes
  (`ecrt_lib_set_irq_thread_priority()`, a weak symbol); with an older master
  ecat raises the threads itself (`ecat_irqprio.c`) and nothing is put back. A
  card whose interrupt has no thread (r8169, or no PREEMPT_RT) is left, with a
  note.
- **Receive coalescing** must be off: the userspace master switches it off
  when it opens the card and back when it closes.

*Servo period check* on the Real-time tab (`rtperiod.py`, `--fastest-period`)
measures, beside the user's running LinuxCNC, the lost cycles at the present
period with no added load, memory load, and memory and graphics load, and an
estimate (latest send plus longest round trip with a quarter free) where a
shorter period may fit. The user chooses the period.

### DC clock variants

`master.dc` chooses how the computer's clock and the slaves' clock are kept
together:

- `servo-thread-follows-ref-clock: true` (the recommendation, and required by
  `sync0-shift-ns: auto`): a PLL steers the servo thread to the reference
  clock, `pll-step` (0.1 % of the period) a cycle, `pll-err` the phase between
  the thread's start and SYNC0.
- `false`: the reference clock follows the computer, synchronised every
  `ref-clock-sync-cycles`. Keep it at 1 to 100 cycles; at 1000 the slaves'
  clock wanders by microseconds.

**The reference clock** follows ETG.1020: the first slave that should be
synchronised. The component selects the used slave with `dc:` (assign-activate
not 0x0000) that comes first on the bus (`ecat_ref_clock_choice()`,
`config.ref_clock()`); an unused slave is never chosen, whereas the master's
own choice is the first DC-capable slave, used or not. Without any `dc:` the
master's choice stands. `--check` names the clock and warns when it has no DC
system time.

### Turn-around

The turn-around is the number of cycles from an output to the drive's answer
read back. With one frame a cycle, sent at the end of `write-all`:

- SYNC0 after the frame: the frame of cycle n is used at SYNC0 in cycle n, and
  the answer comes with the frame of cycle n + 1, read in cycle n + 2: **two
  cycles**. This is the aim.
- SYNC0 before the frame: three cycles, and a frame sent close to SYNC0 makes
  it vary cycle by cycle, which upsets drives and loops.

The cia402 profile counts on two (`STATUS_CYCLES` 2): three cycles is a
configuration error, not something to design for. Whether every drive updates
its status bits within that is still to be confirmed in use; if not, a
per-drive parameter or a larger `STATUS_CYCLES` is the way. With [two frames a
cycle](#two-frames-a-cycle) the turn-around is one cycle.

`ecat.0.turnaround-cycles` shows the state, `ecat.0.input-age` each cycle's
age of the inputs.

### Automatic SYNC0 shift

`sync0-shift-ns: auto` (`lcec_autoshift.c`) places SYNC0 where the turn-around
is always two cycles. SYNC0 sits `shift` after the nominal start of the
period, and the frame is sent `send-offset` after it:

```
send_max + margin <= shift <= period + send_min - input_margin
```

that is, after every frame, and early enough that the slaves' inputs are ready
before the next frame passes. When the window is empty it places SYNC0 where
the turn-around is always three cycles (before every frame). In both it takes
the middle of the window.

- **Measuring**: 2 s after the bus is up and DC phased, then the first choice;
  a new shift moves the thread against SYNC0 through the PLL.
- **Watching**: a `send-offset` outside the measured range that leaves less
  than half the margins makes it choose again, but only when such frames repeat
  (3 within 10 s). A single late frame is a servo cycle that ran long once:
  moving SYNC0 gains nothing for it.
- **Margins**: by default 50 us each, at most a sixth of the period. Where the
  slaves can be measured, the margins are their needs: the ESC's DC unit
  latches the time of sync manager events (`ecat_slavetime.c`), giving for each
  slave when its inputs are ready after SYNC0 (`inputs-after-sync0-ns`) and how
  long before SYNC0 it needs the frame (`outputs-before-sync0-ns`); the margin
  is the largest need plus a tenth and 5 us. Margins set by hand in the pins
  are kept. New margins cause a new choice only when the present place falls
  outside the window they give.
- `ecat.0.sync0-lead` is the main frame's lead on SYNC0 at the reference
  clock.

The objects that should give the slaves' needs (0x1C32:06, 0x1C33:06) are often
wrong or missing, which is why they are measured.

### Two frames a cycle

`master.dc.turnaround-cycles: 1` (chosen on the Master page; 2 by default;
requires `sync0-shift-ns: auto`) does on EtherCAT what Mesa cards do: the
inputs are read at the start of the cycle, after the outputs of the cycle
before took effect. `ecat_inframe.c`, `lcec_main.c` `inframe_*`:

- At load, a second domain with every slave's input sync managers only. The
  first entry of each, registered in both domains, tells where the sync manager
  starts in each. A slave whose sync manager cannot be placed keeps two-cycle
  inputs.
- At the start of `read-all`, once all slaves are in OP: receive the last
  write's frame, queue the input domain, send, and receive until every frame of
  that send is back or `input-frame-wait` (a quarter of the period) has passed.
  Its data are taken only when its working counter is complete.
- After the main domain is processed, the input frame's bytes are copied over
  the same sync managers' bytes in the main domain, so every read function
  finds them where it always did.
- SYNC0 goes between the write's frame and the next read's frame:

  ```
  send_max + margin <= shift <= period + read_min - input_margin
  ```

  An empty window falls back to two cycles.
- Each cycle's input age is 1 when the input frame was back and the shift is in
  its one-cycle state, else 2. A late input frame is no error: that cycle keeps
  the main frame's inputs, a cycle older. The profiles' waits count against the
  age.

Costs: the read waits for the input frame in the servo thread (a round trip,
tens of microseconds), one FMMU more per slave with inputs (the Master page
warns per slave when its ESC has too few, register 0x0004), and one more frame
a cycle on the wire. The Real-time check says when one cycle would fit, when
input frames are late too often, and when 1 was chosen but 2 measured.

### A late frame

A frame that comes back after the next cycle's read is a cycle without valid
process data. It happens when the servo thread runs so long that it sends late
(send time plus round trip more than the period); where SYNC0 sits does not
matter for it. A missed cycle is a misconfiguration to fix, not to normalise,
but stopping the job for one is too harsh.

**The single-miss rule** (`ecat_hold_cycle()`, `lcec_pd_valid()`): a slave must
get valid process data at least every second cycle.

- One cycle whose working counter is not complete, after a complete one and
  with every slave in OP, is **held**: the profiles go on with the last valid
  inputs, which the master leaves in the domain when a frame is not matched.
- Two in a row are bus loss, and the drives are shut down.
- The cia402 profile, the encoder function and the serial channels all use it.
- Every such cycle is counted (`wc-bad-cycles`) and told to the operator
  through LinuxCNC's error messages: the first at once, then at most one a
  minute with the count, and a summary when ecat stops.

### The ready pin

`ecat.0.ready` is the bus as the machine needs it: true while the link is up,
every slave of the file is in OP, no two cycles in a row went without valid
process data, and no slave's DC sync check timed out. A drive's own fault is
not a cause (it reaches motion through `amp-fault-in`, and a drive that needs a
fault reset gets it only when enabled). Write connects it to `motion.enable`
(`linuxcnc.ready-to-motion`, the default; a machine's own line on
`motion.enable` applies), so motion switches the machine off while the bus is
not ready; the cause is reported once.

### Stop guard and take-down

When LinuxCNC (or `halcmd stop`) stops the threads, nothing more happens on the
bus until the component is unloaded: slaves in OP lose their process data and
stop in SAFEOP + ERROR (0x001B sync manager watchdog, 0x001A synchronisation
error), and CiA 402 drives latch a communication fault.

- **The stop guard** (`lcec_guard_tick()`) is an RTAPI task with the servo
  period beside the servo thread. When a write is more than a quarter period
  late, it sends the process data itself, unchanged: during a latency spike no
  more than a repeated cycle. After 10 such cycles in a row
  (`LCEC_GUARD_STOP_CYCLES`) the servo thread has stopped: the guard sets every
  output to zero, takes the slaves to PREOP, takes in its last frame's answer
  (`lcec_guard_drain()`), and stops once no slave is above PREOP (or after 1
  s). `rtapi_app_exit()` waits for it. When the servo thread runs again, the
  slaves go back to OP. `guard-state` and `guard-cycles` show it, and the
  event log records it.
- **The take-down** (`ecat.take-down`, or `<master>.take-down`): while set,
  every output is zero and the slaves are taken to PREOP with process data
  still exchanged every cycle. `scripts/ecat-take-down` sets it and waits until
  no slave is above PREOP, for use from `[HAL]SHUTDOWN`; the workbench's stop
  uses it too. Clearing it takes the slaves back to OP. What follows (working
  counter drops, PREOP, a slave's process data watchdog expiring) is recorded
  as the orderly stop, not as faults.

With the userspace master the request is `ecrt_master_request_al_state()`.
IgH's library has no such call: the guard opens `/dev/EtherCATn` itself and
makes the request the `ethercat states` tool makes (`EC_IOCTL_SLAVE_STATE`),
from the guard task, since the ioctl may wait for the master's lock, which the
servo thread must not.

### Start

At `loadrt` the component starts (or takes over) the master, compares the bus
with the configuration by position and identity and stops with a clear message
when they differ ("slave 2 is an EL2008, the configuration expects an EL1008;
run EtherCAT Setup"; `ecat_startcheck.c`), and writes the settings. The
master's activation is handed to a helper thread, so the servo thread never
runs the cycles it missed back to back. The start check polls the scan every
10 ms, since LinuxCNC's task waits for the HAL files.

## Bus supervision

- **The flight recorder** (`/dev/shm/ecat-events`, layout in
  `component/ecat_events.h`, read by `ecatsetup/events.py`): a lock-free ring of
  time-stamped events (AL state changes, working counter drops, drive faults
  with 0x603F, DC, late cycles, the stop guard, the take-down, a new shift), and
  a second ring with the master's own messages: ecat gives `ecrt_lib_init()` a
  log callback that copies each message up to level info there and prints it
  with `rtapi_print`. The callback pointer is cleared after `ecrt_lib_cleanup()`
  with a count of callbacks inside it, so no callback writes into an unmapped
  file. With IgH's kernel master the window and the report read the kernel log
  instead.
- **Long-term counters** (`ecat_monitor_core.c`, read once a second outside the
  cycle): each slave's port error counters (0x0300-0x0313), process data
  watchdog (0x0440-0x0443, counted only in OP and not during a take-down), DC
  time difference (0x092C), sync manager events missed (0x1C32:0B/0C); the
  master's working counter and lost frames. Summaries go to the event log.
- **Explaining**: the event log's "what this means", the diagnosis
  (`diagnose.py`) and the symptom guide name causes in words; *Save report*
  puts the configuration, the diagnosis, the event log, versions and the INI
  lines in one file for a forum post.

## Integration with LinuxCNC

EtherCAT Setup writes into a machine's configuration through a plan
(`integrate.plan`/`apply`): every file change is shown first and the old files
are kept.

**ecat's two HAL files.** The servo thread exists only once `motmod` is loaded
in the machine's first HAL file, so there are two:

- `ecatsetup-load.hal`, the first `HALFILE`: `loadrt ecat
  config=$(INI_FILE_NAME)`, then the configuration's values (joints' scales
  from `[JOINT_n]SCALE`, parameters, `hal-value`s) right after `loadrt`, before
  the machine's own files;
- `ecatsetup.hal`, the last `HALFILE`: `addf` of ecat's functions and the
  connections made in the window (joints to CSP drives, nets, `ecat.0.ready`
  to `motion.enable`, device files' HAL lines).

A file is ecat's by its header's first line, not by its name; a name the user
has taken gives `ecatsetup-2.hal`. Joints' scales live in the INI file's
`[JOINT_n]SCALE` only.

**The HAL principle.** EtherCAT Setup writes only its own files and writes them
again each time. The user's files are changed only where the plan shows it, and
what the user writes there applies before the window:

- The window replaces only what stands in for hardware: lcec's lines and the
  simulation's (a line whose net the simulation writes, or LinuxCNC's own
  output looped back to a pin the window gives a real writer). Such lines are
  commented with `#ecatsetup: `.
- Every other line stays. The window's pins join the user's net, or the
  window's connection is left out and named when the net already has a writer.
- Values are set in `ecatsetup-load.hal` before the user's files, so that HAL's
  own order lets a user's `setp` apply.
- A line not known to stand in counts as the user's: the harmless mistake.

**Still to connect** (`wiring.py`): LinuxCNC's machine pins (home and limit
switches, E-stop, spindle, ...) traced back through the HAL graph (debounce
followed), shown as simulated, open or connected, with the slave pins that can
serve them. POSTGUI lines whose pins exist before the GUI are planned so that
the GUI's readers still get them. `pindocs.py` says what each LinuxCNC pin does
(text from LinuxCNC's documentation, no network).

**From a simulated configuration**: the simulated parts are recognised (a
joint's command looped back to its feedback, `sim_home_switch`, `sim_spindle`)
and replaced. A library file (`LIB:...`) that must change is copied into the
configuration first; LinuxCNC's own files are never changed. A `.tcl` HAL file
is read as the HAL it gives (`haltcl.py`: tclsh with stub halcmd commands).

**A configuration to try** (`tryconfig.py`): a new folder with an AXIS
configuration of its own, a joint per CSP drive in bus order, guessed scales
(100 counts per unit), careful limits, homing in place, then ecat's files
through the same plan, so the window corrects it like any machine. Its INI
file records what was made, and the Joints card shows per joint "guessed",
"kept" or "changed by you" (never "right").

**Starting and running**: *Start in LinuxCNC* (`lcncstart.py`) stops the
workbench and starts `linuxcnc <ini>` in its own session, with its log. *Write*
while LinuxCNC runs (`livehal.py`) turns the plan's HAL and INI changes into
halcmd lines in the running HAL; scales and joints' drive connections only
with the machine off, the rest named for the next start. The window never
moves the machine.

**The HAL check** (`halcheck.py`, `--check-hal`, optional at LinuxCNC's start):
pins in the HAL files that the configuration does not have, pins connected
twice, nets nothing writes, inputs nothing drives, old pin names (`controlword`
for `drv-controlword`). `halpins.py` mirrors the component's pin tables, and a
test compares them.

### From lcec

The component reads only its own configuration. An lcec configuration is
converted once (*From lcec* on the LinuxCNC page, `--import-xml`): generic
slaves convert directly (PDOs, SDOs, DC); a product driver's `modParam`s go
through a translation file per driver (`ecatsetup/lcec/*.yaml`, `lcecmap.py`:
modParams, the settings a driver always wrote, sdoConfig replacements), which is
knowledge of lcec's code, not of the devices. The hal-cia402 component is
replaced by the profile; every other old pin becomes a row with a suggestion
(`linuxcnc.old-pins`), and the plan comments the old lines and adds them back
with new pins. What could not be carried over is named. One master only.

The import keeps lcec's function, also where lcec differs from ETG. Example: lcec
writes `sync1Cycle` (plus `sync1Shift`, on the linuxcnc-ethercat IgH fork) into
the SYNC1 register 0x09A4 as it is; the import makes `sync1-cycles` and
`sync1-shift-ns` that give the same register. lcec's `sync1Cycle="*1"` is
therefore `sync1-cycles: 2` (SYNC1 at every second SYNC0, by ETG.2000).

## Test mode and the workbench

The workbench runs `ecat` in `halrun` with the configuration (the I/O test), so
slaves are tested with the code that runs the machine. Pins are read and set
with `halcmd`; drives and master pins are read-only; set pins go back to 0 at
stop. One test runs at a time over all windows (`testmode.TEST_LOCK`, flock).
LinuxCNC must not run at the same time; watching works against a running
LinuxCNC (read only, plus ecat's unconnected inputs and SDOs through its
master).

Moving a drive (`drivetest.py`), in layers:

- **Nothing moves without a deliberate act**: the drive is enabled only while a
  button is held, and every jog is a held button.
- **The heartbeat**: the drive's `watchdog` pin must keep changing
  (`watchdog-ms` 500 in the workbench); if the window hangs or dies, the servo
  thread shuts the drive down by itself. Safety does not depend on the window
  being alive.
- **Limits in the drive**, where it has the objects: travel (0x607D) around
  the start position, and in PP/PV the maximum profile velocity (0x607F). The
  drive's own values are read first, kept in a file meanwhile
  (`~/.local/state/ecatsetup/drive-limits.json`) and written back at the end
  or after a crash. Its following-error window and torque limit are left as in
  LinuxCNC.
- **A following-error check of its own** in CSP: the profile shuts the drive
  down above `ferror-max`, in the servo thread.
- **Limits in HAL**: a `limit3` in front of `pos-cmd` keeps velocity,
  acceleration and travel low (CSP); in PP and PV the window keeps the target
  within the travel and the velocity within the maximum.
- PP start and homing act only once the drive is in "Operation enabled".

## Tuning a drive

In CSP the position loop is in the drive. LinuxCNC's following error is the
transport delay (the turn-around: no setting removes it), plus the drive's own
lag (velocity over position gain without feedforward), plus a part that
follows the acceleration. EtherCAT Setup's tuning is general for every drive.

**Measuring** (the Response card, `response.py`): the workbench's HAL gets a
`sampler` channel per CSP drive on the jog's signals and, where mapped, the
drive's own following error (0x60F4) and torque (0x6077). A back-and-forth move
is recorded every cycle. `analyse()` takes the lag from the mean error at
constant speed both ways (a least-squares fit of *T v + K a + c*); with 0x60F4
the transport delay is the shift that best explains LinuxCNC's error less the
drive's, and the drive's lag its own error per velocity; without it the delay
is the turn-around. `diagnose()` compares the drive's own target (`pos-fb` +
0x60F4) with `pos-cmd` and the turn-around and says what the parts point at:
the drive's loop, or a delay before it (a command filter, for example). A
torque that stays constant through a move is left out.

**Settings** (`tuning.py`): *Look for settings in the drive* lists those that
may explain the result (by name in the dictionary, values at the end of their
range marked). *Try* writes one with the drive disabled, within its range,
after keeping the drive's own value; *Keep as setting* makes it a setting of
the slave (written at every start, nothing in EEPROM); *Undo* puts it back. Put
back at test stop, window close, and offered after a crash. Every recording
carries the values tried, and the comparison says first what changed since the
last measurement and how the numbers moved.

**Feedforward from LinuxCNC** (see [Feedforward](#feedforward)): the card's
row tries it in the test, and keeps it in the configuration; a measurement with
0x6077 gives the torque per acceleration, fitted against the feedback's
acceleration.

**External tuners** (`externaltune.py`): a program made for one drive (DJR A6
Autotune for the StepperOnline A6-EC) is a welcome complement. The Response
card hands the bus over to it: the workbench and the idle master stopped, the
program started with a setup for the one drive (position, scale, travel, the
joint's limits, interface, period), and the idle master started again when it
is closed. Settings of objects the program tunes are named first, since ecat
would write them over the tuning at every start.

## Quirk files are notes

Up to OP, a device's SII, ESI file, dictionary and the standards (ETG.1020, CiA
402, ETG.5001) are enough; after OP the manual governs. So a device file
(`ecatsetup/devices/*.yaml`, a user's own in `~/.config/ecatsetup/devices/`) is
a note with a little that a proposal takes:

- `name`, `match` (vendor, product, revisions), `notes`: a text shown on the
  slave page; a sentence naming an object becomes that object's tooltip, one
  naming an error code is shown with the code;
- `pins` and `settings` a proposal takes (a user's file may name pins: a
  machine's choice);
- `hal`: HAL lines, from the program's own files only (`quirks.SHIPPED_ONLY`):
  a recipe the program carries and tests.

A user's file is laid over the shipped one for the same device. The old fact
keys (`commands`, `limits`, `homing`, `tuning`, `measure`, `position`,
`errors`, `lcec`) are read no more. Device files act only through what EtherCAT
Setup writes or does; the component never reads them, so the written
configuration stays complete and predictable.

## Real-time check

The Real-time tab (`gui.TimingPage`) and `ecatsetup --rt-check` measure a
LinuxCNC computer's timing, say where a delay comes from, and suggest and try
changes one at a time with the evidence beside each. It is for a computer we
know nothing about and cannot reach: everything that is known goes into the
program as data that can be read and checked.

**The period's budget**, layer by layer: wake-up latency, thread time, I/O
(EtherCAT `send-offset` and working counter; Mesa's read time and packet
errors), DC and PLL, the drive. The result is "X us left; Y of it goes to Z",
and whether the work is done.

| Layer | Measure | Sources shown with data |
|---|---|---|
| The thread wakes late | each cycle's lateness (`ecat_rtprobe`), `rtla timerlat` | interrupts and softirqs on the real-time CPU, SMIs, ACPI GPEs, C-state exits, frequency, throttling |
| The thread runs long | HAL functions' `time`/`tmax` | which function |
| The I/O | send-offset spread, bad cycles; hm2 read time | IRQ placement, coalescing, EEE, ASPM |
| DC and PLL | `pll-err`, shift, turn-around | the Synchronisation card |

**Modes**: *Measure only* needs no sudo and changes nothing; what needs root
(SMIs, rtla) is shown as not measured. *Measure and change (sudo)* runs each
change after the user says yes (`sudo -n` from the window, the commands shown
for a terminal when sudo wants a password).

**Ways to measure**: threads only (`halrun` with the INI's threads, no I/O);
with the bus (ecat in the test's HAL); beside a running LinuxCNC (attach: the
probe added to its threads and taken out at the end, the HAL functions' times
and the I/O driver's counters read; nothing that talks to the user's hardware
is loaded). Load: at rest, `stress-ng`, or the computer used as usual.

**The probe** (`component/ecat_rtprobe.c`, shipped beside `ecat.so`): `loadrt
ecat_rtprobe names=...` exports one function per thread, put first with `addf
<f> <thread> 1`; each run writes `rtapi_get_time()` into a ring in
`/dev/shm/ecat-rtprobe` (no system call, no lock). `rtcheck.Recorder` reads it
every 50 ms. The lateness is the running sum of (delta - period) against its
smallest value in the 50 ms before: the thread wakes on a grid. A module of its
own was needed because HAL loads a component once, and a configuration's own
`sampler` or `timedelta` would block a second instance. `rtla` is not run
beside LinuxCNC: it switches tracing on and off on the real-time CPU.

**The poller** (`rtpoll.py`, standalone so it runs as `sudo python3 -I`): every
10 ms on the other CPUs, the real-time CPUs' interrupts, softirqs, idle state
entries, frequency, throttling, GPE counts and (as root) SMIs. `correlate()`
counts per counter the spikes whose time window holds a growth, against chance;
a counter in at least half the spikes (and 3), twice as often as chance, is a
suspect. A correlation is a reason to suspect; the A/B measurement of a change
is the proof.

**Honest numbers**: the baseline is measured twice and the difference is the
noise; a change counts only beyond it. Percentiles and counts over thresholds
beside the maximum; "no spike" with a Poisson bound and the run length needed
for a claim. Every run keeps the inventory it ran under.

**The rule catalogue** (`ecatsetup/rtrules/*.yaml`, a user's own folder beside
it; `rtrules.py`): each rule has `when` (a safe expression over `evidence()`:
no names but its own, a few functions), the cause, the action (run-time,
permanent, BIOS, advice, measure; commands, kernel parameter, risk, cost), the
expected effect and its check, the undo, the source and whether it was seen on
our computers. `each:` applies a rule to every interrupt, card or function;
`fallback:` gives the general action only where no specific rule matched; a
suspect counter no rule explains is named as unexplained, never guessed at. The
catalogue covers what matters on LinuxCNC computers in general (kernel, CPU,
devices, network cards, LinuxCNC), and each rule has its own present/absent
tests on recorded data (`tests/test_rtrules.py`), so a run from a computer we
never saw (`--from-run`) becomes a test.

**I/O cards are the exception** to "interrupts off the real-time CPU": the
userspace master and `hm2_eth` both wait for the answer in the servo thread, so
their card's interrupts belong on that CPU (`ethercat-nic-irq-cpu`,
`mesa-nic-irq-cpu`). With IgH's kernel master the card counts as EtherCAT's
only with `ec_generic`; a native driver (`ec_igc`, ...) takes the card from the
system and polls it, so there is no interrupt for the rules.

**Changes and taking them back** (`rtflow.py`): every change is an entry in
`~/.local/state/ecatsetup/rt-changes.yaml` (before and after, the undo command,
the runs that are the reason it was kept); `rt-undo.sh` has every undo in
reverse order. A command that fails undoes the ones before it. EtherCAT Setup
makes no lasting change: *Manual changes...* (`rttodo.py`, `--rt-todo`) lists
the lasting forms to make by hand (the GRUB line with the parameters merged,
sysctl and module option files, a oneshot systemd unit), with the way back.
Nothing is changed in the BIOS.

**The measuring state** beside the tab's title (`rtstate.py`): no master,
master and NIC, slaves in OP with a servo cycle. The window starts only what a
state lacks and it may start itself (the master, the workbench), never
LinuxCNC.

## The Help tab

Users do not edit the configuration, so the user documents
(`getting-started.md`, `ecatsetup.md`, `reference.md`) teach the window, and
they are reachable from it:

- `helpdocs.py` (no Qt) splits the documents at their headings with GitHub's
  anchors, follows the links between them, searches (every word in a section's
  own text, title hits first), and maps tabs, slave kinds and cards to sections
  (`TOPICS`). `tests/test_helpdocs.py` checks that every topic and link exists:
  renaming a heading means changing `TOPICS`.
- `helpview.py` shows them in a `QTextBrowser` with Qt's Markdown (no network,
  no new dependency): Back, Contents, a *Here* line, search.
- F1 opens the page's topic (on the Bus page the chosen slave's kind), F1 again
  or Esc returns; a card whose title is a topic has a `?` button.
- The documents are installed with the program; `$ECATSETUP_DOCS` overrides.

## The window's languages

The window is in technical English (the source), EN casual (`en-plain`, for
someone new to EtherCAT), Swedish, German, French, Spanish and Italian
(`ecatsetup/lang/<code>.yaml`, English text to translation). The documentation,
the report, the files written and the command line stay English.

- `i18n.tr()` gives the text in the chosen language; `ntr()` for plurals (whole
  sentences); `N_()` marks module data translated where it is shown. `tr()` is
  English until the window calls `use()`, so the command line is English.
- Never translated: text written to a file, sent to halcmd, sudo or a tool,
  saved, used as a key or compared. Saved data stays English and is translated
  where it is shown; a decision that matched English words counts kinds
  instead.
- The real-time rules' and the symptoms' prose is translated before its fields
  are filled; commands, kernel parameters and keys stay.
- Not translated: the Help tab, LinuxCNC's pin texts, device notes, object
  names from ESI/SII/CoE.
- `tests/test_i18n.py` checks that every language has every text with the same
  placeholders; `tests/test_i18n_files.py` that the files written come out byte
  for byte the same in a made-up language.

**EtherCAT terms**: slave and master by default, or ETG's SubDevice and
MainDevice (File menu); the choice follows into the files and the component's
messages (`ecat_terms.c`, `lang/etg`).

## The IgH kernel master

ecat runs on an unmodified IgH kernel master 1.7 or newer (openSUSE's
`science:EtherLab` packages, which lcec users already have) as well as on the userspace master
([MetalMusings/ethercat](https://github.com/MetalMusings/ethercat)), from one
package (see [The loader and the two masters](#the-loader-and-the-two-masters)).
What only the userspace master has is left out by the `EC_HAVE_*` flags its
`ecrt.h` defines, or made up for in ecat:

| Userspace master | With IgH's kernel master |
|---|---|
| frame statistics (`frames-lost`, the input frame's wait) | `frames-lost` stays 0 (the window leaves its row out); the input frame is known to be back when the sync monitor datagram queued after it (`ecrt_master_sync_monitor_queue()`, a read of 0x092C) has an answer |
| `dc_sync_failed` per slave | ecat applies the same rule from the monitor's reads of 0x092C, once a second for every DC slave but the reference clock: no read within 10 us in the 5 s after the slave is online sets `slave-dc-sync-failed` and `dc-sync-failed`, shuts the drive down and drops `ecat.0.ready`, until the slave is offline (`ecat_dcsync_*`) |
| `ecrt_master_request_al_state()` (stop guard, take-down) | the tool's `EC_IOCTL_SLAVE_STATE` on a device file of ecat's own, from the guard task |
| the master's messages in the event log | the kernel log (`journalctl --dmesg`), in the window and the report |
| IRQ thread priority, coalescing at open | not ecat's: the native drivers poll the card |
| the frames' round trip (`ethercat-uspace roundtrip`) | not measured; the Timing tab says so |
| SDO timeout, complete access from subindex 1 | not available; a warning, and the SDO timeout is not offered |
| EoE host address | the system's network configuration; the lines shown |

Auto shift needs nothing from the master: `send-offset` and `read-offset` are
ecat's own times, and the slaves' margins come from register requests. Both
masters hand the activation to the helper thread.

EtherCAT Setup with the kernel master (`masterkind.py`: a master counts as
installed when its part and its master are; `ECAT_MASTER` overrides; else the
configuration's `master.variant`, else the loader's rule):

- the bus is read with IgH's `ethercat` tool, whose output EtherCAT Setup
  reads the same way;
- *Start the master* is `sudo systemctl start ethercat`; the card is the one
  `/etc/ethercat.conf` names (`MASTER0_DEVICE`, a name or a MAC address), and
  the configuration's `interface`, `transport` and `irq-cpu` do not apply;
- the I/O test needs the master loaded and leaves it loaded;
- a switch from one master to the other is a plan that is shown, never run;
- when the kernel master does not answer, `kernelcheck.py` names the first
  thing wrong, bottom up (module built for the running kernel, loaded, service
  log, version, device file, `MASTER0_DEVICE`, waiting for its card and why,
  link, slaves), read only, with the command that shows more and a pointer to
  IgH's documentation;
- the Master card's *EtherCAT master* row appears only when both are
  installed; texts name the kernel master's commands in every language.

## Not supported

- More than one master or bus: a configuration has one `master`, and the
  component's pins are `ecat.0.*`.
- SoE drives, safety devices, and devices that need per-cycle logic no profile
  has (they stay with lcec).
- CST mode in the cia402 profile.
- Identifying slaves by more than position and type: some report serial number
  0, so swapped drives of the same type are found by testing (jog X, see which
  motor moves).
