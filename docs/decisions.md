# Decisions

The choices that shaped ecat, with the reason for each and what replaced it
where something did. Grouped by subject; newest first within each group.
"The user" is the project's maintainer. How things work now is in
`design.md`; the measurements behind several decisions are in
`measurements.md`.

## Scope and architecture

### The linuxcnc-ethercat IgH master is refused (2026-12-27)

ecat 1.0 does not run on the IgH master of github.com/linuxcnc-ethercat/ethercat.
Its 1.7 calls itself 1.7.0, but `ec_slave_config_state_t` is 8 bytes instead of
4 and `ec_slave_info_t`'s fields after `ports` are 2 bytes on, under the same
`libethercat.so.1`. ecat, built against IgH's headers, would read wrong fields
and overwrite memory every cycle. That 1.7 is a development branch with release
candidates only, with few downloads. The loader refuses it when its library has
one of its own functions (`ecrt_slave_config_reinit_done`,
`ecrt_master_sii_read`, `ecrt_master_rescan`); the kernel master check of
EtherCAT Setup says the same. A part built against its headers can come once
its 1.7 is released (the user, 2026-12-27).

### No multi-rate bus in ecat (2026-12-27)

A bus faster than motion needs no code in ecat. LinuxCNC's motmod runs the
trajectory planner and the kinematics every `traj_period_nsec` and interpolates
between their points in the servo thread; ecat runs in the servo thread at the
bus period. The user closed the idea with a short note on how to do it
(docs/ecatsetup.md "Bus faster than the trajectory planner").

### The SYNC1 shift apart from the SYNC1 cycle (2026-12-27)

ecat gives `ecrt_slave_config_dc()` (n - 1) x SYNC0 as the SYNC1 cycle and the
SYNC1 shift as `sync1_shift`. IgH rounds the DC start time to steps of the SYNC0
cycle plus the SYNC1 cycle. With the shift in the SYNC1 cycle, the step is no
multiple of the cycle, and SYNC0 starts at a random phase at each start.

Conflict with ETG.2000: the register 0x09A4 should be CycleTimeSync1 -
CycleTimeSync0 + ShiftTimeSync1. IgH documents that value for `sync1_cycle` and
ignores `sync1_shift`; the linuxcnc-ethercat IgH fork adds `sync1_shift` to the
register. So the register is ETG's value on the fork only. On IgH 1.7 and the
userspace master SYNC1 comes the shift early (EL72xx 1 us, ELM 10-20 us). A slave
without a SYNC1 shift (all slaves tried so far) gets the same register on every
master. The userspace master writes ETG's register too from the version after
1.11 on (cycle + shift, as the fork). The user chose this (2026-12-27: IgH will not be changed, something that
works). Replaces the register value of 2026-11-21.

### IgH 1.7 and the userspace master 1.11 at least (2026-12-26)

1.0 needs IgH's kernel master 1.7 or newer and the userspace master 1.11 or
newer. The loader refuses an older kernel master; an older userspace master
stops the load with the missing function's name. IgH 1.6's EoE thread drops
CoE answers while an EoE device is up, and openSUSE's `science:EtherLab` offers
only 1.7. The fallbacks for older masters, the EoE note in *Diagnose* and its
udev instruction are gone (the user: "vi kräver igh 1.7"). Replaces "1.6 or
newer" in the decision below.

### One package for both masters (2026-12-25)

ecat runs on IgH's kernel master (1.6 or newer at first, 1.7 since 2026-12-26,
the master lcec users already have) and on the userspace master, from one package. `ecat.so` is a loader
that opens `ecat_uspace.so` or `ecat_kernel.so` (`master.variant`, else the
one installed, the kernel master's while `/dev/EtherCAT0` exists). The package
only `Recommends` the masters. In EtherCAT Setup, switching master shows a
plan; it never runs it. Replaces "only the userspace master" (2026-11-08).
Released in 1.0, built against uspace-v1.11 (the user, 2026-12-26).

### Free joints kept apart from main (2026-12-24)

Joint release, free/assist pins and `--record-path` need LinuxCNC changes
(motion's `joint.N.release`). They stay on branch `free-joint`, not on
`main`, until LinuxCNC has them.

### Stay on IgH, not SOEM (2026-12-11)

SOEM was weighed as the master; it gives no gain now. Still in force; may be
raised again when there is a reason.

### Upstream: ecat breaks with lcec (2026-11-10)

No backward compatibility with lcec, and lcec's later changes are not pulled
in: the code taken from lcec is ecat's own. lcec configurations come over by a
one-time import. The userspace master (MetalMusings/ethercat) is not part of
the break: it is developed with ecat.

### One master, one bus (2026-11-10)

A configuration has one `master`; the component's pins are `ecat.0.*`. From
lcec (`lcecxml.load`) refuses more than one master.

### Slaves identified by position and type (2026-11-10)

Some slaves report serial number 0 (the ECT60), so nothing better is known.
Swapped drives of the same type are found in test mode (jog and see which
motor moves), not automatically.

### The name `ecat`; only its own file at run time (2026-11-08)

The component is `ecat`, not `lcec_uspace`, so that lcec's forum answers and
XML documentation are not taken to apply. It reads only its own configuration;
lcec XML is converted once by EtherCAT Setup, which shows what could not be
carried over. Rejected: reading both formats at run time (the break only put
off), and no import at all.

### Decision: profiles with quirks, no product drivers

Decided 2026-11-10. Devices are supported through standard profiles (cia402,
MDP, encoder, generic) plus quirks as data; lcec's 57 per-product C drivers are
not brought over, not even as a fallback. Why: about ten of them re-implement
CiA 402 for one vendor each; a new device should not need C code and a
release; the configuration then holds everything written to a slave; lcec's
`modParam`s split into settings, PDO/profile choices, and per-cycle logic, and
only the last needs code. Cost accepted: SoE drives, safety devices and a few
special terminals are not supported (users keep lcec for them). A small
product (EL7041) gets a quirk file, not code. Quirk files became notes on
2026-11-28 (below).

### Several masters, the master built into the window: not done (2026-11-08)

EtherCAT Setup reaches the bus through the master's own tool and through
`halrun` with `ecat`. A master inside the program would be a third way with
behaviour of its own; only if the two prove insufficient.

### Kernel-mode master: a non-goal (2026-11-08, replaced)

Only the userspace master was supported. Replaced 2026-12-25 by one package
for both masters.

## LinuxCNC versions

### `0.11.x` closed (2026-12-25)

The 2.9 maintenance branch never took a fix; it is ecat-v0.11 as released.
2.9 has been built from `main` since ecat-v0.22.

### `Depends: linuxcnc-uspace (>= 1:2.10.0~pre2)` (2026-11-28)

A forum user's `2.10.0~pre1`, from before the HAL API break, accepted the
package and ecat did not load. The 2.10 package now requires pre2, and
`lcnc_env.unsupported()` says so in the window, `--check` and Apply.

### Decision (2026-11-17): one code base for 2.9 and 2.10

Replaces the 2.10-only decision of 2026-11-11, because users on 2.9 need ecat.
`main` is built for both; the code is written against 2.10's HAL API and
`component/ecat_hal.h` is the only place with `#if HAL_API_VERSION`. Target
LinuxCNC 2.9.4 or newer (Debian 13's own package, Debian 12 via linuxcnc.org;
2.9.7 was said first, 2.9.4 chosen the same day), shipped as a deb; 2.10 as
the run-in-place archive until it is released, then a deb. 2.9 supported until
some time after 2.10's release. Where the series differ, 2.9's terms apply:
32-bit integer pins, LINT/ULINT as `real`, HAL names of at most 47 characters.

### Old decision (2026-11-11, replaced): ecat moves to 2.10 only

ecat written for 2.10's HAL API only, no compatibility layer; ecat-v0.11 the
last release for 2.9, a branch `0.11.x` for its fixes. Why: 2.9 is not
developed further, and supporting both costs two builds and pins that behave
differently. The layer (then `hal29.h`) was weighed and rejected, and named
"the way to go if a backport is ever needed". Replaced 2026-11-17 by one code
base, which is that layer.

### 64-bit pins on 2.10's terms (2026-11-11)

Integer pins are 64-bit; a command written to a narrower PDO entry is clamped
to the entry's range, raw bit patterns are masked; counters that wrap at 32
bits are extended to 64 in the component; LINT/ULINT become integer pins. The
old `hal-type` spellings are still read. Still in force on 2.10; on 2.9 see
above.

## The configuration and LinuxCNC's files

### The configuration in the INI file (2026-12-14)

The bus is in the INI file's `[ETHERCAT]`, `loadrt ecat
config=$(INI_FILE_NAME)`; the wiring (joints, nets, params, `hal-value`) only
in ecat's two HAL files, read back (`halwiring.py`) instead of a checksum.
Why: one place, where LinuxCNC's own files are, with no fact written twice and
a hand change that applies. HAL alone cannot hold it: the pins must exist at
`loadrt`. Replaces `ethercat.yaml` (2026-11-08); from 1.0 it is only moved
into the INI file (below).

### `ethercat.yaml` not read from 1.0 (2026-12-26)

The component refuses an `ethercat.yaml` and names the move; EtherCAT Setup
reads one only to move it into the INI file, and never writes one. The YAML
text inside stays: the INI lines are turned into it, and libyaml reads it (a
new parser gives risk, no gain). Tests of the reader still use YAML text
(`ecat_config_load_yaml`). Replaces "YAML stays readable for several months"
(2026-12-15), shortened by the user for 1.0.

### `[ETHERCAT]` placed last in the INI file (2026-12-15)

The section is long and seldom changed by hand, so Write moves it to the end
of the file; the rest of the file stays as it was.

### `COMM_TIMEOUT` at least 3 s (2026-12-15)

Task's first motion command waits `[EMCMOT]COMM_TIMEOUT` (1 s default) while
the HAL files load; ecat's `loadrt` left 0.04 s of it. Write sets at least
`MIN_COMM_TIMEOUT` (3 s); the start check was made faster too.

### Save is Write when a machine is chosen (2026-12-14)

With a machine's INI file chosen, Save, Ctrl+S and the save question write the
machine (Write); Save as is only for an INI file of the bus alone. *Open the
INI file...* is the one way to an INI file.

### The HAL principle: EtherCAT Setup writes only its own files (2026-12-07)

Its own files are written again each time; the user's files change only where
the plan shows it, and the user's lines apply. Only what stands in for
hardware (lcec's lines, the simulation's) is commented. Values (scales,
params, `hal-value`) are set in `ecatsetup-load.hal` right after `loadrt`, so
a user's `setp` wins by HAL's own order. A line not known to stand in counts
as the user's: the harmless mistake. Weighed and left: one HAL file only, a
block inside the user's file, a three-way merge, a run-time check in the
component. Replaces commenting out every clashing user line (up to 0.29).

### Joints' scales in the INI file only (2026-12-06)

Each joint's `pos-scale` comes from `[JOINT_n]SCALE`, set in
`ecatsetup-load.hal`; before, `ethercat.hal` had the number. From a forum
user's findings.

### ecat's HAL files renamed (2026-11-29)

lcec configurations often have their own `ethercat.hal`. 0.27.1 renamed the
user's file; the user chose that ecat gives way instead, with fixed names
(docs and forum help must be able to name them): `ecatsetup-load.hal` and
`ecatsetup.hal`. Ownership is the header's first line, not the name.

### Users do not edit the configuration (2026-11-20)

The configuration is written by the window; user documents do not teach its
format, which lives in reference.md only. Still in force (now for
`[ETHERCAT]`).

### Scaling in HAL (2026-11-10)

As in lcec, joints are scaled in HAL (`pos-scale`), not in the component's
configuration. Where the number lives changed on 2026-12-06 (above).

### Gantries in the user's HAL files (2026-11-10)

EtherCAT Setup connects joints to CSP drives; gantries with their own
components and CSV drives stay in the user's HAL files, and a gantry joint
gets a warning to home it through LinuxCNC.

## The cia402 profile and safety

### `ecat.0.ready` drives `motion.enable` (2026-12-20)

Write connects `ecat.0.ready` to `motion.enable`, with one cause line for why
it fell (link, slaves not in OP, working counter, DC sync failed). Warnings as
a separate level were set aside (branch `warnings`).

### 0x6061 wanted with one mode (2026-12-15)

Without the mode display the profile cannot see a drive that is not in its
mode. The PDO fit prefers a way that also has 0x6061 and recommends it; a
vendor's predefined set without 0x6061 is kept (the set tried in that mode),
with only a warning.

### Every enable in CSP waits for `pos-cmd` (2026-12-14)

The profile holds the drive's position until `pos-cmd` is within
`SYNC_COUNTS` (10 counts) of it, on every enable (`waiting-for-cmd`), as a
mode change and homing already did. Why: a drive that is not a joint has
`pos-cmd` 0, and enabling it jumped the target to 0 in one cycle (a forum
user's "enable works one time and not the next"). Released in 0.34.

### `drv-controlword` and `drv-opmode` (2026-12-14)

The profile's copies of 0x6040 and 0x6060 were `controlword` and `opmode`,
names that read like pins to drive with (a forum user `setp` them). The `drv-`
prefix says what the profile writes; the HAL check names old names in a
machine's files.

### The single-miss rule (2026-12-05)

A missed cycle is a misconfiguration to fix, not to normalise, but stopping the
job for one is too harsh. One cycle with an incomplete working counter (after a
complete one, every slave in OP) is held on the last valid inputs and reported
to the operator; two in a row are bus loss and shut the drives down. The
automatic SYNC0 shift likewise ignores a single late frame
(`LCEC_AUTOSHIFT_OUTLIERS` 3 within 10 s).

### Homing errors with `home-hold` only stop the homing (2026-11-25)

Through cia402_homecomp (`home-hold`), a homing error, timeout or travel limit
stops the homing and sets `home-error`; the drive is not shut down. Through
`index-enable` it still is, since motion learns of a failure only by the
fault.

### CiA 402 homing: `index-enable` and the drive's own homing (2026-11-10)

No homing module: the drive homes (`modes: [hm]`) and `index-enable` hands the
result to LinuxCNC, in the drive's own coordinate. cia402_homecomp is offered
beside it as a test (2026-11-25), only when LinuxCNC already has the module;
EtherCAT Setup never builds it.

### Safety first in the profiles (2026-11-09 on)

A drive is enabled only on `enable` and in the configured mode, holds its
position until "Operation enabled", and is shut down (until `enable` drops) on
a fault, leaving "Operation enabled", an enable timeout, bus loss, the
watchdog, a non-finite command, or the DC sync check. Still in force; the
rules are in `design.md`.

### The drive's mode as a setting, no hidden SDO (2026-11-21)

The component's hidden SDO write of 0x6060 at load is gone: the mode is a
setting 0x6060:00 or the ESI's InitCmd (`from: profile`), and the check refuses
a configuration where the mode is neither set nor seen. Why: the configuration
says everything written to a slave. Replaces the SDO write of 2026-11-17.

### Drives that deviate from CiA 402: four levels (2026-12-01, partly open)

Deviations are data, not interface: no controls for them in the normal flow.
Level 1 (only in pins HAL sees) is solved with bit pins, and the Switches card
follows a slave's own bit pins on 0x60FD (built). Level 3 fixes are named,
off-by-default profile parameters. Level 4 runs as `generic` with a separate
HAL component, its safety cost stated. Level 2 keys and whether device files
may carry fixes are not decided.

## Timing

### No busy polling in ecat (2026-12-24)

Busy polling in the userspace master's XDP receive was built (c23874c) and
reverted (9342050): the kernel saw the frame sooner, but the cycle spent the
saving on the NAPI work the interrupt thread did before. No gain in `halrun` or
in LinuxCNC.

### The servo thread woken from DC: dropped (2026-12-21)

Starting the thread each cycle on the SYNC0 grid needed a changed rtapi_app.
It passed the DC measurement's noise straight into the next start and was more
sensitive to the computer's jitter than the PLL, with no start-up gain. Not
worth a LinuxCNC of our own. Proposing rtapi changes again is welcome.

### Bus-driven cycle step 1a: dropped (2026-12-21)

Of the "way C" plan, the measured auto-shift margins (slaves' ESC event times)
were built; step 1a was dropped, and 1b is the DC wake above.

### Turn-around of one cycle, chosen by the user (2026-12-19)

`master.dc.turnaround-cycles: 1` sends a second, input-only frame at the start
of each read, so inputs answer the previous cycle's outputs, as on a Mesa card.
It costs a wait in the servo thread (about 37 us), one FMMU per slave and one
frame more. Chosen on the Master page; 2 stays the default. Released in 0.37.

### Never toggle a drive's mode as a measurement (2026-12-19)

Some hundred CSP/CSV switches while disabled made an ECT60 run the wrong way
until power-cycled. The frame probe refuses mode toggling.

### Interrupt pinning and priority put back at stop (2026-12-13)

The master pins the NIC's IRQs and raises their threads above the servo thread
(`irq-cpu`), and since uspace-v1.10 puts both back when it closes. With an
older master ecat raises them itself and nothing is put back.

### The card's interrupt threads above the servo thread (2026-12-05)

With `irq-cpu`, the NIC's interrupt threads run at FIFO 99: a frame that came
back while the servo thread ran used to wait for it. No lost cycle in any step
at 125 us after the change.

### Servo period check judged by lost cycles (2026-12-05)

*Servo period check* gives as its verdict the lost cycles per load step at the
period in use. Why: the estimate (latest send plus longest round trip, a
quarter free) asked for 214 us where 125 us lost none in three minutes. The
estimate stays as a hint.

### L2 cache partitioning not used (2026-12-05)

Splitting the N100's L2 (Intel CAT) for the real-time CPU made late frames
worse (77 and 13 lost cycles in 3 minutes against 2): the other CPUs miss more
and load the memory path. Warming the servo thread's memory from an idle thread
also made it worse. Not to be proposed again.

### The DC reference clock per ETG.1020 (2026-11-16)

The first used slave with `dc:` on the bus is the reference clock
(`ecat_ref_clock_choice()`), not the first DC-capable slave if it is unused.
The master was fixed to select it at once and to request OP for the reference
clock only when the application configured it.

### `servo-thread-follows-ref-clock: true` recommended (2026-11-14)

With `false` the slaves' clock wanders unless the reference clock is synced
every 1 to 100 cycles; `true` is the recommendation.

### Turn-around: two cycles, a configuration error at three (2026-11-09)

The cia402 profile counts on two cycles from output to status (`STATUS_CYCLES`
2, SYNC0 after the frame, `sync0-shift-ns: auto`); three cycles is a
configuration error, not something to design for. A single late frame does not
move SYNC0 (2026-12-05). To be confirmed in use: drives that update status
later may need more cycles. One cycle became an option on 2026-12-19.

### Event log explains offline reports; no component change (2026-11-13)

Working-counter drops while the bus climbs back after a cable pull are shown as
information, with their reason, when the events before them explain them.
Enough; the component is not changed for it.

## The master's start

### The XDP program stays on the card (2026-11-15)

Attaching an XDP program restarts the link (2-3 s). The master attaches its
program once and leaves it; the next master only binds its socket. The
question to restart the idle master after an I/O test stays; a service that
keeps the idle master running was put off, and not to be offered again
(2026-11-29).

### Master start through sudo after the user confirms (2026-11-12)

The window and `--propose`/`--diagnose` offer `sudo ethercat-uspace start`
(the window with `sudo -n`, never as root), shown first as a plan.

## PDOs, ESI and devices

### Quirk files are notes (2026-11-28)

Up to OP the SII, ESI file, dictionary and standards are enough; after OP the
manual governs. A quirk file is `name`, `match`, `notes` and what a proposal
takes (`pins`, `settings`, the program's own `hal`). The fact keys and the
*Remember ...* dialogs went. "We have to start somewhere and it may be
simple"; revisit after feedback. Replaces the fact kinds of 2026-11-26/27.

### Pin names kept; HAL lines only from shipped files (2026-11-28)

*Start over from the bus* keeps the pin choices of objects that stay
(`config.keep_pins`). A user's quirk file may name pins, but `hal` is read only
from the program's own files (`quirks.SHIPPED_ONLY`): HAL lines are a recipe
the program carries and tests.

### lcec's translations apart from the device files (2026-11-28)

What lcec's drivers wrote (type names, modParams, sdoConfig replacements) is
knowledge of lcec's code, not of devices. It moved to `ecatsetup/lcec/*.yaml`,
shipped only, used by From lcec and `--import-xml` alone.

### PDOs on a mailbox sync manager: a narrow fix (2026-11-28)

Not standard, so the component clears SM0/SM1 only when they are below the
first SM the file configures and the master's default list has PDOs there,
with an event log line. A standard device gets the same calls as before.

### The switch layer removed (2026-11-27)

The switch test, input names, inputs dialog and their quirk keys duplicated
what the Settings card and pins already show and could never be general. Kept:
the three 0x60FD bits 0-2 the standard gives; *Watch* on the SDO card in its
place.

### Following-error window button removed (2026-11-27)

The Settings card's *Suggest following-error window* (2026-11-13) went:
LinuxCNC's FERROR and the workbench's own check watch the error. The card asks
for the velocity limit a PP or PV drive needs instead.

### Device facts: property, advice, experience (2026-11-27, mostly undone)

A quirk fact is a property; advice is derived by general code; experience is
marked with its context. The configuration stands alone and quirk data is
advice only. Most of what was built from it went the next day (quirk files are
notes); the Bring-up card and Watch stay.

### Shared device data (2026-11-26, closed 2026-11-29)

No review before use, the user reviews each fact at use; a data repository of
its own, CC0, fetched only on request; sharing strips the machine's choices.
No quirk editor: each fact kind is edited on the card that uses it. The user
closed how sharing is to be used on 2026-11-29; the prototype stays.

### Choosing the PDOs: a recommendation, chosen by hand (2026-11-22)

A better PDO assignment is a recommendation, applied only when the user chooses
it; the profile is chosen in the window, never switched automatically; the
order is slave, profile, its choices, then the PDOs they need. Every PDO is
shown, what does not suit marked. The vendor's own sets come first, then an own
mapping in the open PDOs, then fixed PDOs.

### ESI InitCmds kept apart as `init-cmds` (2026-11-21)

InitCmds are the vendor's and settings the user's: a block of their own with a
Use box per row (`disabled: true` keeps Update from bringing a row back).
Templates: the cycle time now, the rest when a device needs it; SO refused
until a device needs it. Replaces "InitCmds as settings" (never released).

### Serial channels as a pty (2026-11-15)

Modbus RTU to a VFD through mb2hal is a must: a channel shows up as a pty with
a stable name, so programs need no change; the baud rate follows the program,
parity and data bits come from the configuration. CUSE is kept as a later
swap; IgH's tty module is not used, so the channel works on either master.

## EtherCAT Setup, the window

### EtherCAT terms as a choice (2026-12-18)

The window's EtherCAT terms are chosen in it, slave/master by default
(SubDevice/MainDevice the alternative). A SubDevice/MainDevice-only build was
published as a trial (0.36-subdevice1), not on `main`.

### Net, not signal; EtherCAT, not ecat (2026-12-17)

A HAL signal is a "net" in the window and docs, its ends "pins". Window texts
say EtherCAT for the EtherCAT side, ecat only for the component.

### Master (idle) and (cyclic) (2026-12-16)

Never "free master" in the window: IgH's idle phase and ETG's cyclic.

### The window's languages (2026-12-16)

The window in technical English (the source), EN casual for newcomers, SV, DE,
FR, ES, IT; documentation, report, files and command line stay English. Saved
data stays English and is translated where shown. Every new or changed window
text gets its translations in the same commit. EN casual keeps its own text
for renamed keys.

### The window's wording (2026-12-10, 2026-12-14)

For technicians: exact terms, short; neutral noun-phrase headings with no
"you" and no questions; status lines say what is next; buttons keep the verb;
one word, one thing. The md documents may address the reader.

### A configuration to try: guesses, no questions (2026-12-14)

*Make a configuration to try...* guesses (100 counts per unit on every axis,
careful limits, homing in place) instead of asking. Deriving the scale from
0x608F/0x6091/0x6092 or quirks was declined. The Joints card shows "guessed /
kept / changed by you", never "right".

### No moves from the window while LinuxCNC runs (2026-12-14)

Write while LinuxCNC runs applies HAL/INI changes live; scales and joint
connections only with the machine off; the window never moves the machine.

### External tuners are a complement (2026-12-10)

ecat's own tuning (the Response card) stays general for every drive; a program
made for one drive (DJR A6 Autotune) is a welcome complement, handed the bus
from the Response card.

### Gantry homing coupling: built and reverted (2026-12-02)

Coupling a gantry's drive-homed joints was not good enough and was reverted;
only a card warning recommending homing through LinuxCNC remains.

### Test mode uses halcmd, not the `hal` module (2026-11-09)

halrun's `unload all` would SIGTERM the window if it used LinuxCNC's Python
`hal` module. Replaces the draft's `hal` module.

### The real-time check makes no lasting change (2026-11-17)

EtherCAT Setup writes a list of permanent changes (GRUB, systemd) for the user
to follow, never makes them; nothing in the BIOS. Run-time changes are logged
with their undo; taking back is by hand, with an undo script. The rule
catalogue covers cases not seen here too.

## Process

### Release notes per release (2026-12-14)

Every release gets `release-notes/ecat-vX.Y.md`, a short "What's new" for
users ending with what is not yet tried on a bus; CI puts it first in the
GitHub release.

### Full suite in one process before a tag (2026-12-10)

The parallel run is the everyday check; the one-process suite (finds tests
that leak state) must be green before a tag. Otherwise run the tests the
change touches (2026-11-21).

### Documentation checked before each pre-release (2026-11-26)

Docs against `git log` since the last tag, translations complete, each card's
F1/`?` entry (`helpdocs.TOPICS`) to the right heading.

### Commit when finished; push only when asked (2026-11-14)

Finished, tested and documented work is committed without asking; push, tag
and release only on the user's word.
