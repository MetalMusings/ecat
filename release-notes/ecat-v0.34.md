## What's new in 0.34

- **A CiA 402 drive in CSP never jumps when it is enabled**: after "Operation enabled" it holds its position until `pos-cmd` is within 10 counts of it, at every enable. A LinuxCNC joint is not affected; a drive that is not a joint is enabled and stands still. The new pin `waiting-for-cmd` shows it.
- **Pins renamed**: the profile's copies of the control word and mode, `controlword` and `opmode`, are now `drv-controlword` and `drv-opmode`. They only show what the profile writes to the drive (it is run by `enable` and `fault-reset`). A HAL line of your own on the old names must use the new ones.
- **`ecat.all-op`** is now true when every master is in OP (it stayed false).
- **Real-time tab**: *Measure only* / *Measure and change (sudo)* is a switch beside the title, where the Mode card further down used to be.
- **Window texts for technicians**: exact technical terms, short and concise, µs for microseconds. Headings are noun phrases (no "you", no questions), status lines say "Next: ..." or "Done: ...". On the Real-time tab: card names (Servo period check, Procedure, Thread latency, Findings, Change log, System inventory), short finding titles that name the finding, and its fields Evidence, Cause, Action and Verify.
- **Frame round trip**: when the time on the wire is missing, it says why: XDP gives the computer time only, or the network card does not stamp frames.

Tried on a bus: the CSP enable (without a joint in halrun, with a joint in LinuxCNC) and `ecat.all-op`. Not yet tried on a bus: Write and invert while LinuxCNC runs, and moving the drives with a configuration made to try.
