## What's new in 0.37

Built against the userspace master **uspace-v1.11**, as 0.36. The component has new pins and a new mode.

- **Turn-around 1 cycle** (Master card, `turnaround-cycles: 1`): two frames a cycle, a fresh input frame first, so that a drive's answer to the last command is read a cycle sooner, as with a Mesa card. Measured: an echo through an ECT60 in 1 cycle (2 before) in 10-minute runs at 500 µs and 1 ms, the drive's lag one period less, and QtPlasma in LinuxCNC at 250 µs. When it pays against a shorter servo period: ecatsetup.md, Turn-around.
- **New pins**: `ecat.0.turnaround-requested`, `input-age` (1 or 2 each cycle), `input-frames-late`, `read-offset`, parameters `read-offset-min`, `auto-shift-input-margin`, `input-frame-wait`.
- **The Real-time tab** says whether 1 cycle would fit (on the EtherCAT frames line and as a finding), how often input frames were late, and when it fell back to 2.
- **The Master card** warns about slaves with too few FMMUs for two frames a cycle (register 0x0004).
- **EtherCAT terms** in the File menu: slave/master (the default) or ETG's SubDevice/MainDevice, in every language; `MAINDEVICE`/`SUBDEVICE` lines and `subdevice-*` pin names with the latter, the old names keep working.
- **Long-term counters** card: what is monitored is listed from the start, a dash until a value, the time each began to grow; the period at the stop is written too.
- **Troubleshoot**: the guide for a running machine last on the page, the slave's own processor as *PDI status*, diagnosis history and master messages newest first.
- **Cards renamed**: *Common LinuxCNC pins* (was Still to connect) and *EtherCAT pins* (was Inputs and outputs). The workbench shows green in the header when all slaves are in OP.
- **Workbench**: no enable outside the travel, a jog never against its direction; the Response test starts with the drive where the test puts it.
- `--check` on an INI file without `[ETHERCAT]` gives a message, no traceback.
- `tools/loopdelay*`, `tools/response-plot`: the measurements of the turn-around, for anyone who wants to repeat them (docs/development.md).

Not yet tried on a bus: 1 cycle under heavy load and on other computers than the N100, ETG's terms in LinuxCNC, the FMMU warning with a slave that has too few.
