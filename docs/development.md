# Developing ecat

For whoever works on ecat itself: how to build, test, package and release it,
and where the code is. The other development documents:

| Document | What it holds |
|---|---|
| [design.md](design.md) | How ecat works now, in particular what it does differently from lcec |
| [decisions.md](decisions.md) | The decisions, with their reasons, and those replaced or dropped |
| [measurements.md](measurements.md) | Tests at the machine and measurements: the evidence |

## Build and test

```
scripts/run-tests                          # Python tests, modules in parallel
scripts/run-tests gui wiring               # only some modules
python3 -m unittest discover -s tests      # Python tests, one process
make -C component                          # ecat.so (the loader), ecat_uspace.so, ecat_kernel.so
make -C component check                    # C unit tests
make -C component install                  # into that LinuxCNC's module directory
scripts/check-component-2.9                # build and C tests against LinuxCNC 2.9 (in a copy)
scripts/build-deb.sh -w -o <dir>           # package from the working tree
```

### The component

- Needs:
  - LinuxCNC 2.10 or 2.9 with `halcompile` on the PATH: `linuxcnc-uspace-dev`,
    or a run-in-place build (`. <linuxcnc>/scripts/rip-environment` first, see
    [LinuxCNC 2.10](#linuxcnc-210)); `COMP=` names another `halcompile`;
  - `libyaml-dev`; `libmodbus-dev` for the C tests (the serial channels'
    Modbus RTU test);
  - one master's headers or both. `ecat_uspace.so` is built against the
    userspace master in `/opt/linuxcnc-ethercat-uspace` (package
    `linuxcnc-ethercat-uspace`; `USPACE_ETHERCAT=` for another install),
    `ecat_kernel.so` against IgH's kernel master 1.6 or newer (`ecrt.h` from
    `libethercat-dev`; `IGH_INCLUDE=` for another place). `make` builds every
    part whose headers are there; `ETHERCAT_MASTER=uspace` or `kernel` builds
    that one only, and fails without its master.
- `ecat.so` is a loader (`ecat_loader.c`, `ecat_variant.c`): it opens
  `ecat_uspace.so` or `ecat_kernel.so` from its own directory. `make install`
  puts the loader, both parts and `ecat_rtprobe.so` in the LinuxCNC's
  `RTLIBDIR` (run in place: its `rtlib`). How the loader chooses:
  [design.md](design.md).
- One code base for both LinuxCNC series: the code is written against 2.10's
  HAL API, and `component/ecat_hal.h` is the only place with
  `#if HAL_API_VERSION` (2.10's API on 2.9's pointers).
  `scripts/check-component-2.9 [-o DIR] [HALCOMPILE]` copies `component/`,
  builds it and runs the C tests against the installed 2.9
  (`/usr/bin/halcompile` by default) in a shell without the run-in-place
  environment; `-o` keeps the 2.9 `ecat.so`. The checkout's own build stays the
  2.10 one.
- 2.9's `halrun` needs a shell without the run-in-place environment (else
  `LD_LIBRARY_PATH` gives 2.10's HAL library), and its `loadrt` finds the
  module only in `/usr/lib/linuxcnc/modules`.

### C tests

- `make -C component check` runs the profiles' and functions' read and write
  functions cycle by cycle against a fake of HAL, the master and lcec
  (`component/tests/fake.c`), without a bus, and reads configuration files into
  the records the component is set up from, checking records and errors. The
  tests use the userspace master's `ecrt.h`.
- Each test is a program `component/tests/test_*.c`, listed in `tests :=` in
  `component/Makefile` with the objects it links.
- 64-bit pin tests are `#if ECAT_HAL_64`, with 2.9 counterparts;
  `tests/test_hal29.c` tests the 2.9 layer against faked 2.9 functions.
- **Fakes from a capture** ([A capture of the
  bus](ecatsetup.md#a-capture-of-the-bus)):
  `ecatsetup --capture-c CAPTURE --c-name NAME [--c-cycles N] >
  component/tests/captured_NAME.h` writes each slave's identity, its process
  data entries as assigned on the bus, and, from frames in SAFEOP or OP, every
  entry's value per cycle (at most 1000). `fake_capture_slave()` makes the
  slave, `fake_capture_inputs()` feeds a cycle's inputs,
  `fake_capture_output()` gives what the master sent. `test_captured.c` runs
  the cia402 profile on `captured_plasma.h` and `captured_plasma_op.h` (from
  `tests/data/capture-*.tar.gz`); `tests/test_capturec.py` checks that the
  headers are current (add a new header there).

### Python tests

- `scripts/run-tests [-j N] [MODULE ...]` runs each `tests/test_*.py` module in
  a process of its own, as many at a time as there are CPUs, offscreen
  (`QT_QPA_PLATFORM=offscreen`), without `.pyc` files, and lists every module
  with its time and test count (about 30 s on an N100). A module that runs no
  tests counts as failed. `test_gui` is split over four processes.
- `python3 -m unittest discover -s tests` (one process, several minutes) finds
  tests that leak state into other modules. Run it before a release.
- Run the modules a change touches while working; the full suite before a
  release.
- The window's tests run offscreen against a fake bus
  (`tests/data/easercat7000.sii` and `-sdos.txt`, or a capture with
  `capture.Replay(...).install()`, as `TestRecordedBus` in
  `tests/test_capture.py`) and are skipped without PyQt5.
- Environment the tests set or need:
  - `ECAT_MASTER=uspace`: the tests assume the userspace master unless a test
    sets it. `scripts/run-tests` and `build-deb.sh` set it; set it for
    `unittest discover` too on a computer with the kernel master's part
    installed;
  - `ECATSETUP_LINUXCNC_SERIES`: every module sets 2.10 unless a test says
    otherwise (`tests/test_series.py`);
  - `ECATSETUP_DEVICES` pointing to a folder that does not exist, so that the
    user's own device files do not count.
- A window test that reads the *HAL & LinuxCNC* page shows it first
  (`WindowBase.hal(w)`): the page is built only while it is shown.
- The window's tests start in the simple view; cards for experts are added with
  `expert_only(win, card, flagged)`.

### Mutation checks

New tests are mutation-checked: break the code on purpose, make sure a test
fails, put the code back.

- Clear `__pycache__` after a Python mutation: a mutant of the same size,
  restored within a second, keeps its `.pyc`.
- Tests patch default paths (such as the configurations folder); a mutant can
  reach the real path. Check that the patch covers the code being broken.

### Screenshots

`scripts/docs-screenshots [--out DIR] [NAME ...]` takes the window's pictures in
`docs/images` again, offscreen against the GUI tests' fake bus (no event log,
English messages, only the shipped device files, the expert view except
`gui-simple-slave` and `gui-guide`; the HAL pages with a three-joint machine in
a temporary folder; `gui-response` from
`tests/data/response-simdrive-*.samples`).
Take them again when the window changes, look at them, and keep an unchanged
picture out of the commit (`gui-hal-apply` shows the temporary folder's name).

### EtherCAT Setup from the checkout

`PYTHONPATH=<checkout> python3 -m ecatsetup [--gui]`. It works with the
LinuxCNC named in `~/.config/ecatsetup/settings.yaml` (`linuxcnc: <tree>`), in
`$ECATSETUP_LINUXCNC`, or the one the shell is in (`$EMC2_HOME`), else the
installed one (`ecatsetup/lcnc_env.py`): it reads that tree's
`scripts/rip-environment` for `halrun`, `halcmd` and `tclsh`. The status bar
names it. `lcnc_env.series()` gives (2, 9) or (2, 10).

## Packaging

- **The deb**: `scripts/build-deb.sh [-w] [-o DIR]`. Without `-w` it builds
  the committed state from a fresh clone; `-w` takes the working tree and puts
  `~dirty` after the date. It runs both test suites first, builds the loader
  and both parts (it needs `linuxcnc-ethercat-uspace` 1.7 or newer and
  `libethercat-dev`), checks that `ecat_kernel.so` needs no IgH symbol newer
  than 1.6, and packages the component, EtherCAT Setup with its data folders
  and the documents (for the Help tab).
  - The series comes from the LinuxCNC it builds against: a run-in-place
    tree's `VERSION`, else `linuxcnc-uspace-dev`'s version. A 2.9 package has
    `+lcnc2.9` in its version and depends on `linuxcnc-uspace (>= 1:2.9.4)`,
    `(<< 1:2.10~)`; build it in a shell without the run-in-place environment.
  - No master is a dependency: `Recommends: linuxcnc-ethercat-uspace (>= 1.7) |
    libethercat (>= 1.6)`.
  - Version: `<BASE_VERSION>+gitYYYYMMDD[~dirty].<rev>[+lcnc2.9]~debianNN`,
    the date in UTC. `BASE_VERSION` is in `scripts/build-deb.sh`.
- **The archive for a run-in-place LinuxCNC**: after
  `. <linuxcnc>/scripts/rip-environment`, `scripts/build-rip-archive [-w]
  [-o DIR]` makes
  `ecat-rip-<BASE_VERSION>-<distro>.tar.gz`: `ecat.so`, the parts whose
  masters' headers were there, `ecat_rtprobe.so` (libyaml linked in, `make
  YAML_STATIC=1`), EtherCAT Setup, the documents, `ecat-take-down`, `install`
  (`packaging/install-rip`), `BUILD-INFO` (the LinuxCNC commit) and
  `ecat-abi.sha256` (the checksums of the LinuxCNC headers `ecat.so` includes,
  from the compiler's `.d` files). `install` refuses a tree whose headers
  differ: `ecat.so` is tied to the HAL API it was built with. Tests:
  `tests/test_install_rip.py`.

## CI

`.github/workflows/deb.yml`, run by a pushed `ecat-v*` tag or by hand
(*Run workflow*, input `master_release`):

- `deb` (Debian 12 and 13): LinuxCNC 2.10 built from source at
  `LINUXCNC_COMMIT` (run in place, no GUIs or manual pages, cached), the master
  package from a `uspace-v*` release of MetalMusings/ethercat
  (`MASTER_RELEASE`), `libethercat-dev` from EtherLab's repository
  (science:EtherLab on download.opensuse.org); then `build-deb.sh` and
  `build-rip-archive`.
- `deb29` (Debian 12 and 13): the same code against `linuxcnc-uspace-dev`
  2.9.4 (Debian 13's own; on Debian 12 linuxcnc.org's, whose signing keys are
  checked by full fingerprint).
- `release` (tags only): a pre-release with every package and archive; its
  notes are `release-notes/<tag>.md` followed by the workflow's install text.

`LINUXCNC_COMMIT` is moved on purpose only: it sets which LinuxCNC 2.10 the
release's archive supports.

## Releasing

Before every pre-release:

1. **Documentation**: go through README, getting-started.md, ecatsetup.md,
   reference.md and the development documents against `git log <last
   tag>..`, so that every change is described where it belongs; keep the
   README's table of documents in step.
2. **Translations**: every window text has its entry in every language
   (`tests/test_i18n.py`, `tests/test_terms.py`), see
   [Translations](#translations).
3. **Help links**: each new or changed card has its `helpdocs.TOPICS` entry to
   the right heading (`tests/test_helpdocs.py`); renaming a heading in the
   Help tab's documents means changing `TOPICS`.
4. **Release notes**: `release-notes/ecat-vX.Y.md`, a short "What's new in X.Y"
   list for users, ending with what is not yet tried on a bus.
5. **Version**: `BASE_VERSION` in `scripts/build-deb.sh`, in the same commit.
6. **Tests**: `scripts/run-tests`, `make -C component check` on 2.10 and
   `scripts/check-component-2.9`; meanwhile the full suite in one process in
   the background, green before the tag.
7. **Tag**: `git tag ecat-vX.Y && git push github main ecat-vX.Y`; CI builds
   and publishes the pre-release.

## The code

- `component/` (C, grew out of lcec_uspace):
  - `lcec_main.c` and the other `lcec_*.c`: lcec's runtime, reading the
    `LCEC_CONF_*` record stream;
  - `ecat_config.c` (YAML to records) and `ecat_iniconfig.c` (the INI file's
    `[ETHERCAT]` to YAML text); its checks are the same as
    `ecatsetup/config.py`'s: keep them in step;
  - `devices/`: the profiles (`ecat_cia402.c`, `ecat_encoder.c`,
    `ecat_serial*.c`) and `lcec_generic.c` (the ordinary pins);
  - `ecat_loader.c`, `ecat_variant.c`: the loader and the master parts;
  - `ecat_hal.h`: the 2.9/2.10 layer; `ecat_rtprobe.c`: the real-time check's
    probe; `ecat_events.h`: the flight recorder's layout (keep in step with
    `ecatsetup/events.py`);
  - `tests/`: the C tests and the fakes.
- `ecatsetup/` (Python, the window in PyQt5): `session.py` holds the window's
  state and actions without Qt, `gui.py` is the window around it; one module
  per task (`propose.py`, `config.py`, `iniconfig.py`, `integrate.py`,
  `wiring.py`, `testmode.py`, `drivetest.py`, `response.py`, `rtcheck.py`, ...;
  the module docstrings say what each does). `halpins.py` mirrors the C tables
  of pins (`tests/test_halcheck.py` compares them). Data folders: `devices/`
  (device files), `lang/` (translations), `lcec/` (lcec's per-product drivers
  as data), `rtrules/` (the real-time rules), `explain/`, `measured/`,
  `pdoreq/`.
- `tests/`: the Python tests and their data (`tests/data`).
- `scripts/`: the build, test and packaging scripts, `ecat-take-down`,
  measurement helpers (`dc-jitter-measure`, `frame-probe-report`,
  `ecat-events-follow`, `serial-mb2hal-test`), `devices-repo-build` (the shared
  device data prototype).
- `udev/90-ecat-eoe.rules`: in the deb (`/usr/lib/udev/rules.d/`), keeps IgH's
  EoE devices out of NetworkManager (design.md "EoE"); not in the run-in-place
  archive (no root).
- `tools/`: measurement components and plots (`loopdelay.comp`,
  `loopdelay-ecat`, `loopdelay-mesa`, `response-plot`, `turnaround-table`).
- `packaging/install-rip`, `release-notes/`, `devices-repo/`.
- `docs/`: getting-started.md, ecatsetup.md and reference.md are the Help tab's
  (`ecatsetup/helpdocs.py`); the development documents are not.

## Translations

The window's texts are English in the code and translated in
`ecatsetup/lang/<code>.yaml` (`sv`, `de`, `fr`, `es`, `it`, and `en-plain`,
EN casual), each mapping the English text to its translation
(`ecatsetup/i18n.py`). Only the window: files written, the report, the command
line and the documentation stay English.

- Mark a window text with `tr()`, a plural with `ntr(one, many, n)` (whole
  sentences), module data with `N_()` (translated where it is shown). Never mark
  a text that is written to a file, sent to a command, saved, used as a key or
  compared: keep saved data English and translate it where it is shown.
- Every new or changed text gets its entry in every language in the same
  commit, with the same `%` placeholders and `{fields}`. The real-time rules'
  and the symptoms' prose (YAML) count as texts too.
- Texts that say *slave* or *master* also need their ETG terms (SubDevice,
  MainDevice) in `ecatsetup/lang/etg/<code>.yaml` (English included; not EN
  casual), checked by `tests/test_terms.py`.
- EN casual keeps its own words: when a technical wording changes, carry
  en-plain's old text over to the new key, or use `casual_keeps(new, old)`.
- `tests/test_i18n.py` checks every language against the marked texts;
  `tests/test_i18n_files.py` that the files written are the same in any
  language.

## Device files

A device file (quirk file) is notes on a device beyond its ESI file, SII and
dictionary: `ecatsetup/devices/<vendor>-<product>.yaml` (shipped) or
`~/.config/ecatsetup/devices/` (the user's; `$ECATSETUP_DEVICES`). Keys: `name`,
`match` (vendor, product), `notes`, and the `pins`, `settings` and `hal` a
proposal takes; the format is in [reference.md](reference.md#device-files).
The component never reads them. A small product gets a device file, not code.
`tests/test_quirks.py` reads every shipped file. lcec's per-product drivers
are data in `ecatsetup/lcec/*.yaml`, for From lcec and `--import-xml` only.

## LinuxCNC 2.10

LinuxCNC 2.10 has no packages for Debian yet, so ecat is built and run against
a run-in-place build at a pinned commit (`LINUXCNC_COMMIT` in `deb.yml`; the
release's archive supports that commit only). 2.10 is a pre-release whose HAL
API changed as late as October 2026: move the commit on purpose only.

Building LinuxCNC run in place (as CI does, plus the GUIs for a real machine):

```
git clone https://github.com/LinuxCNC/linuxcnc && cd linuxcnc
git checkout <commit>
cd src && ./autogen.sh && ./configure --with-realtime=uspace && make -j$(nproc)
sudo make setuid                           # rtapi_app and the module helper setuid root
. ../scripts/rip-environment
```

Building ecat for it (also for a commit the archive refuses):

```
. <linuxcnc>/scripts/rip-environment       # halcompile, halrun, halcmd are this tree's
make -C component install                  # into <linuxcnc>/rtlib
```

Then EtherCAT Setup from the checkout (with `linuxcnc: <linuxcnc>` in
`~/.config/ecatsetup/settings.yaml`, or from the same shell), or the
`linuxcnc-ecat` package built against that tree.

A configuration made for 2.9 is migrated with LinuxCNC's
`src/hal/utils/halfileupdate.py` (HAL files) and `halcompupdate.py` (`.comp`
files); a migrated configuration no longer runs on 2.9. What 2.10 changed and
how ecat follows it: [design.md](design.md); the decision for one code base:
[decisions.md](decisions.md).
