# ecat

EtherCAT for LinuxCNC, configured without hand-written XML.

ecat connects LinuxCNC's HAL to EtherCAT slaves. It has two parts:

- **`ecat`**: a HAL component that runs the EtherCAT master inside LinuxCNC and
  gives the slaves as HAL pins. It reads the configuration from the machine's
  INI file (section `[ETHERCAT]`).
- **EtherCAT Setup** (`ecatsetup`): the configuration program. It reads the bus,
  configures the slaves from their own data and ESI files, tests them, connects
  them to HAL and writes the result into the LinuxCNC configuration.

ecat works with two EtherCAT masters:

- **IgH's kernel master**, the traditional one: a kernel module and a service
  beside LinuxCNC;
- **the userspace master** (`linuxcnc-ethercat-uspace`), developed with ecat: it
  runs inside LinuxCNC only.

## Status

Early development, tested extensively on two machines.

Also built:

- Beckhoff serial terminals (EL6001, EL6021, ...) as serial ports for `mb2hal`
  and Modbus VFDs.
- Ethernet over EtherCAT (EoE): a slave's web page opens in a browser while
  LinuxCNC runs.

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | Install ecat and try it step by step. Start here. |
| [EtherCAT Setup](docs/ecatsetup.md) | The window, bringing up a slave, the workbench, writing into LinuxCNC, [what the slaves give in LinuxCNC](docs/ecatsetup.md#what-the-slaves-give-in-linuxcnc), timing, the event log and report, device files. |
| [Reference](docs/reference.md) | The `[ETHERCAT]` format, loading the component by hand, every command-line option, device files, the translations of lcec's drivers. |
| [How ecat works](docs/design.md) | The design, and how what differs from lcec is done: the component, the profiles and their safety rules, timing, the configuration, the two masters. |
| [Decisions](docs/decisions.md) | The decisions behind the design, with dates and reasons. |
| [Tests and measurements](docs/measurements.md) | What was tried and measured on real buses. |
| [Developing ecat](docs/development.md) | Building, testing, packaging and releasing. |

## Install

Requirements:

- Debian 12 or 13;
- LinuxCNC 2.9 (2.9.4 or newer, as packages) or LinuxCNC 2.10 (run-in-place, see
  [Developing ecat](docs/development.md#linuxcnc-210));
- IgH's kernel master 1.7 or newer, installed and running as [IgH's
  documentation](https://gitlab.com/etherlab.org/ethercat) describes. Not the
  IgH master from linuxcnc-ethercat: ecat refuses it. For the
  userspace master instead, see [With the userspace
  master](docs/getting-started.md#with-the-userspace-master).

Download ecat from the `ecat-v*`
[releases](https://github.com/MetalMusings/ecat/releases) and install it:

| LinuxCNC | File |
|---|---|
| 2.9 (Debian's or linuxcnc.org's packages) | `linuxcnc-ecat_*+lcnc2.9~debian12\|13_amd64.deb` |
| 2.10 run-in-place | `ecat-rip-*-debian12\|13.tar.gz` |
| 2.10 as a package | `linuxcnc-ecat_*.deb` without `+lcnc2.9` |

```
sudo apt install ./linuxcnc-ecat_*+lcnc2.9~debian13_amd64.deb              # LinuxCNC 2.9
tar xzf ecat-rip-*-debian13.tar.gz && cd ecat-rip-*-debian13 && ./install  # LinuxCNC 2.10 run-in-place
sudo apt install python3-pyqt5                                             # the window
```

[Getting started](docs/getting-started.md) lists what gets installed and how to
undo it. To build ecat yourself, see [Developing
ecat](docs/development.md#build-and-test).

## Quick start

Start the kernel master, check that it sees the slaves, and open the window:

```
sudo systemctl start ethercat
ethercat slaves
ecatsetup --gui --ini <machine>.ini
```

The window opens on the *Start* tab, which lists the tasks and their steps
([EtherCAT Setup](docs/ecatsetup.md)). For scripts, run `ecatsetup --help`
([Command line](docs/reference.md#command-line)).

EtherCAT Setup writes the HAL lines that load the component in place of
`lcec_conf` and `lcec` ([Loading the component by
hand](docs/reference.md#loading-the-component-by-hand)):

```
loadrt ecat config=$(INI_FILE_NAME)
addf ecat.read-all  servo-thread
addf ecat.write-all servo-thread
```

## Background

- `ecat` grew out of `lcec_uspace`: a build of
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
  linuxcnc-ethercat.
- The userspace master is developed as part of the project.

## License

GPL version 2, as linuxcnc-ethercat, from which code will be taken. See
[LICENSE](LICENSE).
