# Tests and measurements

The evidence behind ecat's design: what was tried on a bus, with which setup,
and what it showed. How things work now is in `design.md`; why they were
chosen is in `decisions.md`.

## Setups

Named once here, referred to by name below.

| Name | What |
|---|---|
| **N100** | This machine: Intel N100, Intel i226 (`igc`) `enp2s0`, PREEMPT_RT, servo thread on isolated CPU 3. Also a Realtek RTL8111 `enp1s0`. |
| **Plasma bus** | The plasma cutter on the N100: three Rtelligent ECT60 (CiA 402, CSP) and an EaserCAT 7000 (THC and I/O); an EK1100 in front in the 2026-12-19 runs. EaserCAT 3000 test card as slave 4 when named. |
| **turner** | i3-7100, Intel I210 (`igb`) `enp1s0`, 6.12 RT. Bus: EK1100, EL1008, EL2008, EL5101, two ECT60. |
| **zx45** | i3-6100, Mesa 7i76E (`hm2_eth`), LinuxCNC 2.9.4, `isolcpus=1,2,3`. The user's computer, no EtherCAT bus. |
| **Userspace master** | MetalMusings/ethercat, `xdp-native` transport unless named. |
| **Kernel master** | IgH 1.6.8 with `ec_igc`, loaded by hand. |

Unless said otherwise: userspace master, `sync0-shift-ns: auto`,
`servo-thread-follows-ref-clock: true`, no drive enabled.

## Configuring slaves from their own data

### Prototype (2026-11-08)

- **Setup:** `ecatsetup` (read-only) against the plasma bus while LinuxCNC
  ran; proposal compared with the machine's hand-written lcec XML. No ESI file
  matched any slave.
- **Result:**
  - Process data derived: ECT60 SII default 0x1600/0x1A00 is what CSP needs;
    EaserCAT 7000 proposal identical to the hand-written file.
  - DC derived: ECT60 SII gives AssignActivate 0x0300, SYNC0 = 1 x cycle, as
    the hand-written file.
  - Profile derived from CoE 0x1000 (ECT60 0x00040192 = CiA 402; 7000 = 5001,
    ETG.5001 modular).
  - Not derivable (choices): bit fields (`Input12` as 12 bit pins), settings
    (4-5 vendor objects per drive, 10 on the 7000; 69 writable vendor objects
    on the ECT60), cyclic mode, pin names.
- **Showed:**
  - The SII can be wrong (7000: subindex 0 for every record entry; CoE has
    1-6): cross-check sources.
  - Data types differ between sources (0x6060 USINT in SII, SINT in CoE;
    the tool's `xml` gives UINT32 for 0x607A).
  - `#` does not comment out XML: the master mapped 0x60FF, 0x606C, 0x6077
    from "commented" lines.
  - All four slaves report serial number 0: swapped drives of one type go
    unnoticed.
  - ESI files must be matched by vendor, product and revision, never by name
    (the 7000's folder held the 6000's file).

### Capture of the bus (2026-11-14)

Plasma bus in OP, ecat in halrun, `raw` transport: 1000 cycles per slave
decoded from the capture's pcap (target = actual position, control word
Shutdown, CSP). Enough to make a fake of a device for the tests.

## Fault tests at the machine

### Rows (2026-11-10, 2026-11-13, 2026-11-14)

- **Setup:** plasma bus, LinuxCNC (QtPlasmaC, 1 ms), machine off unless said;
  `scripts/ecat-events-follow`, Watch, *Save report* after each row.

| # | Provoked | Result |
|---|---|---|
| 1 | Cable between slave 0 and 1 pulled, put back | WC incomplete, "1 slaves respond (was 4)", WC zero; back: all OP 10 s later |
| 2 | Cable at the master | WC zero, all OFFLINE, `link DOWN` a second later; back: SAFEOP, OP 10 s later |
| 3 | Slave 2 power off/on | "2 slaves respond (was 4)"; back in OP 10 s later |
| 4, 5 | `halcmd stop`, 6 s, `halcmd start` | `servo thread late`, stop guard to PREOP in 60 ms; back in OP 1 s later; DC slaves did not stay in SAFEOP |
| 4, 5 | Same on LinuxCNC 2.10 (2026-11-14) | late 2067 us, guard done in 67 ms, outputs zero; OP 0.45 s after start, shift (525 us) and `pos-zero` kept, PLL re-locked; then enabled, homed, jogged: no event |
| 6-8 | Drive fault, fault reset, bus pulled with drive enabled (2026-11-13, user) | as expected (user's report; events not recorded) |
| 9 | Busy loops on every CPU, 25 s | no events, servo thread max time unchanged |
| 10 | turner, halrun, master cable out 5 s (2026-11-13) | 12 s from link up to OP |

- **Showed:**
  - The bus recovers without a restart; drives stayed in "Ready to switch on"
    and LinuxCNC kept running in every row.
  - Row 10: the slaves leave OP by themselves (EL5101 AL 0x001B, ECT60
    0x001A), then the IgH master **re-scans the whole bus** after any link
    change (SII, mailbox, PDOs over CoE: 3 s + 4 s + 2.5 s), then configures
    all again (1.5 s). No DC sync check or state timeout involved.
  - The master briefly reports slaves still on the bus as OFFLINE when the
    topology changes; "N slaves respond" is right. A 1 ms `working counter
    zero` comes while the bus climbs back to OP. Both are shown as
    information when preceding events explain them (03f04dc).
  - Lost-link counters on both ends of a pulled cable now give a note naming
    the cable. Port counters of a slave that lost power restart at 0.

## Timing

### DC clock variants (2026-11-14)

- **Setup:** N100, plasma bus, halrun, `scripts/dc-jitter-measure`, 120 s each
  (first 20 s left out). `pll-err` = thread start vs SYNC0.

| Run | Variant | pll-err mean / stddev / range | Turn-around |
|---|---|---|---|
| A | `true`, 500 us | -55 ns / 0.9 us / -23..+4 us | 2 (shift 262 us) |
| B | `false`, `ref-clock-sync-cycles` 1 | -113 ns / 1.1 us / -28..+4 us | fixed shift 300 us |
| C | `false`, 100 | +335 ns / 1.2 us / -33..+4 us | fixed |
| E | `false`, 1000 | -2.7 us / 8.1 us / -34..+12 us, wanders | fixed |
| D | `true`, 1 ms, other ECT60 as reference clock | -56 ns / 1.5 us / -30..+6 us | 2 (shift 517 us) |

- **Showed:** `servo-thread-follows-ref-clock: true` works at 500 us and 1 ms
  and with another reference slave. `false` needs the reference clock synced
  every 1-100 cycles; at 1000 it wanders (on 2026-11-13, over 10 min under
  load, the DC sync check failed). The -30 us minimum is the first cycles
  after phasing.

### Automatic SYNC0 shift while moving (2026-11-14)

- **Setup:** N100, plasma bus, LinuxCNC 2.10 QtPlasmaC, 1 ms, margins 50 us,
  `dc-jitter-measure --attach`; user homing, jogging, running a program.

| Run | Shift | Turn-around | send-offset mean / p99.9 / max | pll-err stddev / max |
|---|---|---|---|---|
| Rest, 60 s | 524366 ns | 2 | 9.4 / 45.8 / 90.9 us | 1.6 / 7.2 us |
| Moving, 180 s | unchanged | 2 | 11.3 / 67.1 / 145.6 us | 1.8 / 9.1 us |
| Moving + stress-ng, 180 s | unchanged | 2 | 29.7 / 107.1 / 192.0 us | 4.0 / 17.6 us |

- **Showed:** shift chosen once and kept, no late thread, no DC event, no PLL
  reset. Latest frame (192 us) far from SYNC0 (524 us).

### Servo period on the plasma bus (2026-11-16)

- **Setup:** N100, plasma bus, PREEMPT_RT, servo thread on isolated CPU 3.
  LinuxCNC runs with the user homing, jogging and cutting under `stress-ng`
  (4 cpu, 1 vm, 2 io) for 10 min.

| Period | Where | Result |
|---|---|---|
| 250 us | LinuxCNC | thread 9-13 us avg, 67.6 us max; PLL within 8 us; shift 145 us; 2 cycles; max f-error 2.85 mm; one lost cycle at load start (drives shut down) |
| 250 us | halrun, 600 s, `irq-cpu: 3` | thread 5 / 40.5 us; no lost cycle |
| 250, 200, 175 us | halrun, 40 s | clean |
| 150, 125 us | halrun | ~150-230 cycles WC 0 at ~3.1 s (when the auto shift takes effect), then clean; also with a fixed shift |
| 100, 80 us | halrun | 360 / 800 lost cycles in 40 s, not in OP: unusable |
| 200 us | LinuxCNC, IRQs on CPUs 0-2 | one lost cycle at 250 and at 200 us with GUI and mouse; none in halrun 270 s |
| 200 us | LinuxCNC, `irq-cpu: 3` | 3 min with a program and the mouse: none |
| 150 us | LinuxCNC, `irq-cpu: 3` | none after the start burst (~170 events in 1.4 s); thread 84.5 us max; PLL 7.4 us; shift 91 us; max f-error 4.1 mm |
| 125 us | LinuxCNC, `irq-cpu: 3`, margins 50 us | none after the burst; thread 68 us max; after 6.4 min the shift re-chose 92 us and **3 cycles** (was 77 us, 2) |
| 125 us | same, margins a sixth of the period (20.8 us) | shift 80 us, 2 cycles to the end; thread 63 us max; max f-error 6.5 mm |
| 100 us | LinuxCNC | first ECT60 refused SAFEOP, AL 0x0036 "DC Sync0 Cycle Time" |

- **Showed:**
  - The ECT60 refuses a 100 us SYNC0 cycle: the hard limit on this bus. Its
    0x1C32:05 reads `00 00 48 E8`, not a usable value: the limit is found by
    trying.
  - Card interrupts off the servo thread's CPU cost a lost cycle every 100 s
    to 10 min; pinning them (`irq-cpu`) removed it.
  - The start-up burst at 150/125 us is not the interrupts; wait for it
    before enabling.
  - In practice: 1 ms runs, 250 us works, 200 us is clean from the start,
    150/125 us after the burst, 100 us not at all. With motion in the same
    thread (67 us max), below ~150 us leaves little margin.
  - Default margins now `period / 6`, at most 50 us (unchanged from 300 us
    up); one run each, so not proof that the margins were the whole cause.

### A late frame at 125 us (2026-12-05)

- **Setup:** N100, plasma bus, QtPlasmaC at 125 us, S-curve, the test program
  ten times over, torch off.
- **Result:** drives shut down now and then (`fault-reason` 2): one cycle WC
  0, one datagram skipped and two unmatched, none lost. Each miss came in a
  100 ms interval with 5-17 times the median memory traffic (`perf`
  `uncore_imc`, 4-13 GB/s) and 2-3 times the memory stalls on the RT CPU; it
  also needed a long cycle (motion + S-curve 30-40 us). Standing still,
  `stress-ng` at 20 GB/s gave none.
- **Ruled out:** SMIs (0 in 20 min), CPU frequency, S-curve's own work,
  x11vnc, compositing. L2 CAT made it worse (4 of 16 ways: 77 lost in 3 min;
  8 of 16: 13; none: 2). Keeping the thread's memory warm from a SCHED_IDLE
  thread made it worse. Helped: less traffic at the source (window
  minimised, browser closed, graphics at 300 MHz).
- **Interrupt threads at FIFO 99** (above the servo thread's 98), by hand, at
  125 us: no lost cycle in any *Servo period check* step (before 7 / 9 / 3),
  longest round trip 89 us (was 143). Tried on the N100 (igc, five threads)
  and turner (igb, five threads; 1 ms while moving: no lost cycle).
- **Showed:** the frame comes back after the next cycle's read when the
  thread sends late; SYNC0's position does not matter, so three cycles do not
  help. The N100 (four cores, one 2 MB L2, no L3 CAT, no MBA) is near the
  worst case. Led to the single-miss rule, the outlier rule of the automatic
  shift and the interrupt priority (`design.md`).

### Realtek frames at normal priority (2026-11-29)

- **Setup:** plasma bus moved to the N100's RTL8111 (`enp1s0`, r8169), raw
  transport, 500 us, halrun; 60 s rest, 120 s `stress-ng --cpu 4 --vm 2 --io
  2`. From a forum user's case (Ryzen, no `isolcpus`).

| Run | Bad cycles | Frames lost | Turn-around 3 (of 1 s samples) |
|---|---|---|---|
| No `irq-cpu` (IRQ on CPUs 0-2) | ~9000 (~50/s, at rest too) | 8 | 43 rest, 125 load |
| `irq-cpu: 2` (not isolated) | ~5800 | 14 | 30, 99 |
| Threaded NAPI, FIFO 50, IRQ on 0-2 | 57 (0.3/s) | 0 | every sample |
| `irq-cpu: 3` (isolated) | 0 | 0 | 0 |

- **Showed:** r8169 asks for an unthreaded interrupt, so on PREEMPT_RT the
  receive runs as a softirq in `ksoftirqd` (SCHED_OTHER). Not the servo
  thread's latency; `rx-usecs` was already 0. On a real screen without
  `isolcpus`, beside the workbench: 651 bad cycles in 60 s (10.8/s); with
  threaded NAPI at FIFO 50 (*Try it*): none.

### r8168 against r8169 (2026-11-29)

- **Setup:** as above, four slaves, `isolcpus=3`; driver swapped at run time
  (`r8168-dkms` 8.055.00). Round trip from `tcpdump` kernel stamps.

| Driver | IRQ on | Bad cycles rest / load | Round trip median | 99.99 % rest / load | Max rest / load |
|---|---|---|---|---|---|
| r8169 | CPUs 0-2 | 50 / 603 | 69-70 us | 2921 / 3004 us | 3915 / 4025 us |
| r8169 | CPU 3 | 0 / 0 | 68-70 us | 90 / 135 us | 91 / 143 us |
| r8168 | CPUs 0-2 (`irq/138` FIFO 50) | 0 / 0 | 93-94 us | 126 / 173 us | 141 / 278 us |
| r8168 | CPU 3 | 0 / 0 | 93 us | (217) / 121 us | (218) / 127 us |

- **Showed:** r8168 gets an interrupt thread, so frames are received above
  the load wherever the IRQ is; ~24 us slower at the median, tail under
  300 us. r8169 on the isolated CPU is the tightest. Distributions: narrow
  peak, long right tail. In both CPU 3 runs the link to slave 0 went down
  ~3 s once with `tcpdump` in promiscuous mode (bracketed values; cause not
  found). CPU 3 load (r8169, 30 s under load): 2 % with the IRQ elsewhere,
  4 % on it (~4000 NET_RX/s); servo thread avg 5.1 / 6.5 us, max 359 / 52 us.
  Not measured: r8168 without isolated CPU, with LinuxCNC's GUI.

![r8169 and r8168: bad cycles](images/realtek-drivers.png)

The round trip of each frame, from the moment it is sent to the moment the
kernel has received it back, taken with `tcpdump` in the same runs (logarithmic
scale; the dashed curve is the normal distribution with the same mean and
spread):

![Frame round trip with r8169 and r8168](images/realtek-roundtrip.png)

- r8169 with its interrupt on the desktop's CPUs: the tail runs flat out to
  4 ms; every frame past the period's line is a bad cycle.
- r8169 with its interrupt on the isolated CPU: the tightest, 70 us typical
  and 143 us at most under load.
- r8168: 93 us at the median, the tail under 300 us wherever its interrupt is.

### Two frames a cycle (2026-12-19)

**Frame probe** (`ECAT_FRAME_PROBE=1`): N100, plasma bus with EK1100,
workbench jogging X. A second frame reading `0x6061`/`0x6064` at the start of
each read.

| Period | Probe frames | Not back within a quarter period | Round trip min / mean / max | 99 % under | `0x6064` a cycle sooner while moving |
|---|---|---|---|---|---|
| 250 us | 87 827 | 195 (0.22 %, limit 62.5 us) | 26.6 / 36.2 / 55.2 us | 40 us | 909 of 910 |
| 500 us | 52 026 | 0 | 26.8 / 36.6 / 98.3 us | 55 us | 961 of 962 |
| 1 ms | 21 021 | 0 | 27.2 / 37.5 / 98.7 us | 95 us | 1173 of 1174 |

Round trip ~37 us at any period, tail to ~100 us a few times a second (card
or kernel, not proven). A `0x6060` change showed in `0x6061` one cycle later
in the probe frame.

**Found:** a few hundred CSP <-> CSV switches of an ECT60 while disabled
made it run the wrong way at its next CSP enable until power cycled. Never
toggle a drive's mode as a measurement.

**On the bus** (500 us, workbench): input frame 71 bytes LRD, WC 4/4, SYNC0
at 290 us, turn-around 1, 0 late input frames, 0 bad cycles, X jogged without
following error.

**Echo test** (`tools/loopdelay.comp`, ECT60 touch probe 0x60B8/0x60B9 bit 8,
X enabled and standing still, 10 min each):

| Period | Turn-around | SYNC0 | Echoes | Cycles |
|---|---|---|---|---|
| 500 us | 2 | 259 us | 120 003 | all 2 |
| 500 us | 1 | 279 us | 120 003 | all 1 |
| 1 ms | 2 | 508 us | 60 001 | all 2 |
| 1 ms | 1 | 531 us | 60 001 | all 1 |

None missed. Mesa 7i76E on zx45 (GPIO read back on its own `.in`, 2.9.4):
all 1 cycle at 1 ms and 500 us. So one-cycle EtherCAT equals Mesa. Pictures:
`images/turnaround-echo.png`, `images/turnaround-table.png`.

**With motion** (Response card on X, 1 ms, 10 mm at 20 mm/s): lag 5.47 ms with
2 cycles (drive's own 3.47), 4.46 ms with 1 cycle (3.46): one period less.
Mesa analog servo on zx45 (7i76E + 7i83, PID FF1 0.048): 1.1 cycles median.
Picture `images/turnaround-drive.png`.

**In LinuxCNC** (QtPlasma, 250 us, turn-around 1, jog and program): input age
1 throughout; 194 late input frames, all in the first 2 s after SYNC0 was
placed; no bad cycles. Latest send 136 us with SYNC0 at 158 us: ~20 us to
spare on this computer. Heavy load not tried.

### Servo thread woken from DC (2026-12-21, dropped)

- **Setup:** plasma bus, 250 us, turn-around 1, a local
  `rtapi_task_set_next_start()` in uspace rtapi_app; 20 s each.

| | DC wake | PLL |
|---|---|---|
| `pll-err` median | 157 ns | 237 ns |
| `pll-err` 99 % | 2.0 us | 1.4 us |
| `pll-err` 99.9 % / max | 9.4 / 13 us | 9.3 / 13 us |
| start moved per cycle, 99 % | 7.6 us | 1.8 us |

- **Showed:** no PLL hunting, but DC measurement noise goes straight into the
  next start; more sensitive to jitter, `send-offset` the same. See
  `decisions.md`.

### Where a frame's round trip goes (2026-12-23)

- **Setup:** N100, i226 `igc`, four slaves, 250 us, measuring thread FIFO 98
  on CPU 3, card IRQs on CPU 3 at FIFO 99.
- **Coalescing:** igc's default `rx-usecs 3` (dynamic) gave a median round
  trip of 108 us, a third later than 187 us; `rx-usecs 0`: 36 us. The master
  now switches it off at open and back at close (ethercat-uspace eebd0b64).
- **One frame's parts** (card time stamps, raw socket, 86-byte frame, 240 000
  frames; us):

| Part | Median | 99.99 % | Max |
|---|---|---|---|
| program send to kernel transmit stamp | 2.0 | 7.5 | 16.6 |
| kernel to card sending (PCIe fetch) | 8.3 | 14.6 | 15.4 |
| cables and slaves | 5.3 | 5.4 | 5.4 |
| answer arriving, DMA, IRQ, IRQ thread, NAPI | 14.0 | 27.0 | 44.4 |
| kernel to program | 2.7 | 13.9 | 18.6 |
| total | 32.5 | 52.5 | 68.9 |

  The tail is on the receive side (interrupt and thread wake-up).
- **Busy polling** (master's test program, XDP, 60 s, until the thread has the
  frame, us): interrupt 27.9 / 35.8 / 45.1 / 48.3 (min / median / 99.99 % /
  max), busy polling 26.6 / 31.2 / 38.9 / 42.7. IgH kernel `ec_igc`: 28.9 /
  36.4 (median / 99.99 %).
- **In ecat** (halrun, 250 us, turn-around 1, `ecat.read-all.time`, us):

| | Min | Median | 99 % | 99.99 % | Max |
|---|---|---|---|---|---|
| interrupt | 30 | 34 | 44 | 60 | 67 |
| busy polling | 34 | 38 | 46 | 62 | 68 |
| polling only while a frame is out | 30 | 34 | 42 | 58 | 73 |
| the same, interrupts on | 32 | 36 | 42 | 60 | 65 |

  In LinuxCNC: 34 us median with interrupts, 38 with busy polling. Saved
  round-trip time is spent on NAPI work in the cycle: no gain, not offered.
- **LinuxCNC's own load** (QtPlasmaC, 250 us, turn-around 1, 680 000 cycles):
  `motion-controller` 2 us median, 39 us max; the thread's 44 us median is
  mostly the wait for the input frame; `send-offset` at worst 114 us, 57 us
  to SYNC0.

### IgH kernel master (2026-12-25)

- **Setup:** plasma bus (three ECT60, EaserCAT 7000), bare HAL, no motion;
  kernel master vs userspace master (xdp-native), 60 s each after DC phased.

| | 500 us kernel | 500 us uspace | 250 us kernel | 250 us uspace |
|---|---|---|---|---|
| shift chosen (us) | 257.7 | 251.1 | 144.7 | 143.8 |
| turn-around | 2 | 2 | 2 | 2 |
| `send-offset-max` (us) | 56.4 | 50.8 | 51.3 | 39.9 |
| `auto-shift-margin` (us) | 55.1 | 30.9 | 60.4 | 51.0 |
| `auto-shift-input-margin` (us) | 48.2 | 49.5 | 48.3 | 48.1 |
| `read-offset-min` (us) | 2.3 | 2.1 | 2.3 | 2.3 |
| `wc-bad-cycles` | 0 | 0 | 0 | 0 |

- **Showed:** auto shift works on the kernel master; the send comes 5-11 us
  later (each master call is an ioctl).
- **Two frames a cycle**, 250 us, 60 s in OP: kernel master input age 1
  throughout, 0 late input frames, 0 incomplete cycles, `send-offset-max`
  93.5 us, shift 152.2 us; userspace master 197 late input frames, all before
  DC was phased, `send-offset-max` 81.5 us.
- **Found and fixed the same day:**
  - Activation in the servo thread took ~200 ms; the thread then caught up
    back to back: 714 (500 us) / 1620 (250 us) unmatched datagrams. Moved to
    the helper thread.
  - One unmatched datagram after a restart was the stop guard's last frame;
    now drained (`lcec_guard_drain()`): three runs, none after the first.
    The userspace master had it at the stop (one in two runs before, none in
    three after).
  - Take-down: PREOP 60 ms after it, through the guard's ioctl.
  - The ECT60's process data watchdog (100 ms, 0x0420) expires in PREOP after
    every take-down; its 0x0442 counter stood at 127 / 255 / 255. No longer
    counted during the take-down.
  - Stop: slaves went SAFEOP+ERROR (ECT60 0x001A, E7000 0x001B) without the
    guard; with `EC_IOCTL_SLAVE_STATE`, three stops OP -> PREOP in ~50 ms, no
    AL error; `halcmd stop`/`start`: back in OP after ~1.5 s. Writing AL
    control 0x0120 instead raced with the master.
- **Tried:** proposal, `--diagnose`, `--report`, the window on the bus, the
  workbench (OP in 3.1 s, no incomplete cycle, clean stops). The tools'
  output compared with `ethercat-uspace` on the plasma bus: the same.
- **Not tried:** LinuxCNC on the kernel master, `systemctl start ethercat`
  from the window, EoE, the DC sync check provoked.

### Network drivers on the kernel master (2026-12-27)

- **Setup:** IgH 1.7.0, N100, `isolcpus=3`; plasma bus (three ECT60,
  EaserCAT 7000) in OP in halrun, 250 us, no motion; 50 s a run.
  "Read" is `ecat.read-all.time`: with turn-around 1 it holds the wait for the
  input frame (at most 62.5 us). i226 on `enp2s0`, RTL8111H on `enp3s0`.
- **Tuned:** `ec_generic` with the card's interrupt (or, for Realtek, threaded
  NAPI) on CPU 3 at FIFO 99; igc also `rx-usecs 0` (default 3). r8169 has
  `rx-usecs 0` by default; r8168 has no coalescing setting.

| Driver | Turn-around | Read median / 99.99 % / max (us) | Late input frames | Bad cycles |
|---|---|---|---|---|
| `ec_igc` | 1 | 38 / 58 / 75 | 0 | 0 |
| `ec_igc` | 2 | 4 / 18 / 30 | - | 0 |
| `ec_generic` + igc | 1 | 68 / 82 / 130 | 95 % | 40 671 |
| `ec_generic` + igc | 2 | 2 / 30 / 251 | - | 9 |
| `ec_generic` + igc, `rx-usecs 0` only | 1 | 44 / 138 / 296 | 63 | 1 |
| `ec_generic` + igc, tuned | 1 | 46 / 68 / 85 | 0 | 0 |
| `ec_generic` + igc, tuned | 2 | 2 / 14 / 27 | - | 0 |
| `ec_r8169` | 1 | 40 / 58 / 72 | 0 | 1 |
| `ec_r8169` | 2 | 6 / 18 / 31 | - | 0 |
| `ec_generic` + r8169 | 1 | 44 / 152 / 262 | 8 253 | 4 585 |
| `ec_generic` + r8169 | 2 | 2 / 110 / 184 | - | 5 056 |
| `ec_generic` + r8169, tuned | 1 | 46 / 70 / 81 | 2 | 1 |
| `ec_generic` + r8169, tuned | 2 | 2 / 16 / 30 | - | 0 |
| `ec_generic` + r8168 | 1 | 68 / 152 / 291 | all | 0 |
| `ec_generic` + r8168 | 2 | 2 / 104 / 269 | - | 7 |
| `ec_generic` + r8168, tuned | 1 | 70 / 82 / 94 | all | 0 |
| `ec_generic` + r8168, tuned | 2 | 2 / 14 / 37 | - | 0 |

- **Showed:**
  - IgH's native drivers (`ec_igc`, `ec_r8169`) need no tuning and fit
    turn-around 1 at 250 us; the two cards are within 2 us of each other.
  - `ec_generic` needs the tuning on either card. Untuned, igc's coalescing
    makes nearly every input frame late; the card's interrupt on CPUs 0-2
    gives tails up to a whole cycle, and with r8169 thousands of bad cycles
    also at turn-around 2. Tuned it fits turn-around 1 on igc and r8169,
    8 us slower than the native driver at the median.
  - r8168 does not fit turn-around 1: no input frame within 62.5 us, as the
    93 us round trip measured on 2026-11-29. Tuned it is clean at
    turn-around 2.
  - The tuning does not last over a reboot.
  - Why the CPU and FIFO 99: ecatsetup.md "Why the card's work belongs on the
    servo thread's CPU".
  - Summary and choice in ecatsetup.md "With IgH's kernel master".

### Realtek drivers with `ec_generic` under load (2026-12-27)

- **Setup:** as above, RTL8111H on `enp3s0`; 60 s at rest and 120 s under
  `stress-ng --cpu 4 --vm 2 --io 2`. With turn-around 1 the input frame
  wait raised to 125 us, so that late frames show their time. Tuned as
  above; for r8168 also its interrupt thread on CPU 3 at FIFO 99.
- **EEE:** r8168 switched EEE on (`enabled - active` with the ECT60); the
  setting stayed in the card with r8169 and `ec_r8169`, through a PCI reset.
  `ec_r8169` with EEE on: read 72 us median, 94 us 99.99 %; off: 44, 64. The
  morning's r8168 rows above were with EEE on.

| Driver (EEE off) | Read median / 99 % / 99.99 % / max (us), rest; load | Bad cycles, turn-around 1 / 2 |
|---|---|---|
| `ec_r8169` | 44 / 52 / 62 / 137; 44 / 54 / 64 / 75 | 0, 0 / 0, 0 |
| `ec_generic` + r8169 | 48 / 132 / 144 / 249; 48 / 64 / 200 / 342 | 3 210, 949 / 4 031, 841 |
| `ec_generic` + r8169, tuned | 50 / 58 / 70 / 87; 50 / 60 / 72 / 81 | 0, 1 / 0, 0 |
| `ec_generic` + r8168 | 50 / 102 / 240 / 280; 52 / 104 / 254 / 381 | 0, 0 / 31, 82 |
| `ec_generic` + r8168, tuned | 52 / 108 / 126 / 130; 54 / 108 / 130 / 142 | 0, 1 / 9 941, 0 |
| `ec_generic` + r8168, EEE on | 78 / 102 / 114 / 269; 78 / 104 / 254 / 397 | 6, 2 / 28, 63 |

- **Showed:**
  - Untuned, the bad cycles of r8169 come in thousands, more at rest than
    under load; r8168 has tens. Tuned, both are clean at turn-around 2
    (r8168 once 9 941 bad cycles in 60 s at rest, cause not found; SDO answers
    to the wrong request at that start).
  - r8168's tail is long also tuned: 1 % of the frames over 100 us, so no
    turn-around 1 at 250 us. r8169 tuned is 6 us behind `ec_r8169`.
  - r8168's interrupt thread on CPU 3 at its FIFO 50 cannot run while the
    servo thread waits for the input frame: every frame then waits out the
    wait (132 us). It needs FIFO 99 there too, or to stay off that CPU.
  - Once halrun's own unload hung after a run under load (`halcmd unload
    all` and `rtapi_app` spinning, ecat already unloaded); ended by hand.

## Start time

### XDP program left on the card (2026-11-15)

- **Before:** ecat load to OP 4.4 s, of which 3.0 s link down/up. Raw BPF
  test: attach and detach restart the link (igc 2.1 s, igb 1.6 s); replacing
  a program restarts igc, not igb; binding/closing AF_XDP sockets does not.
- **After** (master 3ee80d27 attaches once and leaves it):

| | N100 before | N100 after | turner before | turner after |
|---|---|---|---|---|
| idle master start | 3.45 s | 0.37 s | 2.93 s | 0.82 s |
| halrun to OP (with handover) | 4.4 s | 1.47 s | 3.82 s | 1.58-1.60 s |
| idle master again after halrun | ~3.5 s | 0.42 s | 2.92 s | 0.82 s |

### LinuxCNC start and `COMM_TIMEOUT` (2026-12-15)

- **Setup:** QtPlasma, time stamps on LinuxCNC's output, `TWOPASS = verbose`.
- **Result:** task's first motion command (33) waits `[EMCMOT]COMM_TIMEOUT`
  (1 s) from ~0.39 s; ecat's `loadrt` took 0.75 s (0.85 s stopping the idle
  master): 0.04 s margin. Of 0.70 s in halrun: 0.30 s master start and scan,
  0.34 s for 21 blocking SDO downloads at 16.2 ms each (the idle thread's
  4 ms send interval between the four steps).
- **After:** master 1d86a0b6 (uspace-v1.11): 0.94 ms a download (simulated
  bus); ecat's `loadrt` in LinuxCNC 0.39 s. Write sets `COMM_TIMEOUT` >= 3 s.

## CiA 402 drives at the machine

All on the plasma cutter's ECT60s with the user, LinuxCNC 2.10 unless said.

### Zero at start (2026-11-14)

Copy with `cia402.zero-at-start` on X and Y (QtPlasmaC, switch homing),
drives powered throughout. At restart `pos-zero` = the drive's counts
(X 14229, Y 17397), `pos-fb` 0; homed without following error; homed
positions agree with before (X 784 counts = 7.84 mm, joint 7.82; Y 19.38 mm
both). Next restart: `pos-zero` taken anew. Not tried: drive homing with
zero-at-start, a drive that loses power between runs.

### Changing modes with `opmode-cmd` (2026-11-14)

- **Setup:** X, halrun, `cia402: {mode: pv, modes: [csp]}`, pins by `halcmd`.
- **Result:**
  - Disabled: `opmode-cmd` 8 and 0 switched at once, nothing moved.
  - To CSP while moving in PV with `pos-cmd` far away: the drive crept on at
    1.5-3 mm/s (204.5 -> 212.9 mm): the profile wrote the moving actual
    position as target every cycle. Fixed: the held target is taken once on
    entering CSP (C test `test_mode_change_into_csp_holds_a_drive_that_moves`);
    again: held (target 21702, actual 21705).
  - `pos-cmd` moved 3 mm and back in 0.02 mm steps: followed.
  - Back to PV: ramped to 2 mm/s. PP (not in the file): shut down at once,
    `fault-reason` 7, stayed down until `enable` dropped.
  - The ECT60 has no 0x607F; PP now requires 0x607D:01/:02 only. PP from the
    window afterwards: 1 and 5 mm steps both ways, last move 3 counts from
    target.

### PV as a spindle (2026-11-14)

X as `spindle.0` in AXIS (`velo-scale` 100, S60 = 1 mm/s). M3/M4, S changes,
a program and E-stop: speeds 1.00-1.03 and 2.0 mm/s, E-stop to "Ready to
switch on" within one 47 ms sample, 0.02 mm after the last moving sample.
**Found:** the ECT60's 0x606C jumps between about -5 and +5 mm/s at an even
1 mm/s: derive spindle speed from `pos-fb` (`ddt` + `lowpass`). It reaches
speed in ~1 ms (0x6083 100000 counts/s^2), so the `at-speed` wait was not
seen.

### Cutting with the arc (2026-11-14)

QtPlasmaC, auto shift, zero-at-start: homed, a test piece cut with the arc
("everything worked"). Events: only the start (shift 529 us, 2 cycles).

### Following error from the drive's filter (2026-11-16)

- **Setup:** 1 ms, Response card, 0x60F4 added to X's inputs; ECT60 servo
  mode 1 (Kp 4000, Kvff 30).

| | 0x2009 | Lag | At constant speed | Target behind `pos-cmd` | Drive's own error (0x60F4) |
|---|---|---|---|---|---|
| X, 20 mm/s | 25600 us | 17.3 ms | 0.37 mm | 17 cycles | 0.04 mm |
| X, 20 mm/s | 6400 us | 7.7 ms | 0.19 mm | 7 cycles | 0.04 mm |
| X, 20 mm/s | 2000 us | 5.5 ms | 0.14 mm | 5 cycles | 0.04 mm |
| X, 100 mm/s | 2000 us | 4.6 ms | 0.48 mm | 4 cycles | 0.07 mm |
| Y, 100 mm/s | 25600 us | 16.4 ms | 1.65 mm | (no 0x60F4) | |
| Y, 100 mm/s | 2000 us | 4.7 ms | 0.49 mm | | |

- **Showed:** the drives' loop was never the problem; their command filter
  0x2009 "Filter Time" (factory 6400 us) stood at its maximum 25600 us in all
  three drives' EEPROM and delays by about half its time. ECT60 0x6077 reads
  a constant (-1998 on X, 0 on Y, Z). Y's 0x2023:02 (Ki) reads 0 (factory
  100). Response on X on 2026-11-28: lag ~4.2 ms.

### Homing (2026-11-25, 2026-11-27/28)

- **cia402_homecomp**, X: method 21 (home switch IN5; the drive's RAM still
  had IN4 from an earlier test): found the switch, final move to `HOME`,
  following error 0.01 mm. Method 36 (torque to the end stop) with the drive
  enabled again: no humming, but X stood 27-47 counts off its target while
  0x60F4 read 1-2: the ECT60 needs ~200 ms after "Operation enabled" before
  it follows. With a 200 ms hold (`home-again-ms`): 397/397, 398/398, 396/396
  counts; home point repeated within 0.02 mm. Through `index-enable` with
  the hold: 300/300 twice, no fault.
- **Bring-up rows** (2026-11-27, copy without zero-at-start, ECT60 "as
  new"): rows Reaches OP / Enables / Follows from data; the workbench's own
  following-error stop (0.01 mm, fast jog: `fault-reason` 13); method 21
  homed X after the Switches card found the home switch (0x60FD bit 20 =
  IN5). 2026-11-28: Switches card with 0x60FD as one pin and as bit field,
  SDO Watch on bits 2 and 20, follow check green after homing.

## Simulated drives on the EaserCAT 3000

The EaserCAT 3000 (STM32F407 + AX58100, SOES) as slave 4 on the plasma bus,
with firmware of our own (local work copy, not published). Written from the
same documents as ecat's code: it shows that ecat works on a real bus, not
that the documents were read right.

### Feedforward on a simulated CSP drive (2026-11-16)

- **Setup:** servo cascade model (Kp 40/s, Kv 200/s), halrun, 1 ms, shift 520
  us, 2 cycles; `pos-cmd` a 10000-count sine at 2 Hz (125660 counts/s,
  1.58e6 counts/s^2 peak).

| Feedforward | `pos-cmd` - `pos-fb` | Drive's 0x60F4 | Lag |
|---|---|---|---|
| none | 3173 counts | 2930 | 26 cycles |
| velocity 1.0 | 260 | 195 | 1 cycle |
| velocity 1.0, torque 5e-5 %/(count/s^2) | 124 | 128 | 1 cycle |

- With 8 substeps per cycle (target interpolated, as drives do): 0x60F4 17
  counts with full feedforward (was 128); an offline copy of the model matches
  within 1 count, so values, units (0x60B2 per mille) and timing reach the
  drive as designed.
- **Response card** (40 mm at 100 mm/s, 1000 mm/s^2, 1000 counts/mm): lag
  25.65 ms -> 1.00 ms, error at constant speed 2.565 -> 0.100 mm, torque per
  acceleration 0.04979 (model 0.05); after the substep change 26.53 -> 1.87
  ms (the bus's 2 cycles).
- **Edges:** not enabled or in fault, `velocity-ff`/`torque-ff` exactly 0
  (3168 samples); never above the command's own (125660 counts/s, 79.0 %);
  enabled mid-sine: 0 in the first cycle, then the command's (no spike);
  following-error fault (0x8611) and enable dropped: 0 in the same cycle.
- **LinuxCNC 2.10** (AXIS sim with the drive as joint 0, 100 mm/s, FERROR 5):
  f-error at most 0.087 mm over four 40 mm moves; without feedforward 2.59 mm
  and "joint 0 following error".
- **Found and fixed in EtherCAT Setup:** `velo-scale` not set in CSP (0x60B1
  1000 times too small); torque per acceleration fitted against the command
  (a quarter low; now against `pos-fb`); drive test asked objects as `uint8`
  only. In the firmware: SOES polled from `loop()`, never on SYNC0.

### DC reference clock (2026-11-16, 2026-12-13)

With slaves 0-3 `unused` the master took slave 0 (first DC-capable) as
reference clock and requested OP for it: the unconfigured ECT60 refused
SAFEOP (AL 0x001E). After master 52eabcf4: "Using slave 4 as DC reference
clock", slaves 0-3 PREOP without error, shift 514 us, 2 cycles, pll-err -4 ns.
2026-12-13, no `dc:` in the file at all (THCAD reader only): same AL 0x001E;
master 97e59dc5 requests OP for the reference clock only when configured: no
error.

### Simulated StepperOnline A6 (2026-11-17)

- **Setup:** identity, PDOs and dictionary from the A6 ESI (V0.04), the drive
  model behind it; halrun, 1 ms.
- **Result:** OP with DC, 2 cycles; following error +-3040 counts on the
  10000-count 2 Hz sine without feedforward, 184 with velocity feedforward
  through 0x1600 + 0x60B1; free run refused (AL 0x0027); at 1.1 ms Er74.0.
  Own mapping (`use_own_pdos`, 2026-11-21): 0x1600/0x1A00 taken, OP.
- **Found:** ESI profile number under `Profile/ChannelInfo/ProfileNo`; no SDO
  info, so 0x1000 must be read from every CoE slave; default PDOs
  0x1701/0x1B01 lack 0x6060/0x6061 (the drive came up in mode 0); the ESI's
  dictionary and PDO definitions disagree for 0x1702 and 0x1B04.

### DJR A6 Autotune on the simulated A6 (2026-12-10)

- **Setup:** a6-sim-3 (servo model with two-mass load, delay, encoder noise),
  ECT60s and 7000 unused; Response card (8 mm at 50 mm/s, 1000 mm/s^2), the
  program (conservative, headless), the card again.

| | Factory gains | Speed feedforward 100 % | After the program |
|---|---|---|---|
| 0x60F4 peak | 1.22 mm | 0.203 mm | 0.0063 mm |
| overshoot | 0 | 0.184 mm | 0.0024 mm |
| settled within 2 um | 220 ms | 185 ms | 26 ms |

- Program's own verify: peak 0.0021 mm, rms 0.0006 mm; speed gain 25 ->
  115.7 Hz, position gain 40 -> 248 rad/s, 57 EEPROM writes, no ALF1.3.
- Without real-time priority for the program, the unused ECT60s left OP
  (AL 0x001A) within seconds. The model step takes up to 0.6 ms: 1 ms works,
  0.5 ms would not.
- A wrong scale (100000 instead of 838860.8 counts/mm) made the program read
  rest noise as ringing and oscillate the axis at 54 Hz; with the right scale
  6.4 % better.

## Serial and EoE

### Serial channel on the EaserCAT 3000 as an EL6021 (2026-11-16)

- **Setup:** slave 4, 1 ms, halrun, master 1.3+git20261115.79e91fc1; the
  card's UART to a USB adapter (a real wire). Simulator first (2026-11-15):
  mb2hal 19200 8E1, 115200 8E1 continuous, 9600 8N1: 108-171 requests, no
  error.
- **Result:**
  - All 256 byte values, then 2048 bytes both ways at 2400-115200 baud 8N1:
    complete; line rate up to 57600, ~7500 bytes/s at 115200 (22 bytes per
    handshake, three cycles). 8E1, 8O1, 8N2, 7E1: complete.
  - mb2hal 9600-115200: 175-380 requests in 6-10 s each, no error.
  - `send-continuous` 8E1 at 19200/57600/115200: complete, 1300 / 2560 /
    3400 bytes/s.
  - Card reset during mb2hal: WC incomplete 124 ms, channel settings written
    again within a second, mb2hal went on (896 requests in 30 s, no error).
  - With EoE traffic on the same slave: 601 requests in 20 s, no error.
- **Found:** the card's internal oscillator was 4 % slow: 18 of 2048 bytes
  lost at 2400/4800 (none with the crystal); the pacing has no margin for a
  terminal off by percents. SOES hangs its mailbox on a subindex missing in
  the middle of an object. Not tried: LinuxCNC, a real terminal.

### EoE (2026-11-15, 2026-11-16)

- **Simulator** (one mailbox, several protocols, master c7585ee9):

| | No EoE | EoE before | EoE after |
|---|---|---|---|
| ten SDOs at configuration: OP? | yes, 0.37 s | no | yes, 0.40 s |
| 50 SDO uploads in OP with frames echoed | 50 of 50 | 44 of 50 | 50 of 50 |

- **halrun** (EaserCAT 3000 with SOES EoE + lwIP, slave 4, 1 ms, 512-byte
  mailboxes):

| | |
|---|---|
| All five slaves in OP | 2.2 s after `loadrt`, as without EoE |
| ping 56 / 1472 bytes | 30 of 30 each, 13 / 51 ms average |
| web page, 20 times | 20 of 20, 47 ms |
| ping saturated (1000 bytes at 100/s) | all answered at 66/s, ~0.5 Mbit/s each way |
| 60 SDO reads on the EoE slave, EoE saturated | none failed, 35 ms each |
| `host-ip` set by ecat | device up 2.4 s after start, 100 of 100 pings, page 43 ms |

  `dc-jitter-measure` quiet vs EoE saturated (ns): send-offset mean 5394 /
  5495, max 43097 / 43556; pll-err max 5948 / 11463; no PLL reset, 2 cycles.
  EoE in the cyclic frames costs the servo thread nothing visible.
- **Fixed in the master on the way:** `ethercat ip` layout, an unanswered
  set-IP request hanging the tool, untaken frames never freed, SOES's mail
  waiting (every frame 100 ms under load), one put-aside slot too few, SDO
  dictionary requests giving up early, two mailbox writes in one frame (the
  second replaces the first: any slave with EoE and SDO traffic).
- **LinuxCNC 2.10** (2026-11-16, QtPlasmaC, 1 ms): OP 3.0 s after start, the
  device up without a command; 6 min of a 1472-byte ping every 50 ms and
  200 kB downloads while the user homed and jogged: 7458 of 7458 pings
  (median 108 ms, max 157 ms), 51 of 51 downloads (27 kB/s), `txdrop`/
  `rxnobuf` 0, no event, no following error; shift 539 us, 2 cycles.

## The EaserCAT 3000 link fault (2026-11-28/29)

- **Setup:** plasma bus, halrun, 500 us, 5 min each, ESC error counters
  (0x300-0x313) cleared after OP.
- **Result:** 2026-11-28 WC zero every few seconds, then the whole bus fell.
  2026-11-29, slave 4 in OP: 0 bad cycles in 5 min; 20 min under `stress-ng`
  with an SDO read a second: 1 bad cycle, always slave 4 port 0 (one invalid
  frame, one processing-unit error; slaves 0-3 one forwarded error). After a
  cable swap: link 3-4 down 486 times, 831584 frames lost, 220 bad cycles,
  1183 of 1183 SDO reads failed; slave 3 port 1 RX errors and lost links 255
  (saturated), slave 4 port 0 23 invalid frames, 178 RX errors. Card alone on
  the N100's igc with a good cable, 20 min: 0 bad cycles, all counters 0.
- **Showed:** the fault is the physical link between the 7000's port 1 and
  the 3000's port 0 (cable, seating, connector), not the firmware. Clear
  saturated counters before reading them.

## Real-time check

### Measurements here and on turner (2026-11-17)

- **N100, threads only** (50 us + 1 ms, 2.10 and 2.9.4), 10 s at rest:
  99.99 % within 10-16 us, largest 13-21 us. As root, 1 ms, 30 s under
  stress-ng: late at most 56 us (rtla: 30 us), no SMI; findings governor,
  i915.enable_dc, turbo, sound power saving, vm.stat_interval,
  timer_migration; spikes with rescheduling interrupts (15 of 23). `--improve`
  with turbo off: no change beyond the noise (99.99 % 45 -> 46 us).
- **Training case N100** (plasma bus, halrun, 60 s under stress-ng): card
  IRQs on CPUs 0-2 found with `irq-cpu: 3` as the fix; with it, no finding.
- **turner, one boot parameter removed at a time** (1 ms + 100 us base, 3 min
  each under stress-ng, threads only):

| Taken away | Late max / 99.99 % (us) | Check said |
|---|---|---|
| nothing | 16.4 / 13 | EEE on enp1s0 (true); ASPM (false, fixed) |
| rt-cpu-performance | 21.5 / 16 | governor powersave |
| acpi_mask_gpe=0x6F | 17.7 / 14 | nothing (no GPE storm) |
| i915.enable_dc=0 | 16.6 / 14 | nothing |
| irqaffinity=0 | 18.5 / 15 | no irqaffinity, ahci IRQ on the RT CPU |
| isolcpus | 13.9 / 10 | no isolated CPU |
| nohz_full | 15.7 / 11 | tick on the RT CPU |
| rcu_nocbs | 18.5 / 14 | nothing (nohz_full offloads RCU) |
| max_cstate=1 | 16.4 / 14 | nothing: rtapi_app holds `/dev/cpu_dma_latency` at 0 |
| pcie_aspm=off | 18.4 / 14 | ASPM |

  No single parameter moved the numbers beyond the noise (14-22 us) with the
  threads alone; the set's value showed with LinuxCNC and its GUI
  (2026-11-14: ~300 us spikes).
- **GPE case beside LinuxCNC** (2026-11-26, turner, gmoccapy, 120 s twice):
  with the mask late at most 19.6 / 22.1 us, without 52.6 / 19.0 us; gpe6F
  never fired. The rule `acpi-gpe-storm` is still untried on a real storm.

### The probe beside LinuxCNC (2026-11-17)

- `rtla timerlat` beside LinuxCNC caused "Unexpected realtime delay" (>420 us
  at 500 us): its start 39 us, its end 57 us late; loading/unloading
  `ecat_rtprobe` three times: under 14.5 us. So no rtla in attach.
- `ecat_rtprobe` beside QtPlasma (500 us, its own sampler loaded): 10 s,
  20027 cycles, late at most 13.5 us, removed cleanly.

### Blind test on zx45 (2026-11-17)

The user alone with the 2.9 package on zx45: "works well". Found and fixed:
load step ran at rest without stress-ng (now refused, package recommends it);
no rule for too many isolated CPUs (`isolated-cpu-unused`); no rule for the
Mesa card's IRQ (`mesa-nic-irq-cpu`); ethtool missing silenced two rules
(`ethtool-missing`).

## Other trials

- **LinuxCNC 2.9.4** (2026-11-17): halrun with the 2.9 build on the plasma
  bus, 1 ms: all OP, shift 515 us, 2 cycles, drives "switch on disabled". The
  2.9 package's I/O test: all OP, 2 cycles, all 219 pins and params
  `halpins` predicts present with their types.
- **Window on a real screen** (2026-11-14): settings picker, bit pin column,
  I/O test restart, Write warning on an INI in LinuxCNC's source tree, Apply
  on a .tcl HAL file, a net name in *Connected to*, master interface change,
  `--report` without a master.
- **Master messages** (2026-11-14): an SDO read of a missing object (0x607F)
  on X gave three master ERROR lines shown on X's page only.
- **INI configuration in LinuxCNC** (2026-12-14, ecat-try-3-ini): AXIS up,
  slaves in OP, a drive renamed and a net added from the window; no motion.
- **Settings from HAL parameters** on the ECT60: every value of the type taken
  (7000 against the manual's 100-6000 for Peak Current): the drive checks no
  range.
- **Oversampling** on the bus: an ECT60 took 0x60FD twice in 0x1A00, the
  repeat's pin read its own bytes.
