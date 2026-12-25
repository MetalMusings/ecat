# ecat

EtherCAT for LinuxCNC, configured without hand-written XML.

**Status: early development, tried on two machines.**

- A plasma cutter: three CiA 402 drives in CSP (PP and PV tried too) and one I/O
  slave.
- A lathe's bus: two drives and a spindle encoder (homing, jogging, cable pull,
  E-stop).
- Beckhoff serial terminals (EL6001, EL6021, ...) as serial ports for `mb2hal`
  and Modbus VFDs. Tried against a slave of our own that behaves as an EL6021,
  not on a real terminal.
- Ethernet over EtherCAT (EoE): a slave's web page opens in a browser while
  LinuxCNC runs.

Everything is built in steps, following the design draft.

ecat connects LinuxCNC's HAL to EtherCAT slaves. It has two parts:

- **`ecat`**: a HAL component that runs the EtherCAT master inside LinuxCNC and
  gives the slaves as HAL pins. It reads the configuration from the machine's
  INI file (section `[ETHERCAT]`), which EtherCAT Setup writes.
- **EtherCAT Setup** (`ecatsetup`): the configuration program. It shows the
  slaves on the bus, configures them from their own data and ESI files, tests
  them, helps troubleshoot, connects them to HAL and writes the result into the
  LinuxCNC configuration. Every function is in the window and on the command
  line.

ecat works with two EtherCAT masters:

- **IgH's kernel master**, the traditional one: a kernel module and a service
  beside LinuxCNC;
- **the userspace master** (`linuxcnc-ethercat-uspace`), developed with ecat: it
  runs inside LinuxCNC only.

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | What gets installed, and how to try ecat step by step from the safest, without disturbing your setup. Start here. |
| [EtherCAT Setup](docs/ecatsetup.md) | The window; bringing up a slave (spindle encoder, Modbus VFD on a serial terminal, a device's web page over EoE); the workbench ([tuning a servo drive](docs/ecatsetup.md#tuning-a-servo-drive-step-by-step), home and limit switches); writing into LinuxCNC ([HAL files without a LinuxCNC configuration](docs/ecatsetup.md#hal-files-without-a-linuxcnc-configuration), [from LinuxCNC's homing to the drive's](docs/ecatsetup.md#from-linuxcncs-homing-to-the-drives)); [what the slaves give in LinuxCNC](docs/ecatsetup.md#what-the-slaves-give-in-linuxcnc); timing; the event log and report; device files. |
| [Reference](docs/reference.md) | The `[ETHERCAT]` format (the window writes it), loading the component by hand, every command-line option, device files, the translations of lcec's drivers. |
| [Developing ecat](docs/development.md) | Building and testing, the design draft, prototype findings on a real bus, fault tests, devices we do not have, the real-time check. |

## Install

Requirements:

- Debian 12 or 13.
- **LinuxCNC 2.9** (2.9.4 or newer, as packages) or **LinuxCNC 2.10**. 2.10 has
  no packages yet: run it run-in-place ([Developing
  ecat](docs/development.md#linuxcnc-210)).
- One EtherCAT master (both may be installed; the configuration chooses, see
  [master: variant](docs/reference.md#master)):
  - **IgH's kernel master** 1.6 or newer, installed and running as [IgH's
    documentation](https://gitlab.com/etherlab.org/ethercat) describes;
  - or the **userspace master** `linuxcnc-ethercat-uspace`, from the `uspace-v*`
    [releases](https://github.com/MetalMusings/ethercat/releases) of
    MetalMusings/ethercat.

Download ecat from the `ecat-v*`
[releases](https://github.com/MetalMusings/ecat/releases):

| LinuxCNC | File |
|---|---|
| 2.9 (Debian's or linuxcnc.org's packages) | `linuxcnc-ecat_*+lcnc2.9~debian12\|13_amd64.deb` |
| 2.10 run-in-place | `ecat-rip-*-debian12\|13.tar.gz` |
| 2.10 as a package | `linuxcnc-ecat_*.deb` without `+lcnc2.9` |

```
sudo apt install ./linuxcnc-ethercat-uspace_*_amd64.deb                    # userspace master only
sudo apt install ./linuxcnc-ecat_*+lcnc2.9~debian13_amd64.deb              # LinuxCNC 2.9
tar xzf ecat-rip-*-debian13.tar.gz && cd ecat-rip-*-debian13 && ./install  # LinuxCNC 2.10 run-in-place
```

The run-in-place archive is tested against one LinuxCNC commit, named in the
release notes. On 2.9, integer pins have 32 bits instead of 64 ([the file
format](docs/reference.md#pdos-and-entries)), and HAL names take 47 characters
instead of 55 (`ecatsetup --check` names a pin that is too long).

[Getting started](docs/getting-started.md) lists what gets installed and how to
undo it. To build it yourself, see [Developing
ecat](docs/development.md#build-and-test) (`scripts/build-deb.sh`,
`scripts/build-rip-archive`).

## Quick start

Install `python3-pyqt5` for the window. Then pick the path for your master.

**IgH's kernel master:**

```
sudo systemctl start ethercat
ethercat slaves
ecatsetup --gui --ini <machine>.ini
```

**Userspace master:**

```
sudo systemctl stop ethercat                  # only if a kernel master runs on the same card
sudo ethercat-uspace start -- -i enp2s0       # the card the slaves are on
ecatsetup --gui --ini <machine>.ini
```

Starting the master by hand is optional. When no master answers, the window
shows the command and offers to run it with sudo ([Starting the
master](docs/ecatsetup.md#starting-the-master)).

The window opens on the *Start* tab, which lists the tasks and their steps
([EtherCAT Setup](docs/ecatsetup.md)). For scripts, run `ecatsetup --help`
([Command line](docs/reference.md#command-line)).

EtherCAT Setup writes the HAL lines that replace `lcec_conf` and `lcec`
([Loading the component by
hand](docs/reference.md#loading-the-component-by-hand)):

```
loadrt ecat config=$(INI_FILE_NAME)
addf ecat.read-all  servo-thread
addf ecat.write-all servo-thread
```

## Background

- `ecat` grows out of `lcec_uspace`: a build of
  [linuxcnc-ethercat](https://github.com/linuxcnc-ethercat/linuxcnc-ethercat)
  against a userspace build of the IgH EtherCAT master
  ([MetalMusings/ethercat](https://github.com/MetalMusings/ethercat), based on
  [stratuMAK/ethercat](https://github.com/stratuMAK/ethercat)).
- `lcec_uspace` is frozen and is not needed for ecat. It stays in
  [MetalMusings/linuxcnc-ethercat](https://github.com/MetalMusings/linuxcnc-ethercat)
  (see its `INSTALL-USPACE.md`), with master packages up to 1.0.
- `ecat` does not read lcec's XML files. Import them instead; EtherCAT Setup
  moves a whole lcec configuration, its HAL files too ([from an lcec
  configuration](docs/ecatsetup.md#from-an-lcec-configuration)).
- ecat is a project of its own: no backward compatibility with
  linuxcnc-ethercat, and none of its future changes taken in.
- The userspace master is developed as part of the project.

## License

GPL version 2, as linuxcnc-ethercat, from which code will be taken. See
[LICENSE](LICENSE).
