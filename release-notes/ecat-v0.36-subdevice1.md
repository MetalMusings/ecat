## Trial: SubDevice and MainDevice (not a regular release)

A test of ETG's terms in place of "slave" and "master", built from the branch
`subdevice-trial` on top of 0.36 (and 0.36's later fixes on main). Its packages
sort above 0.36 and below 0.37. Use it on a copy of a configuration: a file
written by it has lines that 0.36 does not read.

- The window, the report, the command line and the component's messages say
  SubDevice and MainDevice.
- Pins: `<name>.subdevice-online`, `-oper`, `-state-*`, `-dc-sync-failed` and
  `ecat.subdevices-responding`. The old names still connect (HAL aliases).
- The INI file's `[ETHERCAT]` is written with `MAINDEVICE` and `SUBDEVICE`
  lines; `MASTER` and `SLAVE` lines are still read.
- Built against the master trial uspace-v1.11-subdevice1, whose tool has
  `ethercat-uspace maindevice` and `subdevices` beside `master` and `slaves`.
- The Configuration card no longer counts LinuxCNC pins to connect.

The documentation is unchanged and still says slave and master.
Not tried on a bus in LinuxCNC.
