# EtherCAT Setup

EtherCAT Setup (`ecatsetup`) reads the slaves on the bus (SII, CoE dictionary,
ESI files), proposes their process data, distributed clocks and HAL pins, lets
you check and edit the result (kept in the machine's INI file, in its section
`[ETHERCAT]`, which you do not need to edit yourself), tests it without
LinuxCNC, and writes it into a LinuxCNC configuration. It also diagnoses slaves
that do not reach OP and watches a running LinuxCNC.

```
ecatsetup --gui [--ini machine.ini] [--esi folder]
```

The window is the way to use it. Apart from the workbench it only reads from the
bus, and reading needs a running EtherCAT master, the userspace master or IgH's
kernel master ([Getting started](getting-started.md)).

Everything the window does with a file can also be done from the [command
line](#command-line), which is what scripts use. The file's format and every
option of the command line are in the [reference](reference.md).

Contents:

- [The window](#the-window): a tour of the tabs, and the [Help](#help) tab;
- [Bringing up a new slave](#bringing-up-a-new-slave): where a proposal comes
  from, ESI files, how-tos for [a spindle encoder](#a-spindle-encoder-el5101),
  [a Modbus VFD on a serial terminal](#a-modbus-vfd-on-a-serial-terminal-el6021)
  and [a device's web page over EoE](#a-devices-web-page-over-eoe),
  synchronisation;
- [Troubleshooting a slave](#troubleshooting-a-slave): five questions, and the
  steps to answer them;
- [The workbench](#the-workbench): I/O, SDOs, moving a drive, homing;
- [Writing the configuration into
  LinuxCNC](#writing-the-configuration-into-linuxcnc);
- [What the slaves give in LinuxCNC](#what-the-slaves-give-in-linuxcnc): the
  component, the servo period, and the pins and behaviour of [CiA 402
  drives](#cia-402-drives), [encoder channels](#encoder-channels), [serial
  channels](#serial-channels), analog and stepper terminals, EoE and modular
  devices;
- [Real-time timing](#real-time-timing): how late the real-time threads start,
  why, and changing one thing at a time;
- [Event log and report](#event-log-and-report): what to send when asking for
  help, and [a capture of the bus](#a-capture-of-the-bus) for a device the
  developer does not have;
- [Device files](#device-files): keeping what you learnt about a device, and
  sharing it;
- [Which LinuxCNC](#which-linuxcnc): the run-in-place tree it works with;
- [Starting the master](#starting-the-master): when the window offers it, and
  the command;
- [Command line](#command-line).

## The window

Open the window (needs `python3-pyqt5`):

```
ecatsetup --gui                 # the window
ecatsetup --gui machine.ini     # with that machine chosen, as --ini does
```

With a machine chosen, its `[ETHERCAT]` is the configuration. The window is a
shell around the same functions the command line uses (`ecatsetup/session.py`):
whatever the window does with a file, `--check`, `--update`, `--diagnose` and
`--apply` do too.

The screenshots below were taken from the window against a fake bus of two
EaserCAT 7000 slaves, so they show the layout, not a real machine.

```
ecatsetup --gui [--ini machine.ini] [--esi folder]
```

Without a file the window starts empty. Nothing is read from the bus until you
ask (*Read the bus*), and nothing moves until you start a test and hold a
button. Reading the bus needs a running master: see [Getting
started](getting-started.md).

### The frame

The dark strip on top shows first **the step you are at** on the way to a
running machine, such as *Step 4 of 6: Other connections ▸* (the six steps of
the guide, grouped in three on [Start](#start)); a click opens [the
guide](#the-guide) at that step. It is hidden while the guide is open, and while
the workbench or a watch runs. In the advanced view the open configuration
follows (`new`, or the file name; `*` means unsaved changes), the transport and
the cycle time. The label to the right of them says **who drives the bus**,
since what the window can do follows from it:

| Label | What runs | What works |
|---|---|---|
| *No master* | nothing | the files; reading the bus needs a master first |
| *Master (idle)* | `ethercat-uspace start` (the slaves wait in PREOP) | reading the bus, Examine, SDOs; the workbench takes the bus over |
| *Workbench* | ecat in halrun, started from this window (OP) | outputs, drives, SDOs, live values; LinuxCNC cannot start |
| *LinuxCNC runs* / *Watching LinuxCNC* | LinuxCNC with ecat (OP) | reading the bus, Examine, SDOs (through LinuxCNC's master), watching its pins and setting the inputs of ecat LinuxCNC does not connect; nothing moves, no workbench |

After it comes what was read from the bus (`4 slaves read`, or how many need
attention). A click on the label opens a menu with what can be started or
stopped from here (the master, the workbench, watching), each with the reason
when it cannot be now, and *Start the idle master again after the workbench*. A
button elsewhere that cannot work in this state says why.

To the right: the **File** menu, **Advanced** ([the simple and the advanced
view](#the-simple-and-the-advanced-view)), the language (*EN ▾*, [the window's
language](#the-windows-language)) and **Save**. The save button depends on what
is open:

- With a machine's INI file chosen, the configuration is in that file and the
  button is *Write*: amber and reading *Write to <folder> ●* while something is
  not written into the machine's configuration, grey and reading *Written* when
  everything is. A press is *Write* on the LinuxCNC tab (so is *File > Write
  into LinuxCNC*, Ctrl+S).
- Without a machine it is *Save* for an INI file of the bus alone (*Save changes
  ●* / *Saved*).
- A configuration just proposed from the bus has no file yet: the button reads
  *Save as...* and stays grey, since writing into LinuxCNC puts it into the
  machine's INI file.
- Saving into a folder that does not exist asks whether to create it.

While a test or a watch runs, a red **STOP** button appears there too.

The **File** menu holds Open the INI file (a machine's, which chooses the
machine, or one of the bus alone), Import lcec XML, Save (Write into LinuxCNC
while a machine is chosen), Save as (only without a machine), Read the bus,
Update the file from the bus, Check, Add ESI files, Start the workbench, Watch
LinuxCNC that runs, Stop the workbench or the watching, Advanced view, and
*EtherCAT terms* ([the window's language](#the-windows-language)). Under
**Appearance** you choose a **Light** or **Dark** window; it changes at once and
is kept in `~/.config/ecatsetup/settings.yaml` (`theme: light` or `theme: dark`)
for the next start. Light is the default, and the screenshots in this document
show it.

Every page fits a window 1024 pixels wide without scrolling sideways: cards that
stand side by side go one under the other in a narrow window, a long choice in a
box is cut (the list opens wide), and a card's line under its title is one
sentence (hold the mouse over it for the rest, or press its *?*).

A choice box changes only when you open it (a click, Space, Alt+Down): the mouse
wheel and the arrow keys over a closed one scroll the page, so that scrolling
never picks a homing method or connects a pin by itself.

### The simple and the advanced view

![A slave's page in the simple view](images/gui-simple-slave.png)

The window starts in the **simple view**: what a new machine needs, in words.
The **advanced view** (*Advanced* in the strip on top, or *File > Advanced
view*) shows everything besides:

- on a slave's page the process data, the PDO assignment, DC and
  synchronization, the settings (SDOs) and the cards at the end of the page;
- on the workbench the drive's CiA 402 state and status word, the response
  measurement, every pin and the SDO card;
- in Diagnose the slave's own processor, its and the master's messages, the
  long-term history and the event log;
- on the LinuxCNC tab the connections typed in *EtherCAT pins* and the
  parameters;
- in the strip on top the file, transport and cycle;
- object numbers: a slave's vendor, product and revision, and an object named in
  brackets in a text, such as the mode's "(0x6060:00)" or the homing fields'
  "(SDO 0x6098:00)". The simple view says the same in words.

Nothing in the configuration changes with the view; it is kept in
`~/.config/ecatsetup/settings.yaml` (`expert: true` or `false`). A link to a
card of the advanced view (a row of *Bring-up*, a device note) turns the
advanced view on.

When such a card holds an error or a warning, the simple view says so on the
page, in the amber card **To put right in the advanced view** (which card, and
*Show it in the advanced view*, which turns the advanced view on and scrolls to
it). This is done:

- on a slave's page for *Process data* (a mode such as CSV chosen whose objects,
  0x60FF and 0x606C, are not mapped yet) and *Settings*;
- in Diagnose for *PDI status* (the slave's own processor) and the long-term
  history.

Where the program can put it right by itself the card has that button too: *Add
needed* maps the objects the mode set needs. The screenshots in this document
show the advanced view.

Five tabs, each for one thing you work with: **Start** (what to do next),
**Bus** (the slaves and the master), **LinuxCNC** (the machine's configuration
and a LinuxCNC that runs), **Real-time** (its timing, [Real-time
timing](#real-time-timing)) and **Help**.

The Bus tab has the slaves on the left, the master first, and the one you choose
on the right in three modes, the row of words above it:

| Mode | A slave | The master |
|---|---|---|
| **Configure** | its part of the configuration: mode and sync, process data and pins, settings ([Bus](#bus)) | the network card and the distributed clocks |
| **Run** | the workbench's controls for it: outputs, SDOs, moving, homing and tuning a drive ([Run: the workbench](#run-the-workbench)); while LinuxCNC is watched, its pins (the unconnected inputs can be set) and SDOs | what runs, the synchronisation, every slave's state ([Run: the master](#run-the-master)) |
| **Diagnose** | examining it: its way to OP, what it says, cables, messages, long-term ([Diagnose](#diagnose)) | the guide for a running machine, the event log, the symptoms, report and capture |

Run of a slave needs the workbench (LinuxCNC must not run) or a watched
LinuxCNC; when neither runs it offers to start the workbench.


### The window's language

The list beside *Advanced* chooses the window's language:

- **EN**: English, technical (the program's own words);
- **EN casual**: English for someone new to EtherCAT: the same, said in plain
  words with few technical terms, the exact values (object numbers, codes) kept;
- **SV**: Swedish, technical; English abbreviations and names stay (PDO, SDO,
  DC, CSP) and so do some tab names (*Start*, *Bus*, *Real-time*); cards and
  buttons are translated, and a text that names one uses the name shown;
- **DE**: German, technical, with the terms of Beckhoff's German documentation
  and CiA 402 (*Deutsch (ungeprüft)*: not yet reviewed by a native speaker);
- **FR**, **ES**, **IT**: French, Spanish and Italian, technical and short (*non
  relu*, *sin revisar*, *non revisionato*: not yet reviewed by native speakers);
  the window's tab, page and card names stay as in SV and DE.

The window changes at once and stays on the page shown; while the workbench,
watching or a measurement runs, it changes when that ends. The choice is kept in
`~/.config/ecatsetup/settings.yaml` (`language:`).

Everything that leaves the window stays English: the files written into
LinuxCNC, the saved report, the real-time report and list, the command line and
this documentation. A text with no translation yet is shown in English. The Help
tab shows this documentation, in English.

**EtherCAT terms** in the File menu chooses the words for the two ends of the
bus: *slave/master* (the default, the words of most manuals and of LinuxCNC's
forum) or *SubDevice/MainDevice* (ETG's newer terms). The window is made again
at once, in every language. The choice is kept in `settings.yaml` (`terms:`);
with ETG's terms, *Write* puts `MAINDEVICE` and `SUBDEVICE` lines into the INI
file and the slaves' pins get their ETG names too (`subdevice-online` beside
`slave-online`, see [the lines](reference.md#the-lines)); the old names keep
working.

### Start

![Start](images/gui-start.png)

The line at the top tells what is open: configuration, bus, INI file. Under it,
**Commissioning** shows the way in three cards side by side, each with where it
stands and its buttons, always there (greyed out when they cannot be used yet):

| Card | Says | Buttons |
|---|---|---|
| **Bus** | how many slaves were read, the configuration's errors | *Start the master...* (when none runs), *Read the bus*, *Workbench* |
| **Configuration** | the machine's INI file (or that none is chosen), drives without a joint | *Make a configuration to try...* ([a configuration to try the bus in](#a-configuration-to-try-the-bus-in)), *Open the INI file...*, *Joints and pins* |
| **LinuxCNC** | not written yet, written, starting, runs | *Write...*, *Start LinuxCNC* ([Back and forth](#back-and-forth)), *Watch LinuxCNC* (while it runs) |

A card that is done has a green tick; the one to do now has a blue frame, and
the button of the next step is blue.

- *Guide ▸* on a card opens [the guide](#the-guide) at its first step that is
  not done; *Step-by-step guide* at the top opens it where things stand.
- Once the files are written, the joints and the rest count as done: what is
  still simulated was your choice.
- Under the cards one sentence says what to do now (with its own button when no
  card has it: open a file, save, the configuration's errors).

#### The guide

![The guide at Other connections](images/gui-guide.png)

A bar under the tabs that leads through the six steps one at a time (*Bus*,
*Machine*, *Joints*, *Other connections*, *Writing*, *Trial*). It shows:

- the step's number (a green tick when it is done);
- what to do in it in a sentence or two;
- the one button the step has (*Read the bus*, *Open the INI file...*, *Write
  into LinuxCNC...*, *Start LinuxCNC* ...);
- *◂ Back*, *Next ▸* and *✕*.

Each step shows the page where it is done: the Bus tab for the bus, the LinuxCNC
tab at the card of the step (*Joints*, *Common LinuxCNC pins*, *Write into
LinuxCNC*), the workbench for the trial. Next goes on whether the step is done
or not. The step *Writing* first says how many errors the file has and leads to
them.

Then **Tasks**, each with its steps in order and a button that takes you to
where the step is done (a tab, or an action such as *Read the bus*). Three are
shown at once (*Bus trial in LinuxCNC*, *New machine from a sim configuration*,
*Conversion from lcec*); *More tasks* shows the others. The tasks:

- *Bus trial in LinuxCNC* ([a configuration to try the bus
  in](#a-configuration-to-try-the-bus-in));
- *New machine from a sim configuration*;
- *Conversion from lcec* ([From an lcec
  configuration](#from-an-lcec-configuration));
- *Changes to a running configuration*;
- *New slave bring-up*;
- *Manual slave operation*;
- *Drive homing* ([the guide](#from-linuxcncs-homing-to-the-drives); its last
  step's button *The guide* opens it on the Help tab);
- *Servo drive tuning* ([step by step](#tuning-a-servo-drive-step-by-step));
- *Computer timing* ([Real-time](#real-time));
- *Faults in a running machine* (the dot on *Diagnose*, watching LinuxCNC, the
  report).

### Bus

![Bus: the master](images/gui-bus.png)

On the left, the bus: *Master* and each slave with its position, name, pin
prefix, profile and AL state. A line under the list says whether the bus matches
the configuration. *Read the bus* reads it again; *Update the file from the bus*
brings the file in line with it (what changed is listed first); *Add ESI
files...* gives the program ESI files to propose from.

The **Master** page (on the right) holds, when both EtherCAT masters are
installed, **EtherCAT master**: the userspace master (linuxcnc-ethercat-uspace)
or IgH's kernel master. The configuration keeps the choice (`master: variant`);
without one the master that runs is used. With one master installed there is
nothing to choose.

With the kernel master:

- the page shows its card and driver from `/etc/ethercat.conf` in place of the
  interface, transport and interrupt rows;
- the header says *Master (kernel)*;
- the Real-time tab has no frame round trip (only the userspace master times the
  frames).

Changing from one master to the other moves the network card: *Start the master*
then shows the commands (`systemctl stop ethercat`, the card's own driver loaded
again, `ethercat-uspace start`, or the other way round) and runs none of them.

Otherwise the page holds:

- the network interface and the transport;
- the servo period: taken from the INI file once you have chosen one; without an
  INI file, or one without `SERVO_PERIOD`, typed in, 1 ms until then (enough to
  try slaves on their own with the workbench);
- **Network card's interrupts** and **Master's own threads** (`irq-cpu` and
  `cpu`): pin the network card's interrupts, and the master's own threads, to a
  CPU; "not pinned" leaves them where the system put them;
- **Distributed clocks** (below).

The line under the CPU rows gives the recommendation for this computer, with
*Use the recommendation*: the interrupts on the CPU isolated for real time
(`isolcpus=`, where the servo thread runs; marked "recommended" in the list),
the master's own threads not bound (they do no work in the servo cycle); without
an isolated CPU, neither pinned. With the interrupts pinned, ecat also puts
their threads above the servo thread when LinuxCNC starts, so that a frame that
comes back is handled at once and does not wait until the servo thread is done.

An amber line under it says when the card's interrupt has **no thread of its
own** (a Realtek card with `r8169` on a PREEMPT_RT kernel): its frames are then
received at normal priority, behind the desktop, and some come back too late.
Measured on such a card at 500 us: about 50 bad cycles a second; none with the
interrupts pinned on the isolated CPU; pinning them on a CPU that is not
isolated did not help. See [A card whose interrupt has no
thread](#a-card-whose-interrupt-has-no-thread).

**Distributed clocks**:

- whether to use them;
- *Who sets the time*: the slaves follow the servo thread, or the servo thread
  follows the reference clock, which is recommended (the fields of the other
  choice are greyed out);
- how often the reference clock is synchronised: choosing "the slaves follow the
  servo thread" sets it to 100 cycles when it was more or unset; more than 100
  is warned about, since the slaves' clock then wanders;
- the global shift time (`auto` lets the component find it; see [file
  format](reference.md#the-configuration)).

With `auto`, **Turn-around** chooses between *2 cycles: one frame a cycle* (as
always) and *1 cycle: two frames a cycle (trial)*. With *1 cycle* each servo
cycle first sends a frame that only reads the slaves' inputs and waits for it
(about 40 µs on a bus of four slaves), so that a drive's answer to the last
cycle's command, such as its position, is read a cycle sooner.

- A frame that is late leaves that cycle's inputs one cycle older, as with one
  frame; that is no error.
- Every slave with inputs needs one FMMU more for it (the master leaves a slave
  with too few out of OP). With *1 cycle* chosen, a red line under it names each
  slave whose chip has too few (register 0x0004, read with the bus).
- The Real-time tab's measurement beside a running HAL says whether *1 cycle*
  would fit, and how often input frames were late (see [What the check looks
  at](#what-the-check-looks-at)).

See [Two frames a cycle](design.md#two-frames-a-cycle).

When *1 cycle* pays: halving the servo period gives the same transport as *1
cycle* (125 µs with 2 cycles and 250 µs with 1 cycle both take 250 µs from
command to answer).

- A shorter period also shortens the drive's own interpolation (about a cycle)
  and leaves more room in each cycle; it costs twice the servo thread's
  processor time.
- *1 cycle* costs the wait for the input frame at the start of every cycle and
  leaves less room between the frame and SYNC0 (on the N100 here at 250 µs about
  20 µs).

So where the computer and the drives take the shorter period, the shorter period
is the better choice. *1 cycle* pays where the period cannot go lower: drives
that take no shorter cycle (often 500 µs or 1 ms), a slower computer, or a servo
thread too heavy for a shorter period. There it gives a whole period less delay
without more processor time.

![Bus: a slave](images/gui-slave.png)

Choosing a slave shows:

- its identity, its **name** (the pin prefix) and its profile; *Notes* shows the
  [notes on the device](#notes-on-a-device) under it (and *Hide* on the card, or
  *Notes* again, puts them away: it stays so as you go from slave to slave);
- under them, only when something needs doing that the page shows nowhere else,
  one line with a button: a slave on the bus but not in the file (*Update the
  file from the bus*), one in the file but not on the bus that was read, a CSP
  drive not connected to a joint yet (*Connect it to a joint*);
- **Bring-up**, for a drive: the way to OP and a first move, row by row, each
  leading to the card where it is done;
- **Problems**, when the proposal or the check found any;
- **Operation and synchronization**:
  - First the *Profile*: how ecat runs the slave. *CiA 402 drive* (enable, fault
    handling and the modes below), *Modular device* (I/O terminals, with their
    encoder and serial channels) or *Generic* (every entry a pin, nothing
    handled for you).
    - The profile the slave reports (its 0x1000) or its ESI file names is marked
      *recognised* and proposed; generic is always offered.
    - Choosing another one proposes the slave's PDOs again for it, after asking;
      its name, settings and DC stay.
  - *Used by LinuxCNC*: untick it for a slave that is only on the bus. The slave
    is left alone, in PREOP, with no pins; ecat still checks at start that it is
    the slave the configuration says.
  - The PDO assignment: for a device whose ESI file has predefined assignments,
    the box shows the one the file uses; choosing another proposes the slave
    again with it, after asking. The box is hidden for a device without them.
  - The Sync choice (free run, one of the slave's DC modes, or DC mode with user
    settings; see [Distributed clocks](#distributed-clocks)) with SYNC0's cycle
    and shift. For a mode that uses SYNC1, a row with SYNC1 every n SYNC0 cycles
    and its shift, filled from the mode.
  - Under it:
    - what the slave says about DC (chip, SII, ESI, CoE);
    - a line with the SYNC0 cycle it gets (the servo period times the cycle
      factor);
    - when there are any, what was *measured on the bus* on this kind of device
      at servo periods that were tried ([Measured SYNC0
      cycles](#measured-sync0-cycles)), with a warning when the servo period is
      at or below one that was refused.
  - For a drive, the CiA 402 modes (below) and the homing card
    ([cia402](#cia-402-drives));
- **CiA 402 modes**, for a drive: *Mode of operation* is the mode the drive
  starts in and runs in.
  - Under *Can also switch to* tick the modes it may switch to while it runs,
    with the pin `opmode-cmd`: for instance CSP and PP, or CSV and PV, for a
    drive that is sometimes a joint and sometimes positions on its own. A line
    under the boxes shows the pin's numbers (0 is the mode above); the mode
    above cannot be ticked twice.
  - *Homing by the drive's own method* is separate, since homing is not an
    `opmode-cmd` value. It shows the card **Homing by the drive**:
    - the method (from the drive's `0x60E3`, or all of the standard's), speeds,
      acceleration and offset, each label with the object it writes (*SDO
      0x6099:01*: a setting written at start; *PDO* when the object is in the
      process data);
    - *Enable the drive again after homing*;
    - behind *Show the lines for LinuxCNC (INI and HAL)*, the joint's INI lines
      with *Copy the INI lines* and the HAL lines with *Copy the HAL lines*: the
      `index-enable` net Apply writes, and the guards `home-max-travel` and
      `home-timeout-ms` with values worked out from the axis limits in the INI
      file and the homing speed;
    - for a joint that is a side of a gantry (a negative `HOME_SEQUENCE` shared
      with other joints), a warning that a gantry is better homed through
      LinuxCNC ([A gantry](#a-gantry-home-it-through-linuxcnc)).
  - The choice goes to Settings.
  - Switching modes is built and unit-tested but not yet tried on a drive
    ([Changing modes](#changing-modes));
- **Serial ports**, for a serial terminal (EL6001, EL6002, EL6021, EL6022;
  [serial channels](#serial-channels)): a row per channel with its port
  (`/dev/ttyECAT4`), the baud rate at start, the frame (data bits, parity, stop
  bits: the device's), *Send continuous* (for Modbus RTU above 38400 baud) and
  *RS485 (half duplex)*, which adds or removes the setting `0x80n0:06` (greyed
  out when the terminal has none, an EL6001). Under it the lines for mb2hal's
  INI file for each port, with *Copy the mb2hal lines*;
- **Network settings for EoE**, for a slave that speaks Ethernet over EtherCAT (its SII
  lists the protocol) or already has an address ([A device's web page over
  EoE](#a-devices-web-page-over-eoe)): *Give the slave an IP address* adds one,
  starting from a subnet `192.168.N.x` that no other slave and none of the
  computer's own networks is in (the slave `.2`, the computer `.1`); switching
  it off removes the block. The fields are the slave's address with its prefix
  length, the computer's address (`host-ip`; empty leaves the network device
  down), DNS server, host name and MAC address; an emptied field is taken out
  of the file. The slave gets the computer's address as its gateway. A gateway
  or mask in the file has its own row. Under them: the name of the slave's
  network device on the computer (`eoe0s4`) and what to try (`ping`, the web
  page), and the errors and warnings of the check for this slave;
- **Process data**: every PDO entry with its pin name and HAL type.
  - The first column gives the direction and the PDO (`out 0x1600`).
  - The columns Scale, Offset, Bit pins and Invert are shown only where an entry
    uses them (the *All columns* box shows them all), so that the rows fit a
    small window.
  - Clear a pin name to map an entry without a pin; entries the profile handles
    are marked as such and get no pin.

  An entry of several bits, such as a drive's digital inputs (`0x60FD`), can get
  `bit` pins: choose *bit field* in the HAL type list, or double-click the *Bit
  pins* cell. The **Bit pins** dialog has a field per bit (bits 0-15 on the
  left, 16-31 on the right): type a name where a bit should be a pin and leave
  the rest empty.
  - Above the fields the whole word is drawn, the highest bit first and a gap
    between the bytes: a named bit is blue, an inverted one amber, a name that
    cannot be used (two bits with one name, a name another pin of the slave has,
    a character HAL does not take) red. A click on a bit goes to its field;
    under it, which bits have a pin and their mask (`0x00070000`).
  - *Name every bit* fills the empty fields with `<pin>-0`, `<pin>-1` ...;
    *Clear all* empties them; each named bit has an *invert* box.
  - *Cancel* after choosing *bit field* leaves the pin as it was.
  - The *Bit pins* column then shows the named bits (`16 neg-limit · 17
    pos-limit · 18 home`). Choosing a type again gives back one pin.
  - An input can have both: keep its pin (a `uint` or `sint`, the whole word)
    and name the bits in the dialog (double-click *Bit pins*), as for a drive's
    digital inputs where HAL uses the word and some bits. *bit field* in the
    type list then keeps the bits only.
  - An output has one or the other, since both would write the same bits.

  ![The Bit pins dialog](images/gui-bitpins.png)

  An object listed several times in one PDO is oversampling: several samples of
  a value in one cycle (Beckhoff's MO1008, an EL5101's "4 Samples Counter
  value"). Each sample is its own row with its own pin, `counter-value-0`,
  `counter-value-1` ..., in the order of the cycle's samples.

  The *Invert* column makes a bit pin the opposite of the bit (`yes` for a bit
  pin; for a bit field the names of the inverted bit pins, set in the dialog),
  for normally closed switches such as an E-stop: no `not` is needed in HAL.
  While the workbench runs or LinuxCNC is watched, a change of *Invert* is made
  in the running HAL at once (each bit pin has a parameter `<pin>-invert` for
  it), so a switch can be tried without stopping LinuxCNC; *Write* keeps it for
  the next start.

  The order is: the profile, then its choices (for a drive the mode and the
  modes it may switch to; for a modular device what its channels are used for),
  then the PDOs these need. The mode choices say it themselves (the tooltip says
  why):
  - a mode the drive does not report in 0x6502 is greyed out (*not reported by
    the drive*);
  - a mode the device's PDOs cannot give is marked *the PDOs cannot give it*;
  - one that needs its open PDOs filled is marked *own PDO mapping*;
  - a mode the file already has stays selectable, so that it can be changed.

  When the mapping in the file lacks something, *Ways to get this* under the
  table lists what the device offers, the recommended one first:
  1. a predefined assignment;
  2. an own mapping in the open PDOs (just what is needed);
  3. fixed PDOs (which may bring entries nobody asked for);
  4. for a modular device, the assignment that gives a channel its index,
     external latch or more data bytes.

  Nothing changes until you press *Use this*: the slave is read and only its
  PDOs are replaced (pins of objects that stay keep their names; the rest of the
  slave's entry stays). The proposal itself never changes the assignment on its
  own: it names the better one in its notes ("recommended PDO mapping ... not
  applied until you choose it").

  Above the table, *Output PDO* and *Input PDO* offer every PDO of that
  direction in the device's ESI file, the file's one chosen. Each line says what
  the PDO gives for the profile and its modes: green when it has what they need
  (an open PDO: it is filled with it), amber when it lacks something (*fixed;
  lacks 0x6060 Modes of operation*) or cannot be changed.

  The last line of both boxes, in grey, is *Not advised: the slave's own*: the
  PDOs the slave has now, as the master read them at its scan, judged the same
  way. Choosing it (after a question) takes them as they are and writes none
  (`configure-pdos: false`).
  - It is not advised: a slave's own mapping is what a master or a tool last
    wrote into it, and many slaves keep that only until the power goes off. The
    configuration then no longer matches and LinuxCNC does not start.
  - Use it only for a slave that refuses every mapping written to it, or whose
    maker's tool has stored the mapping in it.
  - The line says whether it is the ESI file's default (then choose those PDOs
    instead: ecat writes the same at every start) or what a master or tool last
    wrote.
  - With the bus read, the check compares the file with the slave's own mapping
    (*Bus:* when they differ), and ecat does the same at start, with a line in
    LinuxCNC's error window naming both.
  - Choosing a PDO of the device again lets ecat write the mapping.

  Unsuitable PDOs are shown, not hidden. Choosing one takes it at once (from
  what was read from the slave; the bus is not read again).
  - An open PDO the file already has keeps its entries; a new one is filled with
    what the profile needs.
  - Pins of objects that stay keep their names, and the rest of the slave's
    entry stays.
  - Where the file has several PDOs of a direction, the box says so ("0x1A00 +
    0x1A01 (as in the file)"); *Add PDO...* adds one more.
  - While the slave's own mapping is used, both boxes show it first, as what the
    file has; choosing a PDO goes back to writing one. This is the only place to
    choose it (there is no separate box for `configure-pdos`).

  Under the table, lines say what the mapping lacks for the drive's modes (red:
  *cannot run as CiA 402 in CSP: 0x607A Target position missing*; grey: the mode
  objects 0x6060/0x6061 are not mapped, which is all right with one mode). They
  also say what the device's ESI file says about the PDOs in the file (a fixed
  PDO that was changed, PDOs that exclude each other, too many entries, an
  object that cannot be mapped that way).
  - *Add needed* (blue: it puts the red line right) maps the objects the red
    line names.
  - *Add object...* maps any object the ESI file lets be mapped (it goes into
    the first open PDO of its direction).
  - *Remove entry* takes the selected entry out.
  - *Add PDO...* assigns another of the device's PDOs with its entries.
  - A PDO that the ESI file marks fixed cannot be edited: the window says so and
    what to do (choose another PDO in *Output PDO* / *Input PDO*: one that has
    the objects, or the open PDO, which is filled);
- **InitCmds**: what the device's ESI file writes at every start (its InitCmds,
  such as Beckhoff's channel settings or StepperOnline's mode), a modular
  device's configured module list (`0xF030`) and a drive's mode where `0x6060`
  is not in the process data. These are written before your settings.
  - *Value* is the number written: for the mode row the mode's number (8 for
    CSP; it follows the mode chosen above), for the cycle time the servo period
    in ns (ecat fills it in at start where the vendor's tool would).
  - *complete access* writes a whole object at once.
  - *Add InitCmd...* (shown for every slave in the advanced view) adds one of
    your own: when (*PS*, PREOP to SAFEOP, or *IP*, INIT to PREOP), the object
    (it completes from the dictionary, which also gives its type), the type and
    the value (or *data*, hex bytes). Its *From* is *added*.
  - For an SDO written at every start the *Settings* card is enough; an InitCmd
    of your own is for when it must come before the settings or at INIT to
    PREOP.
  - Untick *Use* to leave a row out: it stays in the file, turned off, so that
    *Update the file from the bus* does not bring it back.

  The card shows every command of the ESI file, also those not used, with a
  *Status* column:
  - *written at start*;
  - *turned off*;
  - *needed* (amber: the file lacks it and the drive needs it; tick *Use* to add
    it);
  - *not in the file yet* (amber);
  - *not needed* (grey, such as the mode when `0x6060` is in the PDOs: the
    profile sets it every cycle);
  - *not written by ecat* (grey, with the reason).

  Not taken from the ESI file: objects the vendor's tool fills in itself (other
  than the cycle time), its own functions (such as diagnosis messages), and
  state changes ecat does not write at (only IP and PS); a note names what is
  skipped.

  A new proposal has these rows already, and also the state change timeouts the
  ESI file gives that are longer than the master's (`state-timeouts-ms`) and how
  long its SDO answers may take (`sdo-timeout-ms`). For a file made earlier,
  *Add what the device needs* (in Settings) adds them (shown when some are
  missing; *Update from bus* names them too, and adds nothing on its own);
- **Settings**: your own SDOs, written at every start, in PREOP, after the rows
  above.
  - *Add setting...* opens the slave's object dictionary: filter by object or
    name, objects writable in PREOP only (untick to see all), manufacturer
    objects (0x2000-0x5FFF) in bold, with type, size, access and, from the ESI
    file, range and default.
  - Select one or more and *Add*: each gets its name and type and the value the
    slave has now (else the ESI default, else 0).
  - PDO mapping objects are not offered; a command is offered grey, with why
    under the table, and can still be added.
  - You can also type an object; it completes from the dictionary.

  A row with a problem is coloured and explained under the table: not in the
  dictionary, not writable in PREOP, a value that does not fit the type or the
  ESI's range, another type than the dictionary's, or one that looks like a
  command by its name, write-only access or 0x1010/0x1011.
  - A command is a warning, not an error, and the file can be saved; but a
    setting is written at every start, so the command runs at every start.
  - What the notes on the device say of an object (such as the ECT60's `0x2010`,
    a command that must never be a setting) is the row's tooltip.
  - For a command once, use *Run command* on the workbench's SDO card.
  - *Read present values* fills the *Now* column from the slave.

  A CiA 402 drive in PP or PV (as its mode or one of its modes) plans its own
  moves, so its maximum velocity (`0x607F`, each axis's) must be a setting where
  the drive has the object.
  - The list under the table says so in red while it is missing, and *Add
    needed* (blue then; shown but not blue when it only offers the ESI file's
    InitCmds or timeouts) adds it with the drive's present value (check it).
  - In PP it adds the software position limits `0x607D:01` and `:02` the same
    way.
  - For a drive that keeps that limit, or its software position limits, in an
    object of its own, or ignores the standard's, *Set objects for missing
    limits...* (shown for PP and PV) keeps the object or the reason for the
    device type.
  - The drive's own following-error window is not offered: LinuxCNC's `FERROR`
    watches the error, as the workbench's own check does on the workbench. A
    drive window can still be added as an ordinary setting.

  *Values in hex* shows the values and *Now* as `0x` hex, as wide as the type
  (the SDO card's *Hex* box is the same setting). Type a value in either form,
  `255` or `0xFF`; the file keeps the number.

  The dictionary is the slave's own with the ESI file's ranges added; with no
  slave read, the ESI file's alone. `ecatsetup --check FILE --esi DIR` prints
  the same problems from the ESI files;

  ![Add settings: the dictionary picker](images/gui-settings-picker.png)

  ![The Settings card after Add](images/gui-settings.png)

- **Settings** (continued): *Remove setting* removes the selected rows. With no
  settings the card says so in a line instead of an empty table: most slaves
  need none;
- **Settings** (continued): *HAL parameter* and *HAL value* make a setting's
  value come from HAL, such as from the INI file, instead of the configuration
  ([Settings set in HAL](#settings-set-in-hal));
- **At the end of the page** (advanced view): the cards an expert looks at. They
  are *InitCmds* (above), **About the proposal** with *Propose again from the
  bus...* (reads the slave and replaces its whole entry with a new proposal for
  the profile and mode chosen, after asking; the name is kept, and so are the
  pin names, bit pins, inverts and scales of objects that are still in the
  process data, where the profile does not take them).

The links *Workbench →*, *Live →* and *Diagnose →* in the slave's header go to
those tabs with the slave chosen.

The list of slaves on the left of the Bus tab stays as you change between
*Configure*, *Run* and *Diagnose*: a slave chosen in one mode is chosen in all.
Off the Bus tab it shows only the slaves (the file's messages and its buttons
stay on the Bus tab), and while the workbench or a watched LinuxCNC has the bus
each slave's pill shows its state now (OP, a lower state, offline; a drive
*Enabled* or *Fault*) instead of the state read at the last scan.

### Run: the workbench

![Run: the workbench](images/gui-workbench.png)

A slave's **Run** mode, which works with no LinuxCNC. *Start the workbench* runs
`ecat` in `halrun` on the bus; the workbench's synchronisation and every slave's
state show in the master's Run. For the chosen slave:

- **Outputs** and **Inputs**, live, and **All pins**. A pin's tooltip names the
  object it is in the process data (`0x60FD:00`, `0x6041:00 bit 2`, with its
  name and PDO); *Object numbers* in the tables' heads shows them as a column
  (kept for next time). A drive's pins with one source object (`pos-fb` from
  `0x6064`, `stat-op-enabled` from bit 2 of `0x6041`) have it too; pins the
  profile works out (`fault-reason`) have none. Outputs are set here and go back
  to 0 when the workbench stops;
- **SDO**: read and write a CoE object while a master runs (the workbench, the
  idle master, or LinuxCNC's while it runs), and *Watch* objects live;
- for a drive: the **CiA 402 state chain**, live values, the status word, and
  **Move**, which can move the axis. It writes limits to the drive, needs *Hold
  to enable* held down (a heartbeat shuts the drive down if the window hangs),
  has jogs, runs, homing and *Reset fault*, and puts the drive's limits back
  with *Done*; **Switches** and **Response** (tuning). Read [the
  workbench](#the-workbench) before using it, and have the user at the machine.

While a LinuxCNC is watched the Workbench shows that LinuxCNC owns the bus: its
pins are under Bus, Run ([Watching LinuxCNC](#watching-linuxcnc)), the SDO card
works through LinuxCNC's master, and nothing moves from here.

### Run: the master

![Run: the master](images/gui-live.png)

The master's **Run** mode: what runs and what the bus does now; nothing here
changes the machine. (While LinuxCNC is watched, a slave's Run shows its pins,
and the EtherCAT inputs that LinuxCNC does not connect can be set.)

- **What runs**: the idle master (slaves in PREOP: they can be examined), the
  workbench or a LinuxCNC being watched, or nothing. *Watch LinuxCNC* starts
  watching a LinuxCNC that runs; *Stop watching* (or *Stop the workbench*) ends
  it. LinuxCNC cannot run while the workbench has the bus: *Watch LinuxCNC*
  pressed while the workbench runs says so and offers to stop the workbench.
- **Synchronisation**, while the workbench or a watch runs: DC state, where
  SYNC0 falls and the turn-around, the `pll-err` spread, the room for two
  cycles, where the network card's interrupts are, what was measured on the
  drives, the frames the master lost, and the long-term monitoring's rows;
  *Remember this period for the drives...* keeps what a good (or refused) run
  shows ([details](#synchronisation-in-the-masters-run)).
- **Slaves**, while the workbench or a watch runs: each slave's state (OP,
  PREOP, offline) and a drive's CiA 402 state, every 2 s. Click a slave to
  choose it (as in the list on the left): its Run then shows its pins.
- **Pins (the chosen slave)**: a slave's Run while LinuxCNC is watched: every
  pin of the slave with its value; an input of ecat that LinuxCNC's HAL does not
  connect (no net) has a setter, as on the workbench, and goes back to 0 when
  the watching stops; for a drive its CiA 402 state, status word and error code
  in one line.

### Diagnose

![Diagnose](images/gui-diagnose.png)

The **Diagnose** mode. With the master chosen, first **Bus health**:

- *Problems found.* names the slaves that are in the file but not on the bus,
  those examined that need attention, and those not in OP while the workbench or
  LinuxCNC runs;
- *Working; the event log has something to say.* gives what the event log means
  on this computer (as *What this means* does in the event log);
- *Looks fine.* when every slave answers and none was examined yet (*Examine
  all* reads their error counters too);
- *Working.* when they were and nothing was found;
- *Not known yet.* before the bus is read.

Then the **Event log**, the **Symptoms**, and last the guide *When something
goes wrong in a running machine*; *Examine all*, *Save report...* and *Save
capture...* are at the top.

With a slave chosen it is examined by itself the first time (only reads, about 2
s, when a master answers); *Examine again* reads again. A slave in PREOP while
only the idle master runs is where it should be: the title says it *waits in
PREOP*, its badge here and in the bus list is grey, and it is not counted as
needing attention (amber once the workbench or LinuxCNC should have taken it to
OP). The page shows a series of steps (each ok, warning or failed):

- what the slave says (AL state and status code);
- the cable and link (port error counters);
- *PDI status*: the slave's own processor (whether it runs behind the EtherCAT
  chip, and its synchronisation; see [step 3](#step-3-cable-and-connectors));
- the slave's own message history (0x10F3);
- for a CiA 402 drive, its state and error code.

A port counter that has reached 255 is marked: it cannot show whether the fault
is still there. The diagnosis then says to write the counter (0x0300 for rx and
phy errors, 0x0310 for lost links) or power the slave off, and run it again.

**Master messages** (newest first): what the master said about this slave while
`ecat` ran (the workbench or LinuxCNC), such as "Slave seems not to support
distributed clocks!", and while the idle master ran (reading the bus, SDOs, the
SII; marked "idle master:"). Then the **Event log**: what the `ecat` component
recorded while LinuxCNC ran ([event log](#event-log-and-report)), optionally
only for this slave and the master. Both are refreshed every 2 s while the page
is shown.

The **Long-term counters** card lists what the component monitors about the
chosen slave in the run chosen in the event log, and the master's rows last: the
DC clock's largest difference to the reference clock, each error counter of the
ports in use and of the chip, the watchdogs and `0x1C32:0B`/`:0C`, the cycles
whose working counter was not complete, and the frames lost.

- Each row shows a dash until the first 10 minutes have passed (or the run
  stopped), then its total (0, or the growth in red).
- *Additional info* says when it grew (each time it began to grow after a quiet
  minute: the first, the last and how many times), and for the DC clock when it
  was over 1 us.
- Under the table, the DC clock's largest difference in each 10 minutes as a
  curve (the dashed line is 1 us).
- It needs no *Examine*: the component records it while LinuxCNC or the
  workbench runs ([long-term monitoring](#the-component-in-linuxcnc)).
- A run of an ecat older than 0.37 does not say what it monitors: only the
  counters that grew are listed.

When the master or the event log reports an error or a warning while another tab
is shown, the *Diagnose* tab gets a dot: red for an error, amber for warnings
only. Its tooltip says how many and gives the first of them.

Opening the tab clears the dot, puts the *Event log* card at the top and shows
what is new in bold (until you leave the tab). What comes with a stop is no
news: see [the event log](#the-event-log).

The idle master (`ec_master`, started with `ethercat-uspace start`) logs to the
system journal, not to the event log. While the window is open it follows the
journal of each idle master that runs (one `journalctl` for each, up to level
info) and keeps those messages until it closes.

`ec_master` runs as root:

- a user in the group `systemd-journal` (or `adm`) reads its entries directly;
- otherwise the window uses `sudo -n journalctl` when sudo needs no password, as
  it does to start the master;
- without either, the page says so. Run `sudo usermod -aG systemd-journal $USER`
  and log in again to make them visible.

A slave that stopped short of OP with the master's error flag but no AL status
code is shown as "The master stopped bringing the slave up": the master gave up
configuring it (a DC setting the slave cannot take, an SDO it refuses), or the
slave refused and the master's acknowledgement cleared its code. The master's
messages say which.

For a running machine the page opens with a short flow: *Save report...* (a file
to attach when you ask for help), then *Watch LinuxCNC*. *Save capture...*,
beside *Save report...* at the top, records the whole bus for a developer who
does not have the device ([A capture of the bus](#a-capture-of-the-bus)). At the
bottom, **Symptoms** lists what is seen in LinuxCNC, what it usually comes from
and what to do.

### LinuxCNC

![LinuxCNC](images/gui-hal.png)

Without an INI file the page shows the EtherCAT part as it is so far, on its
own: **Machine INI file** on top (what is written where, *Open the INI file...*,
*Make a configuration to try...*, which adds a LinuxCNC part with AXIS, and
where a new machine comes from), then *EtherCAT pins* with every pin, a joint
per CSP drive in bus order (as *Make a configuration to try...* would make them:
`joint 0, in bus order`), and on *Write into LinuxCNC* both HAL files as *Export
HAL files...* gives them. Joints, Still to connect and the HAL check come with
the INI file. Nothing of this is put into the configuration until a machine is
chosen.

While a LinuxCNC runs, the card **LinuxCNC that runs** comes first: *Watch
LinuxCNC* starts watching it (its pins in a slave's Run, the synchronisation in
the master's Run), *Stop watching* ends it.

Writing the configuration into a LinuxCNC machine ([writing into
LinuxCNC](#writing-the-configuration-into-linuxcnc)). One column, top to bottom
in the order of the work, and a bar under it that stays in view: what is left
before writing (or *Ready to write ...*), *What is written ↓* to the Write into
LinuxCNC card, *Show all changes...* and *Write to <folder>*. The long tables
(From lcec, EtherCAT pins, Parameters) have a **Filter** box in their head; From
lcec can show *Only those without a new pin* and Parameters *Only those with a
value*.

*Write to <folder>* writes the configuration into the INI file and ecat's two
HAL files, and changes the machine's own files where needed (the HAL files'
lines that stand in for hardware, the INI file's HALFILEs and SCALEs). The
button at the top right is the same Write while a machine is chosen; there is no
Save beside it.

- Without a machine, *Save as* writes an INI file of the bus alone, which is
  then the file in use (the Start tab's card *Configuration* names it).
- *Save as* onto an existing machine's INI file chooses that machine and is
  *Write*. When the INI file has a configuration already, the window says first
  that this one replaces it, and how many joints this one has.
- When the INI file's folder is behind what Write would put there now, the top
  strip shows **LinuxCNC: not written** (its tooltip names the files); a click
  brings you here.

- **Joints**: choose the INI file, then the drive for each joint. The card
  always shows the INI file in use; its button *INI file...* chooses another one
  or reads the same one again (also *File > Open the INI file...*). *Take over
  from the HAL files* reads what your HAL files already use;
- **From lcec** (only for a configuration that uses lcec): every pin of lcec
  your HAL files use, with the EtherCAT pin that takes its place, and the
  settings lcec wrote at start (see [from an lcec
  configuration](#from-an-lcec-configuration));
- **Common LinuxCNC pins**: the LinuxCNC pins a machine usually connects to its
  hardware (E-stop, home switches, probe, spindle, plasmac's torch and sensors
  ...: a list in EtherCAT Setup, those of it your HAL files use, the E-stop
  input and the home switch of each joint that homes to one), with what drives
  or reads each now (connected, the simulation, nothing), and a choice of the
  slaves' pins of the right type for each.
  - Pins of your own logic are not listed (see [what is still
    simulated](#from-a-simulated-configuration)).
  - Select a row to read what the LinuxCNC pin does (for example
    `plasmac.breakaway`), with links to the pin's section and to the whole page
    (QtPlasmaC, motion, halui ...) in LinuxCNC's documentation on linuxcnc.org.
    The text comes from LinuxCNC's documentation and is kept in
    `ecatsetup/pindocs.py`; nothing is fetched, the links open in your browser.
    Pins of your own components have no text.
  - The *Invert* box of a row makes the connected slave pin the opposite of its
    bit (a bit pin or one bit of a bit field), for a normally closed switch such
    as an E-stop. It is the same setting as the *Invert* column of Process data,
    so every net the pin is in gets it;
- **EtherCAT pins**: every pin the configuration gives, and a column with what
  each is connected to: a joint (*joint 0 (Joints card)*), LinuxCNC pins, the
  machine's HAL files, an open net of a drive in PP or PV ([drives in PP or
  PV](#drives-in-pp-or-pv)) or nothing.
  - Shown in the simple view too, where it is only read; the connections are
    typed in the advanced view.
  - A CiA 402 drive's pins are rows one by one, as its mode gives them
    (`pp-target` ... in PP), and so are an encoder channel's (`pos`, `velocity`,
    `counts`, `index-enable` ...) and the slave's own (`slave-online` ...).
  - The pins that only tell the state (`stat-*`, `drv-*`, `opmode-*`, the
    slave's) show with *Status pins* ticked, or when the filter finds them.
  - A pin both sides read and write (a handshake such as `index-enable`) is
    connected to such a pin (`spindle.0.index-enable`, `joint.N.index-enable`)
    and written with `<=>`. Of a simulated spindle encoder on the same net only
    the simulation's pins give way, never your own logic;
- **HAL check**: your HAL files against the configuration;
- **Write into LinuxCNC**, last: what will be written (`ecatsetup-load.hal`,
  `ecatsetup.hal`, the INI changes, the HAL lines that will be commented out
  with `#ecatsetup: `), *Show all changes...* and *Write* on the left, the
  selected file's new text on the right.
  - Work on a copy of the configuration first.
  - A checkbox runs the HAL check each time LinuxCNC starts.
  - A configuration inside LinuxCNC's own files (the source tree of a
    run-in-place build, or the installed sample configurations) is flagged with
    a warning, and *Write* asks again before it writes there: copy the folder to
    `~/linuxcnc/configs` first.
  - A run-in-place LinuxCNC runs a sample configuration where it is and does not
    offer to copy it; start it with `debug_pickconfig=1 linuxcnc` to be asked.

![HAL check, file contents and Write into LinuxCNC](images/gui-hal-apply.png)

### Real-time


How evenly the computer's real-time threads run, and changing one thing at a
time to make it better: see [Real-time timing](#real-time-timing).

### Help

The documents you are reading, in the window: this one, [Getting
started](getting-started.md) and the [reference](reference.md).

![The Help tab after F1 on a slave's page](images/gui-help.png)

- **F1** opens the section for what you work with: on the slave page the kind of
  slave (a CiA 402 drive, an encoder channel, ...), elsewhere the page. A **?**
  at the top right of a card opens the section for that card. **F1** again,
  **Esc** or *← Back to ...* returns to the page and card you were on.
- Clicking the *Help* tab shows the section you read last. The line *Here* names
  the section for what you work with now; it changes the text only when you
  click it.
- *Contents* shows or hides the headings; the search field lists the sections
  that have all its words, those with a word in the heading first. Links between
  sections open in the tab, **Alt+Left** goes back to the section before; links
  to web pages open in the browser.
- The text follows the window's light or dark look, and screenshots are made no
  wider than the text.

The documents are installed with the program (`ecatsetup/docs`), so the help
needs no network.

## Bringing up a new slave

Getting a slave to work with the master: its process data, its clock and
synchronisation, and its settings. EtherCAT Setup proposes all of it from what
it can read; this section is about seeing what the proposal rests on, checking
it on the bus, and keeping what you chose.

### Bringing a drive up

For a CiA 402 drive the slave's page starts with the card *Bringing it up*.
Choose the goal: first *To OP and moving*, then *Homing and switches*.

For the goal there is one row per thing the drive needs, each with a button to
the card where it is filled in, and marked:

- ✓ known and right;
- ! missing: you can fill it in now;
- ? shows only when tried, on the workbench;
- ✗ to put right.

The workbench tells the card what it sees of every drive, not only the one it
shows.

To OP and moving:

| Row | Known from |
|---|---|
| ESI file | A file for this device and revision gives the PDO choice and the DC modes (*Choose ESI files...*). |
| Process data | The check of the PDOs against what the profile needs. |
| Settings | Shown when the file lacks a setting the drive's mode needs, such as PP's software position limits `0x607D:01` and `:02`: the PDOs can be right and the file still refused. *Add needed* on the Settings card adds the drive's present values (check them). |
| Mode | Set every cycle (0x6060 mapped), once at start (0x6060:00), or only seen (0x6061). |
| Sync | DC with SYNC0, and the shortest period measured on this device; your servo period against it. |
| Velocity limit | In PP or PV: the drive's maximum velocity (0x607F) is a setting, or the drive has no such object. Missing until it is: *Add needed* on the Settings card adds the drive's present value. |
| Reaches OP | Seen on the workbench; if not, Diagnose has the AL status code and what it means. |
| Enables | "Operation enabled" seen when you hold Enable on the Move card. A fault shows its code (0x603F; read once by SDO when the drive's PDOs lack it, as the ECT60's do) in words: the standard's name, and the sentence of the device's notes that names the code. A drive that stays in "Switch on disabled" is usually held by its hardware (STO, an enable input, the power stage), not by the configuration. |
| Follows | Seen when you jog it on the Move card. A fault after "Operation enabled" (such as a following error in a fast jog) makes this row red, with the code in words, until the drive is reset and has moved again. |
| Start position | Whether the drive keeps its position counter over a restart of the bus: seen over two runs of the workbench with the drive's power on (move it in the first). Information only: either way works, since LinuxCNC takes the position as it is and the profile holds it while the drive enables (see [Zero at start](#zero-at-start)). |

Homing and switches:

| Row | Known from |
|---|---|
| Homing by the drive | Homing (hm) among the drive's modes (*Operation and synchronization*). |
| Methods | The drive (0x60E3); else every method may be tried (the manual, and the notes on the device, list them). |
| Method | The one chosen on the homing card; a number the standard leaves to the drive (36, 37, negatives) shows when it homes: what it does is in the manual and the notes on the device. |
| Settings it needs | For a method of the drive's own: the manual and the notes on the device say which (such as the ECT60's torque limits for torque homing); add them under Settings. |
| Switches | For a method that needs switches: OK once it homes (homing found the switch). Before that, the Switches card on the Workbench shows whether the drive sees each one; which input is which, and its polarity, the drive's manual says (set under Settings). |
| Index pulse | For a method that needs it: shows when it homes. |
| Homes | Home (hold) on the Move card. |
| Follows after homing | The Move card's check after a homing; a drive that does not follow needs *Enable the drive again after homing*. |

What the workbench saw is kept only while the window is open: the card is worked
out again each time from the configuration, the bus, the notes on the device and
that. Nothing on it is written anywhere; what you choose, you choose on the
cards it leads to. The line under the title says how far it is.

### Where the proposal comes from

The top card of a slave's page on the *Bus* tab has a mark for each of the SII,
the CoE dictionary and the ESI file: ✓ (used), ! (missing or not matching) or –
(not used), with *Choose ESI files...* beside them while no ESI file matches. A
mark's tooltip says what the source gave, and lists every source below:

| Source | What it gives |
|---|---|
| The slave's EEPROM (SII) | Identity, PDOs, sync managers; always read. |
| The master | The PDO assignment the master read from the slave (over CoE, 0x1C12/0x1C13): the process data only when neither the SII nor an ESI file describes any PDO (some slaves of own making). |
| The CoE dictionary | The names and types of settings, the drive's supported modes. Without it names come from the SII. |
| An ESI file | Predefined PDO sets (the *PDO assignment* box offers them), DC modes, units and value names of settings. The line says which file matched and whether it is for the slave's revision; a file for another revision is used, with a warning to check what it gave. |
| Process data, DC, profile | Which of the above each came from. |
| A device file | When one matches the device ([device files](#device-files)). |

An entry typed as a bit array (`BITARR8`, as a LAN9252 in Digital I/O mode gives
in its ESI) or not typed at all (an SII made without types) is proposed as
`BOOL` or the unsigned type of its length (8, 16, 32 or 64 bits), with a note:
ecat's files have no bit-array type.

### ESI files

For now you provide the ESI file: the vendor's XML, from its web site or the
device's CD. It is not required, but it makes the work much easier. Without one
EtherCAT Setup works from the slave's own data (its SII and CoE dictionary), and
says what is missing: on *Where the configuration comes from*, and on the
*Process data* card, whose PDO boxes then have nothing to offer. What the ESI
file gives:

| | Without the ESI file |
|---|---|
| The PDOs to choose from, each with what it gives (*Output PDO*, *Input PDO*) | Only the slave's own mapping, which is not advised |
| The vendor's PDO sets (*PDO assignment*), such as an EL5101's "Standard 32 Bit (MDP 511)" | The PDOs the slave starts with |
| The DC modes with their names, SYNC1 cycles and shifts | What the SII says, if anything; else *DC mode with user settings*, typed by hand |
| Names, units, ranges and value names of settings | What the slave's dictionary has (often less; none without SDO information) |
| The commands the device needs at start (InitCmds) | None proposed |
| Longer state change and SDO timeouts, a modular device's slots and modules | The master's defaults; modules as the slave maps them now |

*Choose ESI files...* (or `--esi FOLDER` on the command line) reads every XML
file in a folder. A folder chosen in the window is remembered, in
`~/.config/ecatsetup/settings.yaml` (or `$ECATSETUP_SETTINGS`), and read again
at the next start; a folder that no longer exists is skipped.

What is read from the files is kept in `~/.cache/ecatsetup/esi-cache.pickle` (or
`$ECATSETUP_ESI_CACHE`; empty for none) and used again while a file has the same
size and time. Beckhoff's whole set (1.2 GB of XML) takes about a minute to read
the first time, and a second after that; the window says so while it reads.
Removing the file only makes the next start slower.

### A spindle encoder (EL5101)

How to get a terminal with an incremental encoder input (an EL5101, or another
that follows ETG.5001 MDP 511) to be LinuxCNC's spindle encoder, for threading
and other spindle-synchronised moves. The encoder function of the component does
the work; the steps are to give EtherCAT Setup what it needs to propose it, and
to connect two pins. Status: the encoder function has run an EL5101 (see
[encoder channels](#encoder-channels)); connecting the spindle pins from the
window is built and unit-tested, and has not been tried at a machine yet.

1. **Give it the ESI files.** *Add ESI files...* (Bus tab, or the slave's
   *Choose ESI files...*) and choose the folder with Beckhoff's XML files
   (`Beckhoff EL5xxx.xml` for an EL5101); the folder is remembered.

   Without them the slave has only the process data it starts with, which for an
   EL5101 is the *legacy* layout (`0x7000:01`, `:02`, `0x6000:01` to `:03`:
   Ctrl, Value, Status, Value, Latch). The encoder function does not handle it,
   and the proposal says so in its notes.
2. **Read the bus again** (*Read the bus*, or *Propose again from the bus...* on
   the slave). The slave's top card shows *✓ ESI*.
   - The proposal now uses the ESI file's default assignment, *Standard 16 Bit
     (MDP 511)*, and finds the channel: the notes say *encoder enc: channel
     0x6010 ...*, and the counter and latch entries are marked *profile* under
     Process data.
   - For a 32-bit counter choose *Standard 32 Bit (MDP 511)* under *PDO
     assignment* (the slave is proposed again with it); the count is extended to
     64 bits either way.
   - The DC settings and the way the terminal reaches OP come from the ESI file
     too: if the slave does not reach OP, the workbench names what it did not
     accept.
3. **Set the scale.** The encoder's `pos` is in units of the scale, so that one
   turn of the spindle is 1.0.
   - On *LinuxCNC*, the [*Parameters*](#parameters) card has
     `<slave>.enc.pos-scale`: type the counts per revolution (a quadrature
     encoder gives four counts per line: 4096 for a 1024-line encoder).
   - It is written into `ecatsetup.hal`.
4. **Connect the two pins.** On *LinuxCNC*, *Common LinuxCNC pins* lists
   `spindle.0.revs` and `spindle.0.index-enable`, simulated while the
   configuration still has LinuxCNC's spindle simulation (`spindle_sim.hal`).
   - Choose `<slave>.enc.pos` for `spindle.0.revs` (the spindle position in
     revolutions).
   - Choose `<slave>.enc.index-enable` for `spindle.0.index-enable` (a handshake
     pin both sides drive, so it is connected with `<=>`).

   Writing replaces the simulated encoder on those nets; the rest of the
   simulation (the speed command) stays until you take it out.
5. **Check it by hand.** In the workbench (`halrun`, no LinuxCNC) turn the
   spindle by hand: `enc.pos` counts one per turn in the direction you expect
   (if it is backwards, make `pos-scale` negative), and `index-enable` clears at
   the index pulse, where `pos` returns to 0. Only then run the machine.

See [EtherCAT pins](#ethercat-pins) for the connection pins in general, and
[encoder channels](#encoder-channels) for every pin of the channel (`velocity`,
`counts`, `reset`, the external latch).

### A Modbus VFD on a serial terminal (EL6021)

How to talk Modbus RTU to a VFD (or another Modbus device) over RS485 through a
Beckhoff EL6021 on the EtherCAT bus, with LinuxCNC's `mb2hal`, instead of a
USB-RS485 adapter. The terminal's channel becomes a serial port on the computer,
`/dev/ttyECAT4` for instance, and `mb2hal` uses it as it would use
`/dev/ttyUSB0`. The same goes for the EL6001 (RS232) and the two-channel EL6002
and EL6022.

Status: built from Beckhoff's manual and ESI files; tried with `mb2hal` over a
real wire against a slave of our own made to behave as an EL6021 (2400 to 115200
baud, in `halrun`), not on a real terminal yet (see [serial
channels](#serial-channels)).

What you need from the VFD's manual: its Modbus address (slave id), baud rate,
parity and stop bits, and the registers for run/stop, the speed command and what
you want to read back.

1. **Wire it.** For two-wire RS485, the EL6021's transmit and receive lines are
   connected to one another, as in Beckhoff's manual (EL600x, EL602x,
   "Connection for RS485 transfer"), and to the VFD's A/B (or D+/D-). The EL602x
   has no termination resistors of its own: put 120 Ω at the two ends of the
   line.
2. **Give it the ESI files** (*Add ESI files...*, the folder with `Beckhoff
   EL6xxx.xml`) and **read the bus**. The proposal finds the channel:
   - the notes say *serial port: PDOs 0x1604/0x1A04, 22 data bytes; a serial
     port on the computer ...*;
   - under Process data the entries are *handled by the serial channel port*;
   - the slave gets the port `/dev/ttyECAT<position>` (an EL6022: `-1` and
     `-2`).
3. **Set the port on the *Serial ports* card** of the slave's page:
   - *Baud rate* and *Frame*: the VFD's (Modbus RTU is often 19200 8E1, many
     VFDs ship with 9600 8N1). Parity and data bits are used as set here,
     whatever `mb2hal` asks for: the port cannot pass them on.
   - *RS485 (half duplex)*: tick it for two-wire RS485. Without it the terminal
     also receives what it sends itself, and `mb2hal` reads its own request back
     instead of the VFD's answer. (The check list, and `--check`, add a note for
     an EL6021 or EL6022 channel without it: ignore it for RS422.)
   - *Send continuous*: tick it above 38400 baud, so that a request longer than
     22 bytes goes out without a pause (which would break it); harmless below.
   - *Port*: change the path if you like; it must not be the path of a real
     port.

   Save, and write into LinuxCNC (*Apply*), as for any slave.
4. **Write mb2hal's file.** Copy the lines under the card (*Copy the mb2hal
   lines*) into the first transaction of an mb2hal INI file in your
   configuration folder, and add the transactions for your VFD (registers and
   function codes from its manual; LinuxCNC's `mb2hal_HOWTO.ini`, in its
   documentation, explains each key):

   ```ini
   [MB2HAL_INIT]
   TOTAL_TRANSACTIONS=2
   [TRANSACTION_00]
   LINK_TYPE=serial
   SERIAL_PORT=/dev/ttyECAT4
   SERIAL_BAUD=19200
   SERIAL_BITS=8
   SERIAL_PARITY=even
   SERIAL_STOP=1
   MB_SLAVE_ID=1
   MB_TX_CODE=fnct_06_write_single_register
   FIRST_ELEMENT=8193
   NELEMENTS=1
   HAL_TX_NAME=vfd-cmd
   [TRANSACTION_01]
   MB_TX_CODE=fnct_03_read_holding_registers
   FIRST_ELEMENT=12288
   NELEMENTS=2
   HAL_TX_NAME=vfd-status
   ```

   (The register numbers are an example; take yours from the VFD's manual.)
   Start it from a HAL file of your own (`ecat`, which makes the port, is loaded
   first, by `ecatsetup-load.hal`): `loadusr -W mb2hal config=mb2hal.ini`, and
   connect its pins (`mb2hal.vfd-cmd...`) to the spindle as for a USB adapter.
   The [HAL check](#checking-the-hal-files) warns if `SERIAL_BITS` or
   `SERIAL_PARITY` differ from the frame on the card.
5. **Check it.** With LinuxCNC running (or the workbench, which loads `ecat` and
   so makes the port), these pins tell where it stops:

   | Pin | If |
   |---|---|
   | `<slave>.port.state` | 3 when the channel is ready; 0: no process data (the bus) |
   | `<slave>.port.port-open` | true while `mb2hal` has the port open |
   | `<slave>.port.tx-bytes` | counts up: requests go to the terminal |
   | `<slave>.port.rx-bytes` | counts up: answers come back. Stays at 0: wiring, A/B swapped, the VFD's address, baud rate or parity, termination |
   | `<slave>.port.parity-errors`, `framing-errors` | count up: the frame or baud rate differs from the VFD's |
   | `<slave>.port.baud` | the rate the terminal has: `mb2hal`'s `SERIAL_BAUD` |
   | `<slave>.port.settings-error` | true: the terminal did not take a rate `mb2hal` asked for |
   | `<slave>.port.burst-timeouts` | counts up with *Send continuous*: the terminal did not confirm; untick it and tell us |

   `mb2hal`'s own `mb2hal.<transaction>.num_errors` counts requests that got no
   valid answer. When `rx-bytes` grows about as fast as `tx-bytes` with half
   duplex off, the terminal hears itself: tick *RS485 (half duplex)*.

If you have a serial terminal, [a capture of the bus](#a-capture-of-the-bus)
while `mb2hal` talks to the VFD helps to make the channel right for everyone (it
has not met a real terminal yet).

### A device's web page over EoE

How to reach the built-in web page (or another network service) of a drive, an
I/O module or a gateway through the EtherCAT cable, with no second cable to it:
Ethernet over EtherCAT (EoE). The slave gets an IP address, the computer a
network device of its own for that slave, and a browser on the computer opens
`http://<the slave's address>/` while LinuxCNC runs.

Status: tried on one slave of our own (an EaserCAT 3000 with a small web
server), in halrun and in LinuxCNC with the machine moving
([design.md](design.md#eoe)); not on a bought device. The reference is
[eoe](reference.md#eoe).

What you need: a slave that speaks EoE (its manual says so, and the slave's page
in the window then has the *Network settings for EoE* card), and the master package 1.4 or
later.

1. **Read the bus** and open the slave's page. No *Network settings for EoE* card: the
   slave's SII does not list EoE, and it has none (or needs another firmware or
   setting to have it: its manual).
2. **Tick *Give the slave an IP address*.** The card fills in a subnet that
   nothing else uses: the slave `192.168.10.2/24`, the computer `192.168.10.1`.
   Keep them unless the device insists on an address of its own (some have a
   fixed one, or take it only from their own settings: then give the card that
   address and prefix, and the computer another address in the same subnet).
   - The subnet must not be one the computer already is in (your ordinary
     network, often `192.168.1.x` or `192.168.0.x`): the card warns.
   - *Gateway*, *DNS server*, *Host name* and *MAC address* can stay empty for a
     web page.
3. **Write** into LinuxCNC as for any slave.
4. **Start LinuxCNC** (or the workbench, which loads `ecat` too). When the bus
   is in OP, try it from a terminal on the same computer (the card names both):

   ```
   ping 192.168.10.2
   ```

   and then the browser: `http://192.168.10.2/`. Use `http://`, not `https://`,
   and no proxy for that address.

**Several slaves.** Each EoE slave has its own card, its own network device on
the computer (`eoe0s<position>`) and must have its own subnet: `192.168.10.x`
for the first, `192.168.11.x` for the next. The card proposes the next free one;
two slaves in one subnet are an error in the check, since the computer would
reach only one of them. (Two EoE slaves on one bus have not been tried.)

**Speed.** About 0.5 Mbit/s each way for a slave at a 1 ms servo period (one
mailbox of data per cycle): fine for a settings page, slow for a firmware file.
It does not disturb the servo cycle: the traffic rides in the cyclic frames, and
the servo thread's jitter was unchanged in the tests.

**When LinuxCNC is not running** the address is gone: the network device is made
anew whenever the bus is taken over or scanned, and only `ecat` knows the file.
With the master started but nothing loaded, set it by hand (`sudo ip addr add
192.168.10.1/24 dev eoe0s4; sudo ip link set eoe0s4 up`), or use the workbench.

**From another computer.** Nothing is routed: only the computer on the bus
reaches the slave. The simple way from elsewhere is an SSH tunnel, `ssh -L
8080:192.168.10.2:80 <the LinuxCNC computer>`, then `http://localhost:8080/`. A
bridge to your network would put the machine's bus on it: do not.

If it does not work:

| What you see | Look at |
|---|---|
| no *Network settings for EoE* card | the slave has no EoE (step 1) |
| `ping`: "Network is unreachable", or `ip addr show eoe0s4` has no address | LinuxCNC or the workbench is not running, or the *computer's address* field is empty |
| `ping`: no answer, the device has the address | the slave needs its *MAC address* field, the slave did not take the address (*Diagnose* tab, "Master messages": a set-IP error), has a fixed address of its own, or the subnet is also the computer's ordinary network (`ip route`) |
| `ping` answers, the browser does not | `http://` and port (the device's manual), a proxy setting in the browser |

### Distributed clocks

What a slave can do with distributed clocks (DC) comes from four sources, shown
under the Sync choice on the slave's page:

| Source | What it says |
|---|---|
| The slave's EtherCAT chip (as `ethercat slaves -v` reports it) | "DC clock, 64 bit" (or 32): it has a system time and can take SYNC0, which does not say the device uses it. "Delay measurement only" or "no DC": it cannot take SYNC0 at all. |
| The ESI file of the slave's revision | Its operation modes (`Dc/OpMode`): free run, and DC modes with the AssignActivate they need (an EL5101: DC 0x0320, DCIN 0x0320). No `Dc` element: no DC mode. |
| The slave's SII (EEPROM), category DC | The same modes, from the slave itself; a missing category is a weaker "no". Without an ESI file of the slave's revision these are the ones offered. |
| CoE `0x1C32`/`0x1C33` (slaves with CoE) | `:04` the synchronisation types supported (free run, SM synchronous, DC), `:05` the minimum cycle time. A value above 100 ms is not believed (an ECT60 says 3.9 s). |

The Sync choice offers *Free run (no DC)*, each DC mode of the slave (with its
AssignActivate and SYNC0 factor), and *DC mode with user settings*: any
AssignActivate, typed in the field beside it. Nothing is forbidden. With the bus
read, the page, the check list and `ecatsetup --check FILE` (with a master
running) warn:

- the slave is the DC reference clock (the first used slave with DC on, after
  ETG.1020; `--check` names it, with or without the bus), but its chip has no DC
  system time: the bus has no reference clock ([dc](reference.md#dc));
- DC is on, but the chip has no DC clock: the slave will not reach OP with DC
  (an EL2008: the master says "Slave seems not to support distributed clocks!"
  and "Failed to set DC cycle times", and the slave stays in PREOP with no AL
  status code);
- DC is on, but the slave describes no DC mode (an EL1008: its chip has DC, it
  reaches OP and does not use SYNC0);
- the AssignActivate is not one of the slave's DC modes;
- DC is on, but CoE `0x1C3x:04` lists no DC mode;
- DC is off, but the slave lists only DC modes (it may refuse OP, AL 0x0027);
- the servo period is shorter than the slave's minimum cycle time;
- (a note) the SII and the ESI file differ in their DC modes.

Without the bus nothing is said: the file alone does not tell what the slave can
do.

Tried on turner's bus (2026-11-14): EK1100, EL1008 and EL2008 have no DC mode in
SII or ESI, the EL2008's chip only measures delays; the EL5101's SII, ESI and
CoE agree (DC 0x0320, minimum cycle 66 us); the ECT60's SII has DC 0x0300 and
free run. With DC 0x0300 on the EL1008 and EL2008, `--check` warned for both,
the EL2008 stayed in PREOP and the EL1008 went to OP, as described above.

### Synchronisation, in the master's Run

![The Synchronisation card during a 250 us run](images/gui-sync.png)

While the workbench runs, or LinuxCNC is watched, the *Synchronisation* card in
the master's *Run* shows, from the master's pins (`ecat.0.*`):
- whether all slaves are in OP;
- distributed clocks: how many slaves use them, and whether the master's DC sync
  check failed for one (`dc-sync-failed`);
- which clock is the master (the Master page's "Who sets the time" says it in
  words: the slaves follow the servo thread, or the servo thread follows the
  reference clock); with `servo-thread-follows-ref-clock`, whether the servo
  thread is locked to the reference clock (`dc-phased`, `pll-err`);
- where SYNC0 is (`shift-time`) and the turn-around (`turnaround-cycles`): 2 is
  what drive profiles count on; with `sync0-shift-ns: auto` it says so while it
  still measures (2 s after all OP), and warns at 3 or more;
- how much the moment the frame is sent varies (`send-offset`, the last 50
  samples): more than a quarter of the period points at the servo thread's
  latency;
- the servo thread's `pll-err` as a spread over the last 50 samples, not only
  the last value;
- the **room for two cycles**: the period less the two margins
  (`auto-shift-margin` and `auto-shift-input-margin`) less the spread of the
  frames' send time. When it is under a tenth of the period, a late frame can
  put SYNC0 in the three-cycle position (what happened at 125 us on the plasma
  cutter, with the old fixed margins of 50 us);
- **where the network card's interrupts are**, against the CPU that is isolated
  for real time (`isolcpus=`): on the other CPUs the arrival of a frame waits
  behind the GUI and other work (*Network card's interrupts* on the *Master*
  page pins them);
- what was **measured on the kinds of drive** that run with SYNC0 here at this
  servo period (below).

*Remember this period for the drives...* keeps what the run shows. It asks
first.

- With all slaves that use SYNC0 in OP for a minute or more and the turn-around
  at two cycles (the text beside the button says for how long it has run well),
  it records that the period works for each kind of drive.
- When a drive is not in OP with an AL status that is about the SYNC0 cycle
  (0x0030, 0x0035, 0x0036, 0x0037), it records that it refused the period. The
  master acknowledges the slave's error and so clears the slave's own code; the
  code the master kept, `ethercat slaves -v` "Last AL status code", is used
  then.
- Any other reason is not kept.

The results go to your own file, `~/.config/ecatsetup/measured/sync0.yaml`, are
added to the ones that come with the program (`ecatsetup/measured/sync0.yaml`:
the ECT60, 100 to 250 us, 2026-11-16), and are shown on the slave's page. Only
periods that were tried count: "refused at 100 us" and "ok at 125 us" say
nothing about 110 us.

A slave without DC has no SYNC0 to place; the card then says only whether the
slaves are in OP.

What the rows mean for how short a servo period can be, and what was measured on
one machine, is in [Servo period and
performance](#servo-period-and-performance).

### Keeping what you chose

*Save as device file...* in the window *Notes and device data* (*Device notes*
in the slave's top card, then *Notes...*) saves the slave's pin names, scales
and settings as a device file of your own, for the device's vendor and product
(any revision).

- Every later proposal for the same device starts from them: *Read the bus* for
  a slave not yet in the configuration, *Propose again from the bus...* and
  *Make a configuration to try...*; the proposal's notes name the file.
- A slave already configured is not changed (*Update the file from the bus*
  leaves pins and settings alone).
- On another computer the file is used once it is copied to the same folder
  there ([device files](#device-files)).

## Troubleshooting a slave

A slave that does not work, in five questions, each answered by something in
EtherCAT Setup. None of it changes the slave, except the workbench in point 4,
which is a deliberate act:

1. **Is it there, and is it the one the file expects?** The bus list, and the
   line under it that compares the bus with the configuration.
2. **Why is it not in OP?** *Examine* on the *Diagnose* tab (or `ecatsetup
   --diagnose`): the slave's AL state and status code in plain words, and the
   master's own messages about it.
3. **Is the cable or the connector at fault, or the slave's own processor?** The
   port error counters, watched while you look, the lost links, which point at
   the cable between two slaves, and the PDI watchdog and errors, which say
   whether the processor behind the EtherCAT chip still runs.
4. **Does it do what it should in OP?** The workbench: inputs live, outputs set
   by hand, SDOs read, a drive's CiA 402 state chain, and the synchronisation
   card.
5. **What happened while LinuxCNC ran, and who can help?** The event log, *Watch
   LinuxCNC*, the symptoms list, and a report, or a capture of the bus for a
   developer who does not have the device.

The steps below go through them in order. Stop at the first one that explains
the fault.

**A device whose SII is not standard.** The SII in the slave's EEPROM says which
sync manager each PDO belongs to, and 0xFF for one that is not assigned. Some
devices write 0 there for their optional PDOs (a Lichuan LC10E: 0x1701-0x1705
and 0x1B01-0x1B04), which puts them on SM0, the mailbox.

The master would take them into the process data, and the drive stays in SAFEOP
with "Synchronization error" (0x001A) or "Sync manager watchdog" (0x001B). ecat
leaves the mailbox's sync managers without PDOs for such a device:

- the proposal's notes say "the SII assigns PDOs ... to SM0, the mailbox (not
  standard ...)";
- the event log has an INFO line for it at every start;
- *Examine* (a slave's *Diagnose*), `--diagnose` and Save report say it too,
  from the SII alone (no run of ecat needed): a line under the slave's steps.

A device that keeps to the standard is not touched. Its ESI file can be right
all the same (the LC10E's has no `Sm` on those PDOs, as it should): the fault is
only in the EEPROM image made from it.

### Step 1: the slave on the bus

1. A master must run. With LinuxCNC stopped, EtherCAT Setup offers to start one
   ([starting the master](#starting-the-master)); with LinuxCNC running, it
   reads through LinuxCNC's master.
2. Look at the bus list on the *Bus* tab. A slave that is missing, and every
   slave after it, has no power, or the cable before it is broken: check the
   power and the cable at the last slave that is listed.
3. The line under the list says whether the bus matches the configuration: the
   same devices at the same positions. A slave added, moved or replaced is named
   there; *Update the file from the bus* brings the file in line and says what
   changed.

   LinuxCNC's start check says the same in its log when `ecat` loads ([The
   component in LinuxCNC](#the-component-in-linuxcnc)).

### Step 2: why it is not in OP

1. On the *Diagnose* tab, choose the slave and press *Examine again* (or
   *Examine all*; on the command line `ecatsetup --diagnose`, which asks for no
   SDOs of slaves without CoE). It reads, and changes nothing.
2. Read the AL state and status code. The page gives the code's meaning and what
   usually lies behind it. The common ones:

   | Code | Usually | What to do |
   |---|---|---|
   | 0x0017, 0x001D, 0x001E, 0x0024, 0x0025 | The process data mapping is not accepted. | Choose another PDO set (*PDO assignment*, with the ESI file), or, as a last resort, the slave's own (not advised: it can change at a power-off). If LinuxCNC does not use the slave at all, untick *Used by LinuxCNC* on its page: the slave is then left alone. A slave of the file that does not reach OP stops every drive (the working counter is incomplete), a slave that is not used does not. |
   | 0x0026, 0x0043 | A setting (start-up SDO) was refused, or does not fit the others. | Read the master's messages for the object; check it in the Settings card (*Read present values*), take it out and try again. |
   | 0x0027, 0x0028, 0x002C, 0x002D, 0x0030, 0x0035, 0x0036 | Distributed clocks: needed, wrong, or not possible at this period (0x0036, "DC Sync0 Cycle Time": the slave does not take the servo period as its SYNC0 cycle; the Rtelligent ECT60 refuses 100 us and takes 125 us and up: use a longer period). | [Distributed clocks](#distributed-clocks): the Sync choice and its warnings; [Servo period and performance](#servo-period-and-performance). |
   | 0x001B | Sync manager watchdog: the process data stopped for longer than the slave's watchdog time (normally 100 ms). | LinuxCNC or the workbench stopped, or the servo thread missed cycles: see the event log. If it comes while nothing was missed, check the slave's watchdog registers (below the table). |
   | 0x001F | Invalid watchdog configuration: the slave does not accept its watchdog registers. | Check them (below the table). |
   | 0x0020, 0x0060, 0x0011 | The slave needs a power cycle, reset itself, or follows an earlier error. | Power the slave off and on; restart the master. |

   **The slave's watchdog registers.** Each slave's EtherCAT chip has a process
   data watchdog: 0x0400 (divider, the time base) and 0x0420 (intervals of that
   base). After power-on they are normally 2498 (100 us) and 1000: 100 ms.

   ecat does not write them, so a slave keeps what it has. A slave whose
   EtherCAT chip is emulated in its firmware can start with other values or 0,
   and values that another master (or an lcec `<watchdog divider="..."
   intervals="..."/>`) wrote stay until the slave is powered off. Read them with
   the master started (`-p` is the slave's position):

   ```
   ethercat-uspace reg_read -p 3 -t uint16 0x0400    # divider, normally 2498
   ethercat-uspace reg_read -p 3 -t uint16 0x0420    # intervals, normally 1000
   ```

   ecat cannot set them yet. Until it can, write them by hand before LinuxCNC
   starts; they stay until the slave is powered off, so do it after each
   power-on:

   ```
   ethercat-uspace reg_write -p 3 -t uint16 0x0400 2498
   ethercat-uspace reg_write -p 3 -t uint16 0x0420 1000    # 2000 for 200 ms
   ```

   A longer time only hides missed cycles: if the event log shows them, [Servo
   period and performance](#servo-period-and-performance) is the place to look.

3. "The master stopped bringing the slave up" (the master's error flag, no
   status code) means the master gave up while configuring it. The **Master
   messages** under it say why, for example "Slave seems not to support
   distributed clocks!" or an SDO abort for a setting.
4. Check the file: the check list on the *Bus* tab, or `ecatsetup --check
   <machine>.ini` with a master running, also warns about DC settings the slave
   cannot take.

### Step 3: cable and connectors

1. *Examine* watches the error counters of each port for 2 s (`--seconds` for
   longer). Counters that grow while you watch point at the cable or connector
   on that port: move the cable, look at the plug, try another cable.
2. Lost links are counted per port since power-on; the diagnosis names the cable
   between two slaves that was disconnected or lost power. A cable pulled on
   purpose counts too.
3. A counter at 255 cannot grow any more. The page says so; power the slave off
   and on, and examine it again.
4. Faults that come and go show in the event log as a slave going offline, the
   working counter incomplete, or a link down, with the time.
5. **PDI status.** The EtherCAT chip (the ESC) answers the master by itself; the
   processor behind it (its firmware) talks to the chip over the PDI (SPI or a
   parallel bus). A slave whose firmware hangs or crashed still answers, shows
   its last AL state and no cable error, but no longer takes or gives process
   data, or answers mailbox requests (SDOs time out).

   The card *PDI status* tells, since power-on and while watched:
   - the PDI not running (0x0110 bit 0: the EEPROM or its PDI settings, or
     firmware that never started);
   - the PDI watchdog expired (0x0110 bit 1: the firmware stopped; only when the
     slave has the watchdog on, 0x0410);
   - how often it expired (0x0443) and how many errors the PDI had (0x030D);
   - in OP also the process data watchdog (0x0442: the outputs did not come in
     time).

   Counts since power-on include restarts and firmware updates; counts that grow
   while watched are the fault.

### Step 4: in OP, on the workbench

1. Stop LinuxCNC. In a slave's *Run* (Bus tab), *Start the workbench* runs the
   configuration in `halrun` and takes the slaves to OP ([the
   workbench](#the-workbench)).
2. **Inputs**: change the signal (a switch, a sensor) and watch the pin.
   **Outputs**: set one, and see the device react. Make sure nothing wired to
   the outputs can do harm.
3. **SDO**: read objects the slave's manual names (status, error codes, measured
   values). *Write* refuses commands, process data and a drive's CiA 402
   objects.
4. A drive: the **CiA 402 state chain** shows its state and status word, and
   what is missing to reach "Operation enabled". Moving it needs the user at the
   machine ([moving a drive](#moving-a-drive)).
5. **Synchronisation**: all slaves in OP, DC in use, whether the master's DC
   sync check failed, the turn-around (2 cycles is the aim), and how much the
   frame's send time varies.

   The slave's own view, where it has the ETG.1020 objects 0x1C32 (outputs) and
   0x1C33 (inputs), is on the *Diagnose* tab after *Examine*:
   - its sync mode and cycle;
   - the time its own work takes (`:06`) and the shortest cycle it states
     (`:05`);
   - while watched, the cycles without new process data (`:0B`, the frame came
     after the slave's cycle started), the cycles too short for it (`:0C`) and
     its sync error (`:20`).

   Only the entries the slave lists are read. Some report values they cannot
   mean (the Rtelligent ECT60: a shortest cycle of 3.9 s while it runs at 1 ms);
   a value above 100 ms is left out.
6. A slave that works on the workbench but not in LinuxCNC: compare the HAL
   files with the configuration (the *HAL check* card on the *HAL & LinuxCNC*
   tab, or `ecatsetup --check-hal machine.ini`).

### Step 5: while LinuxCNC runs, and asking for help

1. Faults that only come in LinuxCNC: the **event log** on the *Diagnose* tab
   (*Only this slave and the master*) shows what the component recorded, kept
   after LinuxCNC stops, with the run before. `scripts/ecat-events-follow`
   follows it live in a terminal.
2. *Watch LinuxCNC* shows the pins of a running LinuxCNC; repeat what went wrong
   and see which value changes first.
3. **Symptoms**, at the bottom of the *Diagnose* tab, lists what is seen in
   LinuxCNC, what it usually comes from and where to look.
4. To ask for help: *Save report...* ([the report](#the-report)) and a few words
   on what you saw. For a device the developer does not have, add *Save
   capture...* ([a capture of the bus](#a-capture-of-the-bus)), preferably taken
   while the workbench runs, so that it holds the frames of the bus in OP.
5. What you found and chose for a device (pin names, settings, a PDO set): keep
   it as a device file ([keeping what you chose](#keeping-what-you-chose)), so
   that the next slave of the same kind starts from it.

### "The kernel EtherCAT master is loaded and uses ..."

This message comes only when the kernel EtherCAT master (IgH's
`ethercat.service`, `/dev/EtherCAT0`) has the network card `ecat` uses: its
configuration (`/etc/ethercat.conf`) names that card, its MAC address, or any
card (`ff:ff:ff:ff:ff:ff`), or cannot be read. Two masters on one card take each
other's frames, so `ecat` does not start in LinuxCNC, the workbench does not
start, and starting the master from the window stops the kernel master first
(shown, never done unseen). When frames are lost while it is loaded, the event
log's *What this means* names it as the likely cause; the report says so under
*EtherCAT masters*.

Stop it, and keep it from starting with the computer:

```
sudo systemctl stop ethercat
sudo systemctl disable ethercat
```

If `ec_*` modules stay loaded, restart the computer. A kernel master that has
another network card is left alone and not mentioned; to keep both, give each
its own card (`MASTER0_DEVICE` in `/etc/ethercat.conf`, the *Master* page's
network interface for `ecat`). "Starts with the computer and takes ..." means it
is not running now but will take the card at the next start: `sudo systemctl
disable ethercat`.

## The workbench

EtherCAT Setup's workbench runs the configuration being edited, saved or not, in
`halrun` with the `ecat` component and a servo thread, without LinuxCNC. It is
the same code that runs the machine.

Before starting it, stop LinuxCNC. The idle master (`ethercat-uspace start`)
hands the bus over to the workbench by itself and does not come back when the
workbench stops.

The workbench does not start when the master's network interface is missing,
does not exist on this computer, or is set to `xdp-native` on a driver that
cannot do it (such as `r8169`): the Master page says why. If the component does
not load, the workbench stops at once with the end of the `halrun` log. A test's
files (`ethercat.ini`, `test.hal`, `halrun.log`) are in a folder
`/tmp/ecatsetup-test-*`, kept until the next test starts, which removes the
earlier ones.

One test runs at a time, also with several EtherCAT Setup windows open: editing
in several windows is fine, but a second window that starts a test is told which
process runs one already. The lock (`~/.local/state/ecatsetup/test.lock`) goes
with the process, so a crashed window does not keep it.

### I/O

Each slave's inputs show live; the outputs of I/O slaves can be set. Pins set
while the workbench runs go back to 0 before it stops.

- SDOs can be read and written from the same page whenever a master runs;
  objects in the process data and a drive's CiA 402 objects are refused by
  *Write*.
- *Run command...* writes an object that does something when written (such as
  `0x2010` on the ECT60) once, with the value typed. It asks first, showing what
  the notes on the device say of it (else: check the manual), and is refused
  while a CiA 402 drive is in "Operation enabled" (read from its statusword).

#### Watching SDOs

*Watch* on the SDO card puts the object typed into a list under it, read again
about once a second from whatever master runs (the workbench or the idle
master). Nothing is written.

- Each row shows the slave, the object, its name, the value (in hex with the
  card's *Hex* box) and which bits are on.
- A value that changed is marked for a moment, so that you can press a switch
  and see which bit it is.
- It is for what the process data does not carry: a drive's physical inputs
  (most drives give them in `0x60FD` from bit 16), a maker's own status object,
  a setting you are trying.
- An object the slave does not answer shows a dash, with the slave's answer in
  its tooltip.
- *Remove* takes a row out.
- The list is read only while the Workbench is shown, at most 16 objects, and is
  kept until the window closes.

When the workbench stops, every drive is disabled, the outputs go to zero, and
the slaves are taken to PREOP while process data still flows (`ecat.take-down`;
the component's stop guard would do it too), so that they stop without an error.

### Moving a drive

A CiA 402 drive can be moved in small steps: in CSP and PP by jogging, in PV by
running it while a button is held, and a drive with `hm` in its `modes` can home
by its own method (see [PP, PV and homing](#pp-pv-and-homing)). Safety comes in
layers, so that no single one has to be perfect:

1. **Nothing moves without a deliberate act.** The drive is enabled only while a
   button is held, with the mouse or the space bar, one at a time: *Hold to
   enable* enables it without moving it; *Jog −* and *Jog +* enable it by
   themselves and move one step. Releasing the button disables the drive; so
   does the window losing focus.
2. **Heartbeat.** Every drive's `watchdog-ms` is set to 500 ms in the test's HAL
   file, and the window counts the `watchdog` pin up every 100 ms. If the window
   hangs or dies, the servo thread shuts the drive down by itself
   (`fault-reason` 5).
3. **Limits in the drive.** *Write limits to the drive* reads the drive's own
   values and writes, where the drive has the objects, software position limits
   `0x607D` at ± the travel around the position at that moment (and in PP and PV
   its maximum profile velocity).
   - Its following-error window and its torque limit (`0x6072`) are not touched,
     as they will not be in LinuxCNC.
   - A drive homing by torque that limits it with `0x6072` therefore homes as it
     will in LinuxCNC.

   The drive's own values are kept in
   `~/.local/state/ecatsetup/drive-limits.json` before each limit is written,
   and written back by *Done* or when the workbench stops; if the program dies
   in between, it offers to write them back at its next start, once a master
   answers (after the offer to start one), and only the values that differ from
   the drive's own. While another window runs a test, the values in that file
   are its own: no other window offers to write them back.
4. **Limits in HAL.** The drive's `pos-cmd` comes from a `limit3` with the
   test's velocity, acceleration and travel, in the servo thread. Until the
   drive is in "Operation enabled", the `limit3` follows `pos-fb`, so enabling
   never makes a jump; a jog moves its target by one step, never past the
   travel.
5. **A following-error check of the workbench's own** (CSP): the profile shuts
   the drive down when |`pos-cmd` − `pos-fb`| is larger than *Stop at following
   error* (`ferror-max`, `fault-reason` 13), in the servo thread, as LinuxCNC's
   FERROR does in the machine.
   - It is a coarse check that the drive follows at all (a wrong sign of the
     scale, a drive that does not move); the FERROR for LinuxCNC comes from the
     Response card.
   - The *Fault reason* tile then names the limit and the field.
   - When you let go of the jog button the reason goes back to 0, and the tile
     keeps it as *Last stop* until another stop comes or the test ends.

Defaults: 5 mm/s, 50 mm/s², ± 20 mm, stop at a following error of 2 mm. The
scale (counts per mm) starts as the joint's (`[JOINT_n]SCALE`) when the drive is
connected to a joint, else as the configuration's HAL files set it (`setp
<drive>.pos-scale ...`). The field is the Move card's own: a number typed there
is used for the test only and changes nothing in the configuration.

What the ECT60 has: `0x607D` and `0x2022` (its following-error window), no
`0x6080`, `0x6072` or `0x6065`. It ignores `0x607D` in CSP (tried: it moved 4.6
mm past a limit of 1 mm, without an error or a status bit), so the workbench
writes nothing to it in CSP: its travel and velocity are limited in HAL, and its
following error by the workbench's own check.

#### PP, PV and homing

In PP and PV the drive plans the motion itself; there is no `limit3` in front of
it. The layers 1 to 3 are the same, and instead of layer 4:

- **Mode** (shown for a drive with PP or PV ticked under *Can also switch to*):
  the mode to move it in, above the card's other fields. Changed with the limits
  written, the drive's own values are put back and the limits written again for
  the new mode.
  - A CSP drive can so be jogged in PP or run in PV without changing its process
    data. The workbench sets `opmode-cmd` while the drive is disabled (the
    profile switches at once, and enables it only once it reports the mode),
    writes that mode's limits, and sets `opmode-cmd` back to 0 at *Done*.
  - CSP is offered only as the drive's own *Mode of operation*.

- A drive that stands outside the travel when it is to be enabled (moved by hand
  since *Prepare*) is not enabled: *Prepare* it again, which puts the travel and
  the drive's own limits around where it stands. A jog never moves against its
  direction (at the travel's edge it stays).
- **PP** (*Jog −*, *Jog +*): each step is a move to the drive's present position
  ± the step, never past the travel around the start.
  - `pp-velocity` is the workbench's maximum velocity, and the maximum profile
    velocity `0x607F` is written to the drive where it has it.
  - The drive ramps with its own acceleration (`0x6083`, `0x6084`).
  - The move starts once the drive is in "Operation enabled" (the profile
    ignores `pp-start` before that); releasing the button stops it.
  - The profile velocity is `pp-velocity` if `0x6081` is in the process data,
    else `0x6081` is written to the drive with the other limits.
- **PV** (*Run −*, *Run +*): the drive runs at the workbench's maximum velocity
  while the button is held, and ramps down with its own deceleration when it is
  released. There is no travel limit in PV: keep the button short, or use PV for
  what turns (a spindle, a conveyor). `0x607F` is written where the drive has
  it.
- **Homing** (*Home (hold)*, for a drive with `modes: [..., hm]`): the drive
  homes by the method and speeds in its settings (`0x6098`, `0x6099`, `0x609A`);
  the card shows *in progress*, *homed* or *error*.
  - Releasing the button stops the homing.
  - Try the method first with the drive away from its end stops.
  - When the drive reports the homing attained (`stat-homed`), the window
    disables the drive by itself, so the axis does not go on pressing against
    its stop. The Home button turns green ("✓ Homed: position is 0") until the
    next homing; on an error it turns red.

The scale (counts per mm) is also used as `velo-scale`: the drive's velocity
units are taken as counts per second, the CiA 402 default. For a drive with
other velocity units, the mm/s shown are off by that factor; check with a short
run first.

Tried on the plasma cutter (2026-11-10, ECT60 drives): see [PP, PV and homing at
the machine](#pp-pv-and-homing-at-the-machine).

**Set the scale first.** The *Scale* field starts at 1 count per mm unless the
configuration's HAL files have the drive's `pos-scale`; with 1, a 1 mm step is 1
count and nothing seems to move. The window asks before it writes limits with a
scale of 1.

**Homing may move the axis.** The window reads the drive's homing method
(`0x6098`) when the limits are written, and says what it does. Only method 35
(the current position) leaves the axis where it is; any other drives it to a
limit switch, an index pulse or a stop, and *Home (hold)* is greyed until *The
homing may move the axis*, above it, is ticked. The ECT60s were found on method
17 (negative limit switch): without a switch the axis drives into its end stop.

#### Switches

For a drive with `0x60FD` (Digital inputs) in its process data, the *Switches*
card shows, live during the workbench, what the drive sees of its switches as
the standard has them: the home switch, the negative and the positive limit
switch (`0x60FD` bits 2, 0 and 1, the same on every CiA 402 drive), as a box
each that is grey when off and green when on. It says which switches the homing
method chosen needs. Nothing moves: the drive is not enabled.

When bits of `0x60FD` are named as bit pins (*Bit pins* on *Process data*), the
card follows them instead: a box per named bit, with the pin's name, whichever
bit it is.

- A drive that has its switches on other bits than the standard's (the Lichuan
  CL3-E57H has them on bits 16, 17 and 18) is shown right once those bits are
  named.
- A bit without a pin has no box.
- The boxes show the bits as the drive sees them, also for a pin that is
  inverted for LinuxCNC.

A box changes colour (green) while the drive sees that switch pressed: press the
home switch and the *Home switch* box lights up, let go and it turns grey again.

If it stays grey, or it is lit while the switch is free, the drive's own input
settings decide, and they are the maker's: which input is the home switch (its
function) and how it is read (its polarity). The drive's manual says where,
under digital inputs; set them under Settings. A switch read the other way round
can also be put right by wiring its other contact (normally closed instead of
open, or the other way).

To see the inputs themselves (bits 16 and up of `0x60FD` on most drives: IN1,
IN2 ... as the manual numbers them), look at the pin's value (the *All pins*
card, or a slave's Run while LinuxCNC is watched), or watch an object on the SDO
card (see [Watching SDOs](#watching-sdos)): it lists which bits are on and marks
a change. Without `0x60FD` in the process data the card says so, with a button
that watches it on the SDO card instead.

On the drive's page, for a homing method that needs switches, the homing card
names the switch, its bit in `0x60FD`, and sends you to the manual for which
input it is.

Tried on the plasma cutter's X by hand (2026-11-24): `digital-inputs` 196608
released and 1245188 pressed, that is IN5 (bit 20) and the home switch (bit 2).
Until 2026-11-27 the card had a test of its own and the window could keep how a
drive's inputs are set up; the machine test showed that a layer of its own over
the drive's settings was harder to follow than the settings themselves, and it
was taken out.

#### The plot

While a drive can move, the *Move* card plots the last 10 seconds, one strip
each with its own scale: the position (from where the workbench started), the
following error (CSP: the command less the feedback) and the velocity (PP and
PV: the position and the velocity). It is drawn from the pins, every 200 ms.

#### Tuning a servo drive, step by step

In CSP LinuxCNC sends a position every cycle and the drive does the rest: its
command filter, its position and velocity loops, its feedforward. There is no
PID in LinuxCNC to tune. What LinuxCNC sees is the following error, `pos-cmd` -
`pos-fb`, and `FERROR` must allow for it.

Tuning here means finding what that error is made of and making the parts that
are not the bus small, one change at a time, with a measurement before and
after. The *Response* card in a drive's *Run* does the measuring and comparing;
the details of each line are in [Measuring a drive's
response](#measuring-a-drives-response) below.

![The Response card after two measurements: without and with feedforward](images/gui-response.png)

*The Response card after two measurements of a simulated drive (an EaserCAT 3000
acting as a CiA 402 drive, 1000 counts/mm, 40 mm at 100 mm/s): first without
feedforward (25 ms behind: the grey line), then with the feedforward line the
first measurement gave. The comparison comes first.*

**Before you start**

- The machine is free to move the workbench's distance both ways, someone is at
  it with the emergency stop within reach, and the drive is a `cia402` slave in
  CSP. The drive moves only while *Measure (hold)* is held.
- Start the workbench (a drive's *Run*), choose the drive on the *Move* card,
  give its scale (counts per mm), travel and the following error to stop at, and
  press *Write limits to the drive*. The Response card appears.
- Record what the drive can tell: its own following error `0x60F4` and its
  torque `0x6077`. When the drive has them but they are not in the process data,
  *Add them to the process data*, save, and start the workbench again. Without
  `0x60F4` the card cannot tell a command filter from a slow loop; without
  `0x6077` it says nothing about torque.

**1. Measure the drive as it is**

- Distance, velocity and acceleration: near the joint's `MAX_VELOCITY` and
  `MAX_ACCELERATION`, and a distance long enough for some constant speed (the
  card says when it was too short). Two strokes back and forth.
- Hold *Measure (hold)* until it says *Done*. Measure with the real load on the
  axis: inertia and friction are part of the result.

**2. Read what it points at**

The first lines say where most of the error comes from. What to do:

| The card says | It comes from | What to try |
|---|---|---|
| the drive follows within the bus's delay | the bus only (two cycles) | nothing; set `FERROR` (step 5) |
| the drive's target is behind `pos-cmd` by more than the bus | a command filter or smoothing in the drive | make it small: LinuxCNC's path is smooth already (ECT60: `0x2009`) |
| the drive's position loop lags *n* ms (an effective gain of *k* /s) | the position loop without (enough) velocity feedforward | velocity feedforward in the drive, a higher position gain, or [feedforward from LinuxCNC](#feedforward-from-linuxcnc) |
| part of the error follows the acceleration | inertia not made up for | torque feedforward or the inertia ratio in the drive, or torque feedforward from LinuxCNC |
| overshoot at the stops, a long settling | a gain too high, or a resonance | a lower gain, a notch filter |
| an offset that stays at standstill | no integral, or friction | the position loop's integral |

**3. Try one setting at a time**

- *Look for settings in the drive* lists the settings that may be the cause,
  what the measurement points at first, with their present values (by name from
  its own dictionary, those the notes on the device name first, with what the
  notes say). Nothing is written.
- Choose one, give a new value and press *Try it*: the drive's own value is kept
  first, and the new one goes to its RAM while it is disabled.
- Measure again with the same move. The result starts with what changed and how
  much the lag, the error and the stops moved.
- *Keep as setting* when it helped: the value goes into the slave's Settings in
  the configuration, which ecat writes at every start (save the file). *Undo*
  puts the drive's own value back. ecat does not ask the drive to store anything
  in its EEPROM, but some drives store every SDO write by themselves (the
  StepperOnline A6-EC does: its notes say how to stop it); what is still being
  tried is put back when the workbench stops.

##### Feedforward from LinuxCNC

A drive with `0x60B1` (velocity offset) and `0x60B2` (torque offset) can take
its feedforward from LinuxCNC: the profile works them out from `pos-cmd` every
cycle ([feedforward in CSP](#feedforward-in-csp)). It removes the position
loop's lag without touching the drive's gains.

- The objects must be in the drive's outputs (the proposal maps them when the
  drive's PDOs have them), and the drive must be told to use them: a vendor
  setting, such as StepperOnline A6's C01.13 = 5 and C01.16 = 5. Add that
  setting to the slave's Settings, and turn the drive's own feedforward off.
- The card then has a **Feedforward from LinuxCNC** row: *Velocity* (the share
  of the command's velocity, 1.0 for all of it), *Torque per acceleration* and
  *Limit* (the torque offset's, % of rated; 30 unless the configuration says
  otherwise). A field is greyed out when the drive lacks its object. The line
  under it says what the workbench runs with now, and what the configuration
  has.
- Measure without it first. With `0x6077` recorded, the measurement puts the
  torque per acceleration it found in the field (and the result shows it as *as
  feedforward from LinuxCNC*).
- Set *Velocity* to 1, press **Try on the workbench**, and measure again: the
  comparison names the change (*feedforward velocity 0 -> 1*). **Off** sets both
  to 0 on the workbench. A measurement with a large acceleration may need a
  higher *Limit*.
- **Keep in the configuration** keeps the values for the slave (only those the
  drive has objects for; both 0 removes them). Save; *Apply* (LinuxCNC tab) then
  writes `setp <drive>.velo-scale` with the joint's scale, which `0x60B1` needs
  (counts per second).

- Without the window, the same while a test or LinuxCNC runs: `halcmd setp
  <drive>.ff-velocity-gain 1.0`, `halcmd setp
  <drive>.ff-torque-per-accel 0.05`.

**4. Measure again until nothing is left to tune**

Until the card says the drive follows within the bus's delay, or the changes no
longer make a difference worth having. Compare at the same move every time.

**5. Into LinuxCNC**

- Save the configuration and *Apply* it (LinuxCNC tab), so that the kept
  settings and the feedforward are written at start.
- Set `FERROR` and `MIN_FERROR` from the card's last line: twice the error it
  predicts at the joint's `MAX_VELOCITY` and `MAX_ACCELERATION`, with the bus's
  delay counted. A `FERROR` far above it hides a fault; one below it stops the
  machine with "joint N following error" at speed.
- Run LinuxCNC at full speed and watch `joint.N.f-error` (halscope), or measure
  again on the workbench with the same move.

**Two examples**

- *A plasma cutter's ECT60 drives* (2026-11-16): the card said the drive's
  target was 15 ms more behind than the bus: a command filter.
  - *Look for settings* found `0x2009` "Filter Time" at 25600 us, its maximum.
  - Tried 6400, then 2000: the lag went from 17.3 to 4.6 ms and the error at 100
    mm/s from 1.65 to 0.49 mm. Kept as a setting.
  - Measured again at 300 mm/s, the card suggested `FERROR` 20 and `MIN_FERROR`
    0.2.
- *A drive with `0x60B1` / `0x60B2`* (the simulated drive in the picture): 26.53
  ms of lag, most of it the position loop (24.5 ms: an effective gain of 41 /s).
  With feedforward velocity 1.0 and the card's torque 0.05: 1.87 ms, the bus's
  two cycles; the peak error from 2.69 to 0.19 mm. In LinuxCNC (40 mm moves at
  100 mm/s) `joint.0.f-error` stayed below 0.09 mm; without it LinuxCNC stopped
  with "joint 0 following error".

#### Measuring a drive's response

The *Response* card (CSP drives, once *Write limits to the drive* is done) moves
the drive out and back with a chosen distance, velocity and acceleration, and
records every servo cycle. It says what LinuxCNC's following error is made of.
Nothing in the drive is changed: this is the first part of tuning, the
measuring.

- **Hold *Measure (hold)*** for the whole move (the card says about how long).
  The drive is enabled where it stands, waits 0.3 s, then moves out by the
  distance and back, *Back and forth* times, with the dwell at each end.
  - Releasing the button stops it at once; what was recorded is still shown,
    marked as ended early.
  - The Move card's safety holds: the heartbeat, the travel (the distance is cut
    to it), and the workbench's following-error check.
  - For a fast move, raise *Stop at following error* on the Move card first, or
    the drive is stopped: that is the check doing its work, not a fault of the
    measurement.
- **What is recorded**: LinuxCNC's `pos-cmd` and `pos-fb`, whether the drive is
  in "Operation enabled", and where the drive has them in its process data, its
  own following error (`0x60F4`) and torque (`0x6077`). If the drive has them in
  its dictionary but not in the process data, *Add them to the process data*
  adds them to the first input PDO (not to a PDO the ESI file marks as fixed);
  save, then stop and start the workbench. The workbench's HAL has a `sampler`
  channel per CSP drive, after the jog and before `ecat.write-all`; `halsampler`
  reads it while the measurement runs.
- **What it shows**: a plot of the whole move (command and position, the
  following error, LinuxCNC's and the drive's own, and the torque), with the
  previous measurement's following error in grey behind it, and these lines:
  - the peak following error, and its mean at constant speed each way;
  - **What it points at**, first: the largest part of the following error and
    the kind of setting in the drive that it comes from (a command filter, the
    position loop, velocity feedforward, torque feedforward or inertia, a gain
    too high), or that the drive follows within the bus's delay and there is
    nothing in it to tune;
  - the error as *T* × velocity + *K* × acceleration + *c*. *T* is a time, made
    of:
    - **the bus**: the cycles from `pos-cmd` to the drive and back to `pos-fb`,
      the turn-around (two with the automatic SYNC0 shift). It is not an error
      at the motor, and no setting removes it; `FERROR` has to allow for it;
    - **what the drive adds before its loop**: with `0x60F4` recorded, the
      drive's own target (`pos-fb` + `0x60F4`) is compared with `pos-cmd`. When
      it is further behind than the bus, the drive delays or smooths the
      command: a command filter. In CSP LinuxCNC's path is already smooth, so
      such a filter can mostly be small. (The ECT60's `0x2009` "Filter Time"
      stood at its maximum, 25.6 ms, on a plasma cutter: 15 of its 17 ms of
      lag.)
    - **the drive's position loop**: `0x60F4` per velocity, 1 / its effective
      position gain. A drive without velocity feedforward lags by velocity /
      position gain: 40 /s at 100 mm/s is 2.5 mm. In CSP there is no PID in
      LinuxCNC: the gains and feedforward are the drive's.
    - Without `0x60F4` the drive's two parts are given together;
  - at each stop, the overshoot and the time until the position stays within a
    band (3 counts, at least 0.002 mm);
  - the torque at constant speed (friction) and per acceleration, when `0x6077`
    is recorded, with the feedforward value for it. The torque is set against
    the motor's acceleration, from `pos-fb` (smoothed so that a count's step is
    at most 1 % of the acceleration measured), not the command's, which a drive
    that lags follows late;
  - how much of the workbench's following-error stop the error used;
  - after a second measurement, how the numbers moved and what changed in
    between: settings being tried in the drive, and LinuxCNC's feedforward
    (`setp <drive>.ff-velocity-gain` / `ff-torque-per-accel` on the workbench's
    halrun);
  - `FERROR` and `MIN_FERROR` for LinuxCNC: twice the error the result predicts
    at the joint's `MAX_VELOCITY` and `MAX_ACCELERATION` (from the INI file,
    when the drive is a joint: the configuration's Joints, or else the joint
    whose `motor-pos-cmd` the HAL files connect to the drive's `pos-cmd`), else
    at the workbench's own.
- **Look for settings in the drive** lists the drive's settings that may explain
  the result, what it points at first. Listing them writes nothing.
  - Those whose names in the drive's own dictionary suggest a filter, a gain,
    feedforward, inertia or a notch (input filters, the current loop, alarms and
    commands are left out), with their present values.
  - Among them those the notes on the device name come first, with what the
    notes say.
  - A value at the end of its range is marked.

  This is how a drive nobody has tuned here yet can be looked at without its
  manual; the measurement before and after decides, not the name.
- **Trying one**: choose a row, give a new value and press *Try it*.
  - The value is written to the drive's RAM, only while the drive is disabled
    and within the range where one is known.
  - The drive's own value is read first and kept in
    `~/.local/state/ecatsetup/tuning-trials.json` before anything is written,
    and a value the drive does not take is put back.
  - *Being tried* lists what is in the drive now.

  Then measure again with the same move: the result starts with what changed
  since the last measurement (*0x2009:00 25600 -> 2000*) and how the lag, the
  error at constant speed, the peak, the drive's parts and the stops moved, in
  per cent. Try one setting at a time.
- **Keep as setting** adds the value to the slave's Settings in the
  configuration (save the file), which ecat writes at every start; the drive
  keeps it in RAM meanwhile. ecat does not ask the drive to store it in its
  EEPROM; a drive that stores every SDO write by itself (the StepperOnline
  A6-EC) keeps it there too.
- **Undo** writes the drive's own value back. Values still being tried are
  written back when the workbench stops or the window closes, and offered back
  at the next start if the program ended without that.
- **Feedforward from LinuxCNC** (drives with `0x60B1` / `0x60B2` in their
  outputs): *Try on the workbench* sets the drive's `ff-velocity-gain`,
  `ff-torque-per-accel` and `ff-torque-max` on the workbench's HAL, *Off* sets
  the first two to 0, *Keep in the configuration* keeps them. A measurement with
  the torque recorded fills in the torque per acceleration while the workbench
  runs without it. See [Feedforward from LinuxCNC](#feedforward-from-linuxcnc).
- **Make the move long enough**: the drive's lag settles only after a few of its
  time constants at constant speed. The card says when constant speed lasted
  less than five times the lag; use a longer distance or a lower velocity then.
  A test near the joint's `MAX_VELOCITY` gives the best `FERROR`.
- **Tune with a program made for the drive**: for a drive that has a tuning
  program of its own, the card offers it. *Tune with DJR A6 Autotune...* for the
  StepperOnline A6-EC appears when [DJR A6
  Autotune](https://github.com/jayem1427/djr_a6_autotune) is installed:
  `djr_a6_autotune` on the PATH, as its `packaging/install.sh` puts it
  (`--window` for its own window), or in its own venv, `~/djr_a6_autotune-venv`.
  Without the program there is no button.
  - Such a program is its own EtherCAT master, so the workbench stops first and
    the program runs the bus until you close it. Without pywebview its page
    opens in the browser, and closing the page does not end it: *Start the
    workbench* then offers to end it, unless it is tuning or has an axis armed.
  - It starts with this drive as its one axis: the slave position, the
    workbench's scale and travel (either way from where the drive stands), the
    joint's `MAX_VELOCITY`, `MAX_ACCELERATION` and `FERROR` from the INI file
    (else the workbench's), and the servo period.
  - Tune there and close it; the idle master then starts again, and the
    workbench can measure the drive once more to see what the tuning did.
  - The program keeps what it tunes in the drive (its EEPROM), not in the
    configuration. Settings in the configuration of the objects it tunes (for
    the A6-EC `0x2000:05`-`07` and `0x2001`) are named before it starts, since
    ecat writes them at every start, over the tuned values.
  - The program is run as it is installed; nothing of it is changed.
  - Tried with a simulated A6-EC only (a test card), not yet with a real drive.
- **The samples** are kept in `~/.local/state/ecatsetup/responses/`
  (`<drive>-<date>-<time>.samples`, text with a header line); `ecatsetup
  --response FILE [--ini <machine>.ini]` shows the result again.

### Watching LinuxCNC

*Watch LinuxCNC* on the *LinuxCNC* tab (or in the File menu, or the master's
Run) shows the pins of the `ecat` component in a LinuxCNC that runs, live, on
*Run* (Bus tab). The machine is used from AXIS (or the GUI it has); the window
does not move anything, so that a change can be tried without stopping LinuxCNC,
changing and starting it again (decided 2026-12-14):

- an input of ecat (an output to a slave) that LinuxCNC's HAL does not connect
  can be set, as on the workbench; it goes back to 0 when the watching stops. A
  pin linked to a net is LinuxCNC's and is not set; a drive's pins and the
  master's are never set from here;
- the SDO card reads and writes through LinuxCNC's master (a written value stays
  until the slave restarts; Settings on the Bus tab writes it at every start);
- no drive limits are written, no drive is enabled, nothing is started or
  stopped, and *STOP* only ends the watching; the workbench is idle meanwhile.
  It reads through `halcmd`, as the same user as LinuxCNC.

The *Synchronisation* card works too, so a slave's sync and a drive's state can
be seen while the machine does its work. It stops by itself when LinuxCNC ends.

The configuration open in the window is used to name the slaves; open the one
LinuxCNC runs (`[ETHERCAT]CONFIG` in its INI file).

- With no file open, choosing the INI file (`--ini`, or *File > Open the INI
  file...*) opens that one by itself; a new configuration with changes is
  dropped only when you say so.
- If none of the open configuration's slaves has pins in LinuxCNC's HAL,
  watching does not start and says that LinuxCNC runs another configuration.
- Slaves that are missing are named above the page.

The *Diagnose* tab has a *Symptoms* guide: what is seen in LinuxCNC, what it
usually comes from, and where to look.

Tried against a running LinuxCNC (the plasma cutter's QtPlasmaC with ecat,
machine off, 2026-11-10):

- starting the watching takes 10 ms, a read of the ecat pins about 3 ms;
- the *Synchronisation* card and a drive's state, status word, live values and
  pins show and change live (the PLL error moves between reads);
- every attempt to set a pin is refused and the HAL had the same 1661 pins
  before and after;
- when LinuxCNC is closed the watching ends by itself.

Two findings, both fixed: the SDO card could still be used while watching (it
was turned off; since 2026-12-14 it works through LinuxCNC's master on purpose),
and a watching started from the Start tab showed no slave (the first one is
shown now). Start LinuxCNC from a login session or with `setsid`: started from a
tool shell without a controlling terminal, its `rtapi_app` exited at once.

#### PP, PV and homing at the machine

Tried on the plasma cutter's three ECT60 drives on 2026-11-10, with the user at
the machine (100 counts/mm on X and Y; the test configuration had the drives'
`0x607D` as settings). The ECT60 has no `0x607F`; since 2026-11-14 PP needs only
`0x607D:01` and `:02`, and `0x607F` where the drive has it. PP was tried again
from the window on X that day, steps of 1 and 5 mm, with the component of that
day:

- **PP** works on X, Y and Z, steps of 1 and 5 mm in both directions, after two
  findings, both in the profile ([cia402](#cia-402-drives)): the ECT60
  acknowledges a set-point sometimes without starting (target reached stays
  set), so the profile gives it again; and with control word bit 5 ("change set
  immediately") set it acknowledged and did not move at all (`pp-immediate`, off
  by default). The step starts about 50 ms after the drive is enabled, the time
  the drive needs to report target reached.
- **PV** works on X, Y and Z in both directions.
- **Homing, method 35** worked earlier (2026-11-09). **Torque homing** (method
  36, `0x2030`) was tried again with the drive test: X moves towards X− at about
  half the commanded speed (the drive needs 40 % of its rated torque for the
  friction), stops softly at the end stop with the torque at 70 to 80 %, and the
  drive never sets "homing attained", with detect limits of 50 % and 60 %,
  because the drive's speed loop had no integral gain (`0x2030:06` = 0). With
  `0x2030:06` = 100 and a larger `0x2022` it ends: the drive sets "homing
  attained" and zeroes the position at the stop, twice in a row
  ([cia402](#homing-by-the-drive)).
- **Homing to a switch** (2026-11-24, from a window started with no file and no
  ESI file, X only): a plain switch on IN5 of the 8-pole I/O connector (+24 V of
  a separate supply to its 24V pole, the switch from IN5 to that supply's 0 V;
  the ECT60's inputs take sinking signals only).
  - IN5 is HOME from the factory (`0x2007:05` = 3) and a normally open switch
    needed no change of `0x2008`.
  - `digital-inputs` (`0x60FD`) shows bit 20 (IN5) and bit 2 (HOME) when it is
    pressed; bits 16 and 17 are the encoder's A and B.
  - Methods 19, 21 and 22 home as the drive's manual draws them (fast and slow
    speed `0x6099:01`/`:02` of 3000 and 1000): 19 and 21 set the zero where the
    switch is released, 20 and 22 where it is pressed.
  - Afterwards the position was −4 counts (21) and +5 counts (20).
  - After method 20 the drive was seen to go back a little after stopping, as if
    to the home point after braking past it (not recorded).
- Z hangs in a spring suspension and moves when its drive is disabled: with the
  drive off, the axis can drift.
- Everything the test wrote to the drives was read back and restored.

### First test at the machine

Done on the plasma cutter's three axes (ECT60 drives in CSP) on 2026-11-09, with
the user at the machine, following the steps below; X (100 counts/mm) first:

- limits written (0x607D at ±20 mm, 0x2022 at 2 mm = 200 counts) and put back
  afterwards (−1/−1, 4000);
- *Hold to enable*: "Operation enabled", no motion;
- jog 0.1 mm and 1 mm, both directions, as expected;
- heartbeat: with the window stopped (`kill -STOP`) while enabled, the servo
  thread shut the drive down 0.38-0.44 s later (`fault-reason` 5, the last
  heartbeat up to 0.1 s before), and kept it down while `enable` stayed set;
- the workbench stopped cleanly: the slaves in PREOP, `0x603F` 0 on all three
  drives;
- `0x607D` set to ±1 mm by hand, with the HAL travel at ±20 mm: the ECT60
  followed the target to +4.6 mm without an error. It ignores `0x607D` in CSP;
  the workbench no longer writes it to an ECT60.
- Y (66.67 counts/mm) and Z (212.2 counts/mm, travel ±5 mm; Z holds when
  disabled) the same way: *Jog +* moves Y+ and Z+ (up), steps of 0.1, 1 and 5
  mm, no errors; all three drives' own values back afterwards, the slaves in
  PREOP, `0x603F` 0.
- When a drive is disabled, the stepper lets go of its holding torque and moves
  back 4-6 counts (0.06 mm on X); the next jog starts from there.

The steps:

1. E-stop within reach; the axis away from its ends.
2. Start the workbench, choose the drive (X first), check the scale, and *Write
   limits to the drive*. The banner lists what was written.
3. If the drive shows Fault, hold *Reset fault*.
4. Hold *Hold to enable* without jogging: the drive should reach "Operation
   enabled" and not move. Release: it goes back to "Switched on" or "Ready to
   switch on".
5. Step 0.1 mm, hold *Jog +* alone (it enables the drive by itself) until the
   step is done: the position should change by 0.1 mm. Then 1 mm, both
   directions.
6. Check the heartbeat: while holding *Hold to enable*, stop the window (for
   example `kill -STOP` of its process from a terminal). The drive should be
   disabled within half a second (`fault-reason` 5); then `kill -CONT` it again.
7. *Done* writes the drive's own limits back; check them with an SDO read of
   what the banner listed (`0x2022` on the ECT60).
8. The other axes the same way. Stopping the workbench takes the slaves to
   PREOP; `0x603F` should be 0 on every drive afterwards.


## Which LinuxCNC

The workbench runs `halrun`, and the HAL files' library (`LIB:` names) and
`.tcl` HALFILEs need LinuxCNC's `hallib` and Tcl. With a LinuxCNC installed as a
package these are found on the PATH.

With a run-in-place build, tell EtherCAT Setup the tree in one of these ways:

- `linuxcnc: /home/you/src/linuxcnc-2.10` in `~/.config/ecatsetup/settings.yaml`
  (the installer of the run-in-place archive writes it);
- `ECATSETUP_LINUXCNC=<tree>` in the environment;
- start it from a shell that has read the tree's `scripts/rip-environment`.

The EtherCAT Setup of the Debian package always uses the installed LinuxCNC,
the one its `ecat.so` is built for. Only `ECATSETUP_LINUXCNC` points it to a
run-in-place tree.

EtherCAT Setup then reads that file itself for the programs it starts. The
status bar of the window says which LinuxCNC it uses, with its version.

The version matters: LinuxCNC 2.9's integer pins have 32 bits, 2.10's 64. On 2.9
EtherCAT Setup proposes a `LINT`/`ULINT` entry as a `real` pin and `extend` only
for 16-bit counters (a 32-bit counter wraps as the pin does), and the check
refuses what the 2.9 component cannot do. The same configuration otherwise works
on both.

## Starting the master

Reading the bus needs a running master. When none answers (and LinuxCNC is not
running), EtherCAT Setup offers to start one:

- the window asks at start, and when you press *Start the master...* on the Bus
  card or in the menu of the label at the top right. When the workbench stops,
  the idle master (which does not come back by itself) is started again without
  a question if sudo needs no password here; untick *Start the idle master again
  after the workbench* in that menu to be asked instead (kept in
  `~/.config/ecatsetup/settings.yaml` as `master-after-workbench: false`). With
  `xdp-skb` or `xdp-native` and master package 1.3+git20261115 or later the
  master is back in under half a second: the XDP program stays on the network
  card, so the link does not restart (before, about 3 s; `sudo ip link set dev
  <if> xdp off` removes the program);
- the command line (`--propose`, `--diagnose`, `--update`) asks with `[y/N]`,
  but only on a terminal; in a script it prints the old hint.

The dialog shows the whole command, for example `sudo /usr/bin/ethercat-uspace
start -- -i enp2s0 -t xdp-native`, and nothing runs until you answer Yes.

- The interface and transport come from the *Master* page when it names an
  interface that exists here; otherwise the master's own `ethercat-uspace.conf`
  decides.
- When neither names one (no file yet, as for a first look at a bus, and no
  active `INTERFACE=` line in `ethercat-uspace.conf`), you are first asked which
  network card the slaves are on: the wired cards, those with a link first (the
  window lists them, the command line takes the first one on Enter).
- The box "Don't ask again this session" stops the offers; the button still
  works.

The fork's own tool does the same. When you run `ethercat-uspace slaves` (or any
command that needs a master) in a terminal and no master answers, it prints
`sudo /opt/linuxcnc-ethercat-uspace/bin/ethercat start`, asks `[y/N]`, starts
the master on Yes and runs your command again (needs linuxcnc-ethercat-uspace
1.2). It asks only with a terminal on both stdin and stderr, never as root,
never while LinuxCNC has the interface, and not when
`ETHERCAT_USPACE_NO_PROMPT=1` is set (ecatsetup sets it when it calls the tool).

A master that runs but does not fit is offered a restart: it has no link, sees
no slaves, or sits on another network card than the configuration's (found by
comparing the card's MAC address with the one the master reports).

- The dialog shows `ethercat-uspace stop` followed by the start command, and
  nothing runs until you answer Yes.
- A master that a program has activated (LinuxCNC) is never called stale: it is
  in use.
- The offer comes once per session.

The window never runs as root and never asks for a password: it runs `sudo -n`.
If sudo needs a password, the window tells you to run the command in a terminal;
the command line runs plain `sudo`, which asks by itself.

The code is in `ecatsetup/masterstart.py`.

### The kernel master's network driver

- Use IgH's native driver when available (`ec_igc`, `ec_igb`, etc.).
  For Realtek RTL8111/8168 cards, use `ec_r8169`.
- Otherwise use `ec_generic` together with the system's normal network driver.

Measured drivers: [With IgH's kernel master](#with-ighs-kernel-master).

### When IgH's kernel master does not answer

With the kernel master, EtherCAT Setup names the first thing that is wrong,
with the command that shows more. It changes nothing; how to set the master up
is [IgH's documentation](https://gitlab.com/etherlab.org/ethercat). The checks,
in order:

1. `ec_master` is not built for the running kernel (often after a kernel
   update): `dkms status`.
2. `ec_master` is not loaded: `ethercat.service` failed (its last log lines,
   read with `sudo -n`), was not started, or the userspace master has the card.
3. IgH older than 1.6 is loaded.
4. `/dev/EtherCAT0` is missing.
5. `MASTER0_DEVICE` is not set.
6. The master waits for its network card:
   - the card's own driver (`igc`) still has it, so `ec_igc` cannot take it;
   - the driver `DEVICE_MODULES` names (`ec_igc`) is not loaded;
   - no network card has the address in `MASTER0_DEVICE`.
7. The card has no link.
8. The master sees no slaves.

`/dev/EtherCAT0` not writable for your user is noted too: then settings cannot
be written from the window.

The checks run when the bus cannot be read, when *Start the master* fails, in
`ecatsetup --diagnose` and in the report (section "The kernel master's checks").
The code is in `ecatsetup/kernelcheck.py`.

## Writing the configuration into LinuxCNC

EtherCAT Setup writes the bus into a LinuxCNC configuration's INI file (its
section `[ETHERCAT]`), together with the HAL lines that load the `ecat`
component and connect the joints to their drives. In the window this is the
*LinuxCNC* page, *Write to <folder>*, which asks first and lists each file with
what is done to it (such as a `.tcl` HALFILE turned into `.hal`); on the command
line:

```
ecatsetup --apply <machine>.ini --ini <machine>.ini
```

(or `--apply` an INI file of the bus alone, or an old `ethercat.yaml`, into the
machine). EtherCAT Setup does not write `ethercat.yaml` since 1.0. `--apply` shows every change as a diff and asks before writing
(`--yes` writes without asking). Nothing is written while the configuration has
errors.

#### Writing while LinuxCNC runs

*Write* works while LinuxCNC runs with the configuration (watched or not; not
while the workbench runs), so that a switch or a value can be tried without
stopping LinuxCNC, changing and starting it again (decided 2026-12-14). The
files are written as always, and their changes are made in LinuxCNC's HAL too,
where they can be. The question before writing says how many; afterwards a
window lists what was made, what was not, and what waits for the next start:

- a connection added or moved (a home or limit switch, an output): `net` in the
  running HAL, and `unlinkp` for a pin taken off its net (also a line of the
  machine's own files that *Write* comments out);
- a value (`setp`), also one that comes from the INI file such as a joint's
  `[JOINT_n]SCALE` behind the drive's `pos-scale`;
- INI values LinuxCNC takes while it runs, through its `ini.*` pins: a joint's
  or axis's limits, velocity, acceleration, following error, `HOME`,
  `HOME_OFFSET`, `HOME_SEQUENCE`, `BACKLASH`, and `[TRAJ]`'s velocities and
  accelerations;
- **with the machine off only**: a scale, and the connections of the joints'
  motor pins and the drives' pins (the axis order). With the machine on, *Write*
  asks to switch it off in AXIS (F2) and *Retry*; *Ignore* leaves them for the
  next start. After such a change, home the axes again;
- **at the next start**: a component loaded or a function added (`loadrt`,
  `addf`), a `setp` removed (the value stays until then), other INI keys (such
  as `HOME_SEARCH_VEL`), and `[ETHERCAT]` itself, which ecat reads when it is
  loaded: a new slave, PDOs, settings. A bit pin's *Invert* is the exception: it
  changes at once while LinuxCNC is watched (its `<pin>-invert` parameter).

Nothing moves from the window: the changes are made in HAL, the machine is moved
in AXIS.

*Compare with the files*, on the card *LinuxCNC that runs*, says whether
LinuxCNC's running HAL has what ecat's two HAL files say: each pin on its net,
each `setp` value (with the INI file's values). A change made by hand with
`halcmd`, or one *Write* could not make while LinuxCNC ran, shows there; the
machine's own HAL files are not compared.

### A configuration with ethercat.yaml

Up to version 0.32 the bus was in a file of its own, `ethercat.yaml`, which the
INI file named (`[ETHERCAT]CONFIG`). Since 1.0 the ecat component does not read
it: LinuxCNC stops at `loadrt ecat` with "ethercat.yaml is no longer read".

- Open the machine's INI file in EtherCAT Setup.
- Choose *Move into <machine>.ini*. It shows every change first.
- Alternatively, run `ecatsetup --apply ethercat.yaml --ini <machine>.ini`.

The old file is kept as `ethercat.yaml.bak`. The bus goes into `[ETHERCAT]`,
the joints and connections into ecat's two HAL files. The move names the lines
of those HAL files that were changed by hand and that it cannot make again.

### What is written

In the folder of the INI file:

| File | |
|---|---|
| `ecatsetup-load.hal` | New. Loads the component: `loadrt ecat config=$(INI_FILE_NAME)` (the INI file, which LinuxCNC names), then sets the values of the configuration: the joints' scales from the INI file, the *Parameters* card's values and the settings' *HAL value* ([Settings set in HAL](#settings-set-in-hal)). They come before your HAL files, so that a line of yours that sets one comes later and applies. |
| `ecatsetup.hal` | New. Adds `ecat.read-all` first and `ecat.write-all` last to the servo thread, connects the joints to the drives and the inputs and outputs, and `ecat.0.ready` to `motion.enable` ([The bus and the machine](#the-bus-and-the-machine)). |
| `<machine>.ini` (or the file it `#INCLUDE`s that holds `[HAL]`) | The bus in `[ETHERCAT]`, last in the file ([the lines](reference.md#the-lines)); `HALFILE = ecatsetup-load.hal` before the other HAL files, `HALFILE = ecatsetup.hal` after them; each connected joint's `SCALE` in its `[JOINT_n]` section ([Joints](#joints)); `[EMCMOT]COMM_TIMEOUT` at least 3 s ([LinuxCNC's start and COMM_TIMEOUT](#linuxcncs-start-and-comm_timeout)). |
| your HAL files | Only what stands in for hardware is commented out: the simulation's lines and lcec's ([Your HAL files](#your-hal-files)). Everything else stays as you wrote it and applies. |

Every file that existed is kept as `.bak` first. `ecatsetup-load.hal` and
`ecatsetup.hal` are rewritten each time; change the joints in the program, not
in these files.

#### The bus and the machine

`ecat.0.ready` is true while every slave of the configuration is in OP and the
process data comes back valid. `ecatsetup.hal` connects it to `motion.enable`.

- When a slave drops out (a cable pulled, a terminal without power, a slave
  leaving OP) or the process data stops, the machine goes off and the GUI shows
  the cause in one line, such as `ecat: ecat.0: slave io not responding`.
- Until the bus is in OP after the start, the machine cannot be switched on
  ("enable input is false").
- When the bus is back the machine is switched on again as usual; LinuxCNC is
  not restarted.

A drive's own fault does not count here: it reaches LinuxCNC as the joint's
amplifier fault, as before. To leave the connection out, clear *Machine off when
the bus is not ready* on the *LinuxCNC* tab; when the machine's HAL files
already put `motion.enable` on a net, that line applies and the connection is
not made (the plan says so). The lines and the pin:
[reference.md](reference.md#master).

#### LinuxCNC's start and COMM_TIMEOUT

LinuxCNC starts its task before it reads the HAL files, and task's first command
to motion waits only `[EMCMOT]COMM_TIMEOUT` (1 s when not set) for an answer;
motion answers once the servo thread runs, after the last HAL file. ecat's load
scans the bus first (about 0.75 s with four slaves, more with a larger bus, or
when the idle master has to be stopped first), so 1 s leaves almost nothing.

Too short, LinuxCNC prints `USRMOT: ERROR: command 33 timeout` and `emcTrajInit
failed` at the start and runs without its trajectory settings: close it and
start it again. Write therefore sets `COMM_TIMEOUT` to 3 s when it is shorter or
not set (a longer one stays), and says so in the plan.

An INI file that `#INCLUDE`s the rest, as QtPlasmaC's do, is read the way
LinuxCNC reads it: the included file in place of the line (only in the main
file, relative to its folder, `~` and `$VARIABLES` expanded), and only the first
section of each name.

- The HALFILE lines go into the file that holds the first `[HAL]` section, so
  often the included `.inc` file.
- `[ETHERCAT]` goes at the end of that file (moved there if it was elsewhere: it
  is long and seldom changed by hand).
- Do not choose the `<name>.ini.expanded` file: LinuxCNC writes it from the INI
  file at every start, so it is out of date until then and loses what is written
  into it. The program offers the INI file it comes from, and refuses to write
  into it.

There are two files because the component must be loaded before your HAL files,
so that the slaves' pins exist for them, but its functions can only be added
once the servo thread exists, which `motmod` creates in your first HAL file.

### HAL files without a LinuxCNC configuration

*Export HAL files...* on the same card writes ecat's side of the machine into a
folder of your choice, without an INI file or the machine's HAL files: to see
what a configuration gives in HAL, to put it into a configuration by hand, or to
show it to someone. Without an INI file chosen, the card shows the two files it
would write, with a joint per CSP drive in bus order where the configuration has
none. On the command line:

```
ecatsetup --export-hal <machine>.ini <folder>
```

| File | |
|---|---|
| `ecatsetup-load.hal`, `ecatsetup.hal` | The two files as *Write* gives them in a configuration where nothing of your own connects the slaves' pins: the joints to `joint.<n>.*` on nets `j<n>-pos-cmd` and so on (*Write* uses the axis letter where the INI file gives one), the inputs and outputs as connected in the window, each with its net; a pin connected to nothing is left out. |
| `ecatsetup-ini.txt` | What the INI file needs: the bus as `[ETHERCAT]` lines, the two `HALFILE` lines and where they go, each joint's `[JOINT_n]SCALE` with the window's value, `[EMCMOT]HOMEMOD` when a joint homes through `cia402_homecomp`, and the INI values the settings' *HAL value* read. |

The HAL files read the scales and the configuration file from the INI file
(`[JOINT_n]SCALE`, `[ETHERCAT]CONFIG`), as they do after *Write*. With the lines
of `ecatsetup-ini.txt` in the INI file they work unchanged, and a later *Write*
into that configuration takes them over as its own.

- Nothing is checked against a machine: the number of joints, your own lines on
  the same pins and the net names in use are *Write*'s to check.
- A folder that holds the INI file is refused: *Write* is the way there.
- Existing files are kept as `.bak`; an `ecatsetup*.hal` changed by hand is
  named first.

### A configuration to try the bus in

*Make a configuration to try...* (beside *Export HAL files...*, and the guide's
step *Machine* while no INI file is chosen) makes a LinuxCNC configuration of
its own from the configuration in the window, in a new or empty folder of your
choice.

- The file dialog offers `~/linuxcnc/configs/ecat-try/ecat-try.ini` (or
  `ecat-try-2`, `-3`, ... when that is taken), and the INI file can have another
  name.
- It asks nothing else: what the bus cannot say is guessed, to be seen in AXIS
  and put right afterwards.
- The window then works on it as the machine (its INI file chosen and open).

On the command line:

```
ecatsetup --try-config <configuration>.ini [<folder>]
```

What it holds:

| | |
|---|---|
| The axes | AXIS and `trivkins`, a joint per CSP drive in bus order: X, Y, Z, then A, B, C, U, V, W. Joints the configuration already connects stay as they are, and a joint number no drive has is simulated (its command looped back to its feedback). Without any CSP drive, X is simulated and the slaves' I/O can be tried in AXIS and with halshow. |
| The scale | `[JOINT_n]SCALE`: 100 counts per unit (mm, or degree for A, B, C) on every axis, a plain guess: the bus does not say the mechanics. A scale the configuration already has stays. A comment over each says which. Jog a short way first: with a drive that counts more per mm the axis moves less than AXIS shows, with one that counts less it moves more. |
| The limits | Slow (5 units/s, 50 units/s²) and short: soft limits at ±50 around where the joint is homed. Homing does not move: *Home All* takes the position where each joint stands. |
| The e-stop | **Only in the program**: AXIS's F1, and machine off (F2) drops the drives' enable. No input of the machine stops it. The INI file and the window say so; keep the drives' power switch within reach. |
| The rest | Servo period 1 ms, a tool table with one tool, the tool change looped back. The slaves' other pins are not connected (*Common LinuxCNC pins* lists what LinuxCNC has for them). Connections to another machine's pins (`linuxcnc.nets`, `linuxcnc.old-pins`) are left out, with a note. |
| The files | `ecat-try.ini` (the bus in its `[ETHERCAT]`), `machine.hal` (motion, the loops), `tool.tbl`, and `ecatsetup-load.hal`, `ecatsetup.hal` as *Write* gives them. |

Then start it (`linuxcnc ~/linuxcnc/configs/ecat-try/ecat-try.ini`, or *My
Configurations* in LinuxCNC's picker), home, and jog each axis a little: is it
the right axis, the right way, the right distance? Put right what is not:

- the order: on the Joints card choose the drive for each joint, then *Write*;
- the distance: `[JOINT_n]SCALE` in the INI file, or the scale on the Joints
  card (*Calculate...*) and *Write*;
- the direction: a negative `SCALE`.

Start again and look.

#### Back and forth

The configuration to try is worked on in turns: a drive on the workbench, then
the machine in LinuxCNC, then the workbench again.

- **Start LinuxCNC** (on the Start tab's card *LinuxCNC*, beside *Write* in the
  bar under the LinuxCNC tab, and in the guide's last step) starts `linuxcnc`
  with the INI file. It is there for any machine, not only a configuration to
  try; it is blue once everything is written.
  - The workbench is stopped first, when it runs, after you confirm (the drives'
    own limits are written back).
  - Once ecat runs in the servo thread, the window watches LinuxCNC ([Watching
    LinuxCNC](#watching-linuxcnc)); not earlier, while LinuxCNC still reads its
    HAL files, which would delay its start.
  - Nothing moves by starting it: the drives are enabled only when the machine
    is switched on in AXIS.
  - Changes that are not written yet must be written first (*Write*).
- **What LinuxCNC says** is caught. Started without a terminal, its start script
  writes its messages to two files in `/tmp` and removes them when LinuxCNC
  ends; the window holds them open and reads them to the end.
  - While LinuxCNC runs, its errors and warnings about EtherCAT (the component,
    the master, ecat's HAL files, the slaves) are messages of the window's: in
    the status bar, in the event log and the slave's messages (*LinuxCNC:*
    before the text), and a dot on the Bus tab as for the master's.
  - When it ends, everything it said is in
    `~/.local/state/ecatsetup/linuxcnc.log`.
  - LinuxCNC's own error window still comes when it fails.
  - A LinuxCNC started outside the window keeps its messages to itself; then
    only the component's event log is seen.
- **Closing AXIS** gives the bus back. The window notices, says so (when
  LinuxCNC stopped with an error: its lines about EtherCAT first, then its last
  messages), and the workbench can start again.
- **The Joints card** says beside each joint what the program put on it and what
  you have changed since: *drive guessed (bus order)*, *drive as it was*, *drive
  chosen by you*; *scale guessed*, *scale set by you*, *direction turned by
  you*. It never says that a joint is right: whether it is the right axis, the
  right way and the right distance the program does not see, and that is yours
  to see in the machine. What was made is kept in the INI file's `[ECATSETUP]`
  section, which LinuxCNC does not read; each `[JOINT_n]` has a comment with the
  same.

The folder is an ordinary configuration: it can become the start of the real
machine, or its configuration can be written into the machine's own as
[usual](#writing-the-configuration-into-linuxcnc). A folder that is already
there and not empty is never written into.

### Files changed outside the window

The INI file, the files it `#INCLUDE`s and ecat's two HAL files may be changed
with an editor while the window is open. The window looks every two seconds: a
changed file is read again, and the status bar says so.

With changes in the window that are not saved, it asks first:

- *Yes* reads the files again and drops those changes;
- *No* keeps what the window shows, and writing then writes it over the file
  (*Write* asks once more).

Nothing is written back unseen.

`ecatsetup-load.hal` and `ecatsetup.hal` are the program's own. The program
reads them back: a line changed by hand applies. A line it cannot make again is
named, and *Write* asks before it takes it out. Put such lines in your own HAL
files, or (the scale) in the INI file.

### Settings set in HAL

A setting can take its value from HAL, so that it can live in the INI file next
to the joint's other values. On the slave's Settings card:

- *HAL parameter* makes the setting a HAL parameter of the slave,
  `<slave>.<name>`. Type `true` for the name `sdo-<index>-<sub>`, such as
  `X.sdo-2009-00`. The name follows HAL's rules: letters, digits, `_`, `-` and
  `.`, and not the name of another pin or parameter of the slave;
- *HAL value* is what `ecatsetup-load.hal` sets the parameter to: `[SECTION]KEY`
  of the INI file, such as `[JOINT_0]COMMAND_FILTER`, or a number. Typing a HAL
  value alone gives the parameter its default name. Leave it empty to set the
  parameter in your own HAL files.

```
setp X.command-filter [JOINT_0]COMMAND_FILTER
```

There are then two values:
- *Value* in the configuration. The window's tests (Workbench, I/O test) write
  this one, and so does LinuxCNC where nothing in HAL sets the parameter. Left
  empty, the slave keeps its own value: the parameter starts with it (read from
  the slave when LinuxCNC starts), and nothing is written unless HAL sets
  another;
- the INI file's, which LinuxCNC writes.

Which applies: a value set with `setp`, else *Value*, else the slave's own. The
parameter is read at start, after the HAL files have run, and the setting is
written from it. A line of yours in a HALFILE that sets the parameter applies,
not the *HAL value*.

The parameter is meant to be set with `setp` in a HAL file; what it is set to is
up to you.

- A change while LinuxCNC runs (`halcmd setp X.peak-current 3500`) is written to
  the drive too, when the value has changed and not more often than once every 5
  seconds per parameter; the latest value always arrives.
- When the drive comes back after leaving OP (power, a fault), the master writes
  the start value again and the component writes the current one back.
- A new start of LinuxCNC begins from the start values.
- A value the drive does not take, or one that does not fit the setting, is
  shown in LinuxCNC's error window and in the event log (*Slave status*), and
  tried again when it changes. A written value is in the event log only.
- A line in a POSTGUI file that sets the parameter works the same way: the drive
  starts with the start value and gets that one a moment later (*Apply* notes
  it).
- An object the drive takes in its process data (its PDO mapping) is a pin of
  the slave, written every cycle.

The key in the INI file is yours to add and keep right: the window does not
write it. *Apply* says when the INI file lacks it, because LinuxCNC then stops
at that line.

HAL's own rules check what is set: a whole number for an integer setting, `0` or
`1` for a `BOOL`. A number that does not fit the setting, such as 70000 for a
`UINT`, keeps the master from starting, and the message names the parameter.

Not for:
- hex data;
- the drive's mode (`0x6060`), which follows the mode chosen for it;
- the homing objects of a drive that homes (`0x6098`, `0x6099`, `0x609A`,
  `0x607C`): the homing card sets them as a whole, because the method decides
  which of the others matter;
- an object in the process data, which is written every cycle;
- on LinuxCNC 2.9, a 64-bit whole number (`LINT`, `ULINT`): HAL has 32-bit
  integers there.

At most 16 settings of a slave.

### Names of the two files

A file is EtherCAT Setup's when its first line is "# Written by EtherCAT Setup",
whatever its name; any other file is yours and is never renamed or replaced. If
`ecatsetup.hal` (or `ecatsetup-load.hal`) is already a file of yours, EtherCAT
Setup writes `ecatsetup-2.hal` instead (the next free name), the INI file names
it, and the list before writing says so.

Up to 0.27.1 the files were `ethercat-load.hal` and `ethercat.hal`. The next
write moves them:

- they are listed as *remove*, kept as `ethercat-load.hal.bak` and
  `ethercat.hal.bak`;
- the same lines go into `ecatsetup-load.hal` and `ecatsetup.hal`, and the INI
  file names the new ones.

Until then everything reads the old ones as before (the HAL check, the report,
the homing card). Change a HAL file of yours that names them (`source
ethercat.hal`) by hand.

### Joints

A joint is connected to a CiA 402 drive in CSP. `ecatsetup.hal` then holds, for
joint 0 and a drive `x`:

```
setp x.pos-scale [JOINT_0]SCALE
net x-pos-cmd joint.0.motor-pos-cmd => x.pos-cmd
net x-pos-fb x.pos-fb => joint.0.motor-pos-fb
net x-enable joint.0.amp-enable-out => x.enable
net x-amp-fault x.drv-fault => joint.0.amp-fault-in
```

and `index-enable` both ways if the drive homes by itself (`modes: [hm]`; then
`HOME_USE_INDEX = YES` must be set in the joint's INI section, which the INI
check says if it is not). The choice is kept in `ecatsetup.hal` (`setp
joint.N.request-custom-homing 1`; see [file format](reference.md#linuxcnc)).

The scale is counts per machine unit, and it is in one place only: the INI file,
`SCALE` in the joint's section (`[JOINT_0]SCALE = 100.0`), which `ecatsetup.hal`
reads. Change it on the *Joints* card or in the INI file with an editor; the
window reads the INI file again when it changes ([Files changed outside the
window](#files-changed-outside-the-window)).

- Up to 0.29 the scale was in the configuration too (`scale:` beside the joint),
  and `ecatsetup.hal` had the number. An older file still works, and the next
  *Apply* moves its number into the INI file.
- A line of yours that reads `[JOINT_0]SCALE` for something else is named in the
  list before writing.

When your HAL files already connect a joint to a drive, the program proposes the
same connection with the same `pos-scale` (*Take over from the HAL files*;
`--apply` takes them over by itself).

Joints the program does not connect stay as your HAL files have them. CSV drives
and gantries with their own components are connected in your HAL files for now.

Choosing another mode than CSP for a joint's drive (*Mode of operation*) takes
the drive off its joint, and the status line says so: a joint needs CSP, and the
old connection would otherwise stop the new mode.

### Drives in PP or PV

A drive whose mode is PP or PV is no joint, and how it is used (an indexer from
G-code, a spindle, a loader of its own HAL) is not known to the program.
`ecatsetup.hal` puts its pins on nets of their own, with nothing else on them,
for the machine's HAL files to connect:

```
# y (PP): to connect in the machine's HAL files, as net <net> <pin>
net y-enable y.enable
net y-pp-target y.pp-target
net y-pp-start y.pp-start
net y-pp-done y.pp-done
...
```

The pins:

- PP: `enable`, `pp-target`, `pp-start`, `pp-done`, `pp-halt`, `pp-relative`,
  `pp-velocity` (with `0x6081` in the process data), `pos-fb`, `drv-fault` and
  `fault-reset`;
- PV: `enable`, `velocity-cmd`, `velocity-fb`, `at-speed`, `zero-speed`,
  `drv-fault` and `fault-reset`.

A line of the machine's own, such as `net y-pp-target motion.analog-out-00` in
`custom.hal`, joins the net (see [From G-code](#from-g-code)). A pin a line of
the machine's connects already, under any net, gets no net here; nor does one
the HAL page connects. A pin added by hand to such a line in `ecatsetup.hal`
makes it a connection of the configuration, and it stays.

### From a simulated configuration

A new machine often starts in LinuxCNC's simulator: pick one of its
configurations (`configs/sim/` in LinuxCNC), copy it into
`~/linuxcnc/configs/<machine>/`, try it, then open its INI file in EtherCAT
Setup and replace the simulation with the bus:

- **Joints.** The simulation loops each joint's `motor-pos-cmd` back to its
  `motor-pos-fb` (`core_sim.hal`). Connecting a joint to a drive takes the loop
  out: the command goes to the drive, and the feedback comes from the drive on a
  net of its own. Other pins on the command's net (the `ddt` blocks behind the
  velocity display) keep it.
- **Home and limit switches, E-stop.** Connect an input to `joint.N.home-sw-in`,
  `iocontrol.0.emc-enable-in` and so on (*EtherCAT pins*). The simulation's
  writer on that net (a `sim_home_switch`, a `comp`, the E-stop loop-back
  `iocontrol.0.user-enable-out`) is taken off it. A simulated switch the
  simulation shared between joints (X and Z on one `or2`) is not given to the
  other joint: connect its own input.
- **Library files.** Most of the simulation is in LinuxCNC's `hallib`
  (`core_sim.hal`, `simulated_home.hal` ...). A file that must change is copied
  into the configuration folder and changed there; LinuxCNC finds the folder's
  first, and a `LIB:` line in the INI file is changed to the copy. LinuxCNC's
  own files are never changed.
- **`LIB:basic_sim.tcl`.** Most simulated configurations build their HAL in Tcl
  when LinuxCNC starts, and save it as `<ini name>_cmds.hal` in the folder.
  Start the copy once in the simulator, so that the file exists; writing then
  puts it in place of `LIB:basic_sim.tcl` (as that file's own header suggests),
  and changes it like any HAL file.
- **A configuration's own `.tcl` HAL files** (QtPlasmaC's `sim_no_stepgen.tcl`,
  `machine.tcl`) are read as the HAL they give: the file runs in `tclsh` as
  `haltcl` runs it, with the INI file's values (`$::KINS(JOINTS)`), but the HAL
  commands only note the line they would give, so nothing is loaded.
  - Joints, pins, the take-over and the HAL check see their connections, with
    the Tcl file's line numbers.
  - A query (`getp`, `show` ...) cannot be answered this way and is noted.
  - A `.tcl` file is never changed.

  When it connects a pin `ecatsetup.hal` connects (the simulated joints and
  E-stop of `sim_no_stepgen.tcl`, once a joint or the E-stop is connected to a
  drive or an input), *Apply* turns it into a plain HAL file next to it,
  `sim_no_stepgen.hal`:
  - the Tcl run once with the INI file's values (a loop over the joints becomes
    one set of lines per joint);
  - the simulation's lines that the window replaces commented out with
    `#ecatsetup: `;
  - the INI file then reads the `.hal` file; the `.tcl` file stays in the
    folder.

  Select the new file in the Apply card to see the complete HAL, and edit it as
  any HAL file: writing again keeps your changes. It is not done when the Tcl
  cannot be turned into HAL (a query such as `getp`, named in the message) or
  when the `.hal` file exists: then writing is refused and the message names the
  lines.
- <a id="what-is-still-simulated"></a>**Common LinuxCNC pins.** Each of
  LinuxCNC's pins to the machine is followed back through the HAL files (POSTGUI
  and `.tcl` ones too).
  - A debounce (`dbounce`, `debounce`) is followed through, so the slave's pin
    takes the simulation's place in front of it (`db_arc-ok.in`, not
    `plasmac.arc-ok-in`).
  - Logic that changes the value (`not`, `or2` ...) is not followed: the slave's
    pin is then connected to LinuxCNC's pin itself, so an E-stop is never
    inverted by a guess.
  - A source counts as simulated when its component is named so (`sim-torch`,
    `qtplasmac_sim`, `sim-joint.0...`) or comes from LinuxCNC's simulation
    files.
  - Home switches are listed for joints that home to a switch (`HOME_SEARCH_VEL`
    not 0).
- **POSTGUI files.** A simulation's line there with a pin `ecatsetup.hal` now
  connects is commented out when that pin exists before the GUI (a slave's, or a
  component a HALFILE loads). A line of yours stays, and `ecatsetup.hal`, read
  before it, puts the window's pins on its net.
  - The simulation panel itself, QtPlasmaC's `qtplasmac_sim`, is taken out when
    you write: its `loadusr` line and every line with one of its pins are
    commented out with `#ecatsetup: `. What else was on those nets (the
    simulated torch's `net plasmac:torch-on => sim-torch.start`) stays on a line
    of its own marked `#ecatsetup: added`.
  - The simulated E-stop chain has no special treatment: connect
    `iocontrol.0.emc-enable-in` to an input like any pin, and the simulated
    writer on its net gives way; the chain's other lines stay.
  - A pin only the GUI has cannot be connected in `ecatsetup.hal`, which runs
    before the GUI: put it on a net in your POSTGUI file, and the slave's pin
    joins that net.
- **What is still simulated** is noted when writing: `simulated_home.hal` for
  switches not connected yet, `sim_spindle_encoder.hal` for the spindle. Take
  them out of the INI file once the real ones are connected.
- **The scale.** *Calculate...* beside a joint's counts per unit: the drive's
  counts per motor revolution, the screw's lead (units per revolution) and the
  gear between motor and screw.
- **The INI file is checked** against the drives: `SERVO_PERIOD` (the EtherCAT
  cycle), each connected joint's `FERROR` and `MIN_FERROR`, and its
  `MAX_VELOCITY` against the drive's maximum profile velocity (`0x607F`, read
  with the bus).

Tried on a copy of `configs/sim/axis/axis_mm.ini` with the plasma cutter's
configuration (three drives, one input for X's home switch): the loops and the
E-stop loop-back replaced, Z's shared simulated switch left for its own input,
`core_sim.hal` and `simulated_home.hal` copied in, and the HAL check found
nothing.

### From an lcec configuration

A machine that runs lcec (with `lcec_conf` and an XML file) moves to ecat the
same way: read the bus, so that the slaves get EtherCAT Setup's proposal (the
drives the cia402 profile), and open the machine's INI file. The XML file is not
imported; the HAL files say what is needed, and the XML file that `loadusr -W
lcec_conf <file>` loads gives suggestions. An XML file with more than one master
is refused: ecat drives one.

- **The cia402 component.** lcec configurations often put the `cia402` component
  ([hal-cia402](https://github.com/dbraun1981/hal-cia402)) between a joint and a
  generic slave: the joint drives `cia402.X.pos-cmd`, the component writes the
  drive's control word and target position through lcec's pins. Where the drive
  at that slave's position has ecat's cia402 profile, the profile replaces the
  component:
  - the Joints card offers the joint (its `pos-scale` from `setp
    cia402.X.pos-scale`);
  - when you write, the component's `loadrt` and `addf` lines and the nets
    between it and lcec's pins are commented out;
  - its other pins become the drive's pins of the same name
    (`cia402.X.drv-fault` becomes `X.drv-fault`; `csp-mode` goes, the mode is
    the drive page's *Mode of operation*);
  - a net that also takes the drive's position elsewhere
    (`lcec.0.X.actual-position => cia402.X.drv-actual-position ddt.0.in`) keeps
    that reader, on the profile's pin (`X.drv-actual-position => ddt.0.in`).

  A drive without the cia402 profile keeps the component; choose the profile on
  the Bus tab to replace it. lcec's C drivers with their own CiA 402 code are
  not recognised.
- **The other pins.** Every other pin of lcec in the HAL files is a row of the
  card *From lcec*: where it is used, and a box for the EtherCAT pin that takes
  its place, or *(take it out)*.
  - A suggestion comes from the XML file (the same object, or the same bit of
    it, of the slave at the same position: `lcec.0.E7000.in-1` is bit 0 of
    `0x6000:00`, which is `E7000.in-1` if that bit has a pin), the master's
    state pins (`lcec.0.all-op` becomes `ecat.0.all-op`), the slaves' state pins
    (`slave-online` ...), or the same name.
  - A row's *Use* button takes its suggestion; *Use the suggestions* takes every
    suggestion for the rows without a choice.
  - Writing is refused while a row has none.
  - The choices are kept in the configuration.
- **Bit pins.** lcec could split one entry into bit pins (`complexEntry` lines,
  such as a drive's digital inputs `0x60FD` with `DI0`, `DI1`, `DI2` among
  unused bits). The proposal gives such an entry one pin for the whole entry, so
  the old bit pins get no suggestion.
  - *Take lcec's bit pins* gives the entry the XML file's bit pins, a pin per
    named bit (the unused bits get none), and the rows then get their
    suggestions.
  - An input keeps its own pin for the whole entry beside them, so an old pin
    for the word (`lcec.0.X.inputs`) has its counterpart too.
  - An output's own pin goes, since both would write the same bits.
  - A field of more than one bit with a pin is not taken (ecat splits into
    single bits only).
- **Names.** The slaves keep the proposal's names; *Name the slaves as lcec did*
  gives them the XML file's (`X`, `E7000`), as on the Bus tab. The choices
  follow a rename.
- **What is written.** Each line with an old pin is commented out with
  `#ecatsetup: `, and the line with the new pins follows it, marked `#ecatsetup:
  added`: your HAL files keep their order, comments and net names.
  - A pin taken out leaves the line's other pins on the net; a line with nothing
    left goes.
  - lcec's own lines (`loadusr lcec_conf`, `loadrt lcec`, `addf lcec.*`, `initf
    lcec.activate`) are commented out as always.
  - A `.tcl` HAL file with old pins is turned into a `.hal` file, as for a
    simulation.
- **Your own `ethercat.hal`.** Many lcec configurations have a HAL file of their
  own named `ethercat.hal`. It stays yours, under its own name, and is changed
  as above; EtherCAT Setup's files are `ecatsetup-load.hal` and `ecatsetup.hal`.
  (Up to 0.27.1 they were `ethercat-load.hal` and `ethercat.hal`: see [Names of
  the two files](#names-of-the-two-files).)
- **lcec's settings.** lcec wrote its `sdoConfig` values (and modParams, through
  its drivers: [lcec translations](reference.md#lcec-translations)) at every
  start. Those the configuration does not have, or has with another value, are
  listed under the pins with *Add* (and *Add all these settings*); nothing is
  added unasked.
  - A drive that does not keep a value has its own again after a power cycle, so
    check the list.
  - A command lcec wrote as a setting is listed like any other row: what the
    notes on the device say of the object is its tooltip.
  - Do not add the ECT60's `0x2010` Zero Position: it zeroes the position at
    every start, and ecat does not need it (see [Zero at
    start](#zero-at-start)).
  - Where a translation of lcec's driver replaces an sdoConfig, *Start position:
    Position counts from 0 at start* is offered in its place, grey, only with
    its own *Add*.

Tried on a copy of the plasma cutter's lcec configuration (three ECT60 through
the cia402 component, an EaserCAT 7000 with bit pins), against the configuration
of the bus, without a machine: the three components replaced, all 27 other pins
suggested from the XML file, and the result the same as the configuration
converted by hand (`QtPlasma-ecat402`); writing again changed nothing, and the
HAL check found nothing. Then done by the user in the window on a fresh copy
against the bus, and LinuxCNC started with the result and ran without remarks
(2026-11-13).

### Parameters

The *Parameters* card on the *LinuxCNC* tab lists the parameters of the slaves,
their axes and encoder channels with their type, the component's default and a
*Value* you can type: `pos-scale` and `velocity-window-ms` of an encoder
channel, `enable-timeout-ms`, `auto-fault-reset` and the PV and PP timeouts of a
drive, and so on (the [component's](#what-the-slaves-give-in-linuxcnc) tables
say what each does). Empty keeps the default. The value is kept in the
configuration and written as a `setp` line in `ecatsetup-load.hal` under `#
parameters`:

```
# parameters
setp Encoder.enc.pos-scale 4096.0
```

Not listed: the master's parameters (`ecat.0.*`), and a drive's `pos-scale` that
a joint sets (the *Joints* card). A parameter that your own HAL files set too:
your line applies, since `ecatsetup-load.hal` comes before your files, and
*Apply* says so.

An encoder's `pos-scale` is its counts per revolution: four counts per line for
a quadrature encoder, so 1024 lines give 4096. A minus sign in front of the
value counts the other way.

### EtherCAT pins

A slave's pin can be connected to LinuxCNC pins in the program: the *EtherCAT
pins* card on the *LinuxCNC* tab has a column *Connected to*.

- Type one or more pins, separated by spaces, or choose one of the offered
  LinuxCNC pins. Only those of the pin's HAL type and the other direction are
  offered: an input of the slave is offered `motion.digital-in-00`,
  `joint.0.home-sw-in`, `iocontrol.0.emc-enable-in` and so on.
- Or type the name of a net that the HAL files already have (`spindle-revs`):
  the slave's pin then takes the place of what the simulation wrote or read
  there.
  - The net keeps its name and its other pins; pins that only a simulation wrote
    or read give way (the status bar says which).
  - A net that a real pin already writes is not joined by a second writer: the
    window tells you instead.
  - For a handshake pin (`index-enable`) all the net's pins are joined.
- A pin that your HAL files already connect (by hand, or by the *From lcec*
  card) shows that net and its other pins in grey, with the file and line in the
  tooltip. It is changed there, not here, since a connection here would put the
  pin on a second net. A pin chosen on the *From lcec* card is shown the same
  way before *Apply* writes it into the HAL files.
- Pins of other components, such as `not.0.in` or `plasmac.arc-voltage-in`, can
  be typed too; the component must be loaded by a HALFILE, since `ecatsetup.hal`
  comes after them.

`ecatsetup.hal` then holds, for example:

```
# inputs and outputs
net home-x io.din-0 => joint.0.home-sw-in
net io-dout-1 motion.digital-out-00 => io.dout-1
```

A line of your HAL files with one of the connection's pins stays in your file
where you wrote it ([Your HAL files](#your-hal-files)): `ecatsetup.hal` puts the
connection's other pins on your net (`net io-out io.out-2`), or nothing when
your line makes all of it. When your net has a writer already and the window's
connection would add another, the window's is left out and *Apply* names your
line. Lines that earlier versions moved (commented out with `#ecatsetup: ` in
your file, the connection in `ecatsetup.hal`) come back where they were at the
next *Apply*.

The choice is kept in the configuration. The arrow is written when one pin of
the net is known to write it. The check refuses a net with two pins known to
write it, with pins of different HAL types, with a pin a joint already takes, or
without any slave pin.

On the command line:

```
ecatsetup --apply <machine>.ini --ini <machine>.ini --net io.din-0=joint.0.home-sw-in
ecatsetup --apply <machine>.ini --ini <machine>.ini --net io.din-0=      # removes it
```

**Taking over from the HAL files.** *Take over from the HAL files* (or
`--take-over-io`) puts the nets that carry a slave's pin into the configuration,
with their names and with the pins your HAL files in the configuration folder
put on them.

- A net that one line makes stays on that line in your file (above); one spread
  over several lines goes into `ecatsetup.hal`.
- Lines in LinuxCNC's `hallib` and in POSTGUI files that use the same net keep
  working, since the net keeps its name.
- A net with only the slave's pin in the folder (the rest in `hallib`) is left
  where it is.

Unlike the joints, the I/O is not taken over by `--apply` by itself: moving
every connection is a larger change than most need.

**POSTGUI files.** They are read after `ecatsetup.hal`, when a GUI's pins
(PyVCP, QtVCP) exist. A pin connected here must not be connected in a POSTGUI
file; the program refuses to write then. Connect the net there instead (`net
home-x => pyvcp.home-x-led`).

**Names.** Nets keep the name your HAL files gave them. A new connection gets
the slave's pin name with `-` for `.` (`io-din-0`); a name already used in your
HAL files for something else is refused.

### Names

A slave's pins are `<name>.<pin>`, with the name from the configuration
(letters, digits, `-`, `_`, `.`, unique). A configuration imported from lcec
keeps lcec's names, such as `lcec.0.X`, so that its HAL files work unchanged;
any other name works too, such as `x-drive` (`x-drive.pos-cmd`).

Rename a slave on the Bus tab (*Name (pin prefix)*). A joint connected to it,
and its pins connected in the program, follow, and `ecatsetup.hal` gets the new
name at the next write. Your own HAL files are not changed: lines there that use
the old name, such as an I/O slave's pins, must be changed by hand.

### Your HAL files

EtherCAT Setup writes only its own two files, and writes them again each time.
Your files are changed only where *Apply* shows it before writing, and what you
write there applies before the window.

The only lines it comments out (with `#ecatsetup: ` in front) stand in for
hardware:

- lcec's: loading `lcec_conf`, `lcec`, `lcec_uspace` or `ecat`, adding their
  functions, and lines with lcec's pins, which come back with the new pins below
  the commented line ([From an lcec
  configuration](#from-an-lcec-configuration));
- the simulation's, where the window connects a real pin in its place: a line
  whose net is written by the simulation (a simulated home switch, QtPlasmaC's
  panel, a file of LinuxCNC's simulation such as `simulated_home.hal`), or by
  LinuxCNC's own pin looped back (the simulated joint's `motor-pos-cmd` to
  `motor-pos-fb`, the E-stop loop `user-enable-out` to `emc-enable-in`).

The net names of those lines are kept in `ecatsetup.hal`. Other lines using the
nets, such as `net x-enable => pyvcp.x-led` in a POSTGUI file, keep working.
Other pins of a commented `net` line are put on the same net in `ecatsetup.hal`.

Every other line is yours and stays, even one with a pin the window connects (a
line with a slave's pin is always yours):

- a `net` line: the window's pins join your net; when your net has a writer
  already (`hm2_7i96.0.gpio.010.in` for the E-stop) and the window would add
  another, the window's connection is left out, and *Apply* names your line.
  Take your line out to use the window's;
- a `setp` (a drive's `pos-scale`, a parameter, a setting's HAL parameter): it
  applies, since `ecatsetup-load.hal` sets the window's values before your files
  are read; *Apply* says so when the values differ.

A line that is not known to stand in for hardware counts as yours: that way a
mistake leaves a line too many, never takes away one of yours.

When a change in the window would break a line of yours, such as a slave renamed
or a PDO entry taken away, *Apply* names each line LinuxCNC would stop at, and
the pin it was probably meant to be. Renaming a slave in the window offers to
rename its pins in your files.

Each write starts from your files as you wrote them: lines with `#ecatsetup: `
are taken as uncommented. Writing twice changes nothing.

Not written:

- when a HAL file outside the configuration folder (from LinuxCNC's `hallib`)
  would have to change: copy it into the folder.

### Checking the HAL files

HAL files are edited by hand, and drift from the configuration: a slave renamed
in the program but not in a HAL file, a PDO entry removed, a pin connected
twice. The HAL check reads every HAL file of the INI file, with
`ecatsetup-load.hal` and `ecatsetup.hal`, as LinuxCNC would, and reports:

| | |
|---|---|
| error | a pin of a slave, an axis or `ecat` that the configuration does not have, with the nearest one (`the nearest pin is io.out-1`), also under the slaves' old names (`lcec.0.E7000.out-1` after a rename) |
| error | a pin on two nets, a `setp` of a connected pin, a `setp` of an output of a slave: HAL refuses these |
| error | a net with two writers |
| warning | a net on a slave's input with other pins but nothing that writes it (a net with only the slave's pin may be written by a GUI's Python code, as in QtPlasmaC, and is not reported) |
| warning | `ecatsetup-load.hal` or `ecatsetup.hal` changed by hand (below) |
| warning | an mb2hal transaction (in the file a HAL file gives mb2hal with `loadusr ... mb2hal config=FILE`) on a serial channel's port whose `SERIAL_BITS` or `SERIAL_PARITY` differ from the channel's `frame` (the terminal uses the file's: a pty does not pass them on), or whose `SERIAL_BAUD` the serial terminals do not have; a transaction without these takes the one before it, as in mb2hal |

It is on the *LinuxCNC* tab (*HAL check*), and on the command line: `ecatsetup
--check-hal <machine>.ini`. With *Check the HAL files when LinuxCNC starts*
(`linuxcnc: {check-hal-at-start: true}`), `ecatsetup-load.hal` runs `ecatsetup
--check-hal` before it loads `ecat`: LinuxCNC then stops with the check's lines
instead of halcmd's "pin not found". It takes about a second.

The tooltip of a pin on the *EtherCAT pins* card shows every line where your HAL
files use it.

**Hand edits of `ecatsetup.hal`.** The program reads `ecatsetup-load.hal` and
`ecatsetup.hal` back. A line it cannot make again is named, and writing asks
first (`--apply` needs `--overwrite-edited`): the line would be lost. Move it
into a HAL file of your own.

**The bus changed.** *Update the file from the bus* (and `--update`) matches the
bus to the file by type and order: slaves moved by a slave put in or taken out
before them keep their names and pins, so the HAL files keep working. The window
shows the changes first, with what depends on slaves that are missing: joints
and connected pins (removed from the file), and lines in your HAL files that use
their pins (`--update --ini` prints those too); then the HAL check lists what to
fix. A modular device whose modules changed is reported ([modular
devices](#modular-devices)).

**Renames.** Renaming a slave in the program offers to rename its pins in your
HAL files in the configuration folder too (each kept as `.bak`; comments are
left alone). Its joints, connected pins and axes follow anyway.

### Tried

On a copy of the plasma cutter's configuration (three ECT60 in CSP, one I/O
board, QtPlasmaC), 2026-11-09:

- the joints were taken over from its HAL file with their scales;
- 27 lines in `QtPlasma.hal` were commented out (the `ecat` lines, the joints'
  connections and scales);
- the nets `x-enable`, `y-pos-fb` and `z-pos-cmd` stayed connected to
  `custom_postgui.hal`, `ddt` and `sampler`;
- the HAL files loaded in `halrun` (without `iocontrol` and `halui`, which need
  LinuxCNC) with `ecat.read-all` first and `ecat.write-all` last in the servo
  thread;
- the bus reached OP and stopped cleanly.

Again on 2026-12-07, after the principle of [Your HAL files](#your-hal-files):
no line of `QtPlasma.hal`, `custom.hal` or `custom_postgui.hal` was commented
out; the joints' scales went into the INI file and `ecatsetup-load.hal`; a
second *Write* changed nothing and the HAL check found nothing. The X drive's
*Peak Current* was then a HAL parameter: its value from `ecatsetup-load.hal`,
from the drive itself without a *Value*, and changed while LinuxCNC ran (`halcmd
setp`; a second change within 5 seconds arrived 5 seconds later; a value too
large for the type was refused in LinuxCNC's error window).

Then in LinuxCNC (QtPlasmaC, `xdp-native`), with the user at the machine: the
bus in OP, the thread in the same order, the POSTGUI file's `delay-x-ferror`
still on `x-enable`; machine on, homing, jogging all three axes and moving as
with the original configuration. After LinuxCNC exited, the drives' `0x603F` was 0.

### Trying the configuration in LinuxCNC

The steps for the first run of a written configuration in LinuxCNC, with the
machine in front of you. They suit most configurations; leave out what yours
does not have (a spindle encoder, an I/O terminal).

**Before starting**

1. *Check the HAL files* (or `ecatsetup --check-hal <machine>.ini`), and read
   the *LinuxCNC* tab's *Common LinuxCNC pins*: what is left open or simulated
   is deliberate or not yet done.
2. Make sure the master is running and sees the slaves (`ethercat-uspace
   slaves`, all in PREOP), and that nothing else uses the NIC (the kernel master
   stopped).
3. Lower the joints' `MAX_VELOCITY` (for example to 5 mm/s) and keep the drives'
   power switch, or the machine's E-stop, within reach. LinuxCNC's `FERROR` and
   `MIN_FERROR` stop the machine when a drive does not follow.
4. In a second terminal follow the event log while you test:
   `scripts/ecat-events-follow` (it reads `/dev/shm/ecat-events`).
   - `ecatsetup --events` prints it afterwards.
   - The master's own `[ERR]` lines come in the terminal that started LinuxCNC;
     keep them.

**Start LinuxCNC.** In the log: `ecat loaded`, `master activated`, all slaves
PREOP, then OP about a second later, `SYNC0 shift ... us, turn-around 2 cycles`.
After that no warnings or errors. Anything else is a reason to stop and look
before switching the machine on.

**Joints** (machine on, homed as the configuration says; with `HOME_SEARCH_VEL =
0` the machine homes where it stands)

1. Jog each joint 10 mm and measure it: the direction and the length follow the
   scale (`pos-scale`, counts per mm).
2. When the joints stand still, `halcmd getp <drive>.fault-reason` is 0 on every
   drive.

**A spindle encoder** (the spindle need not be connected; turn it by hand)

1. Watch `<slave>.enc.pos` and `raw-count`: one turn of the spindle is 1.0 in
   `pos` (negate `pos-scale` if it is backwards), and `status-of-input-a` and
   `-b` change as you turn.
2. Set the index handshake through its net (the pin is connected, so use `sets`,
   not `setp`): `halcmd sets <net> 1`, where the net is the one
   `spindle.0.index-enable` is on, then turn the spindle at least one turn past
   the index. `pos` becomes 0 there and the pin goes back to 0.
3. `halcmd setp <slave>.enc.reset 1` sets `pos` to 0 without the index; set it
   back to 0.

**Faults** (the axes still, the machine on; the event log in view)

1. *The bus cable pulled* between the master and the first slave, for a few
   seconds, and put back. Expect:
   - within a millisecond, `working counter zero` and `the profile shut the
     drive down: fault-reason 2` for every drive;
   - then all slaves OFFLINE, and a second later `link DOWN`;
   - LinuxCNC shows an amplifier fault on the joints;
   - after the cable is back: `link up`, and all slaves in OP again about ten
     seconds later.

   The drives stay shut down until the machine is switched off and on (the
   drive's `enable` has to drop first); then `fault-reason` is 0 again.
2. *E-stop in software.* Where LinuxCNC's E-stop goes through a net into
   `iocontrol.0.emc-enable-in` (a real input, or a constant such as `sets
   estop-ok 1` in your own HAL file), set the net to 0 with `halcmd sets` and
   back to 1. The GUI's own E-stop button does the same from LinuxCNC.
   - LinuxCNC enters E-stop, the drives' `enable` drops, and the bus stays in
     OP.
   - There is no event in the log, because nothing went wrong with the bus.
   - Try the machine's physical E-stop separately, where it cuts only the
     drives' power and not the computer's.

**Ending.** Close LinuxCNC. The log has `ecat unloading` and `stop guard: done,
outputs zero, slaves in PREOP` (50 to 60 ms); one `servo thread late` at that
moment is the thread stopping. With a master running, `0x603F` is 0 on every
drive.

**What is harmless.**

- The master prints `SDO upload 0x10F3:01 aborted` or `0x1001:00 aborted`, abort
  message `0x06020000` ("This object does not exist in the object directory"),
  for a slave that has no such object. These are optional diagnostic objects
  (the diagnosis history and the error register).
  - EtherCAT Setup's slave diagnosis reads them (`ethercat diag` and an upload
    of `0x1001`) only from a slave whose object list has them, so it no longer
    causes these messages.
  - If the master has not read the list yet (it is empty), it asks as before, so
    they can still appear, also while LinuxCNC runs.
- A `working counter incomplete` or `zero` of tens of milliseconds at each climb
  back to OP is known.
- After the cable the master scans the whole bus again before it configures the
  slaves, which takes about ten seconds (measured, see the fault tests in
  [measurements.md](measurements.md#fault-tests-at-the-machine)); the drives are shut down meanwhile.

Tried 2026-11-13 on a copy of LinuxCNC's `sim.axis` lathe (two ECT60 in CSP, an
EL5101 spindle encoder, an EL1008 and an EL2008), with the user at the machine:
everything above except the physical E-stop. All six slaves in OP in a second,
SYNC0 shift 555 us with a turn-around of two cycles, both joints 10 mm as
measured, the encoder and its index by hand, the cable pulled (the drives shut
down in a millisecond, all in OP 11 s after the cable was back), the software
E-stop, and a clean stop.

## What the slaves give in LinuxCNC

### The component in LinuxCNC

The `ecat` HAL component runs the EtherCAT master inside LinuxCNC. It reads the
configuration EtherCAT Setup saves, and gives each slave HAL pins. *Apply*
writes the lines that load it ([Writing the configuration into
LinuxCNC](#writing-the-configuration-into-linuxcnc)): `ecatsetup-load.hal` loads
it, and its two functions run first and last in the servo thread. What that
means:

- Slave pins are `<slave name>.<pin>`, with the name from the slave's page; the
  master's are `ecat.0.*` (`ecat.0.all-op`, ...) and `ecat.*`.
- Only the slaves of the configuration take part. A slave that is on the bus but
  not in it, or one whose *Used by LinuxCNC* box is off, is left alone: no
  configuration, no pins, it stays in PREOP (its state is not touched).
  - `ecat.0.all-op` means that every slave of the configuration is in OP (the
    `state-*` pins still tell the states of the whole bus), so a slave that only
    sits on the bus does not keep it false, nor stop a drive.
  - `ecat.all-op` is true when every master's `all-op` is.
- At load the component compares the bus with the configuration: vendor and
  product of each slave, and, for a slave that uses its own PDO mapping (*Not
  advised: the slave's own* in the PDO boxes), that mapping. When they differ it
  does not start, with one line per slave in LinuxCNC's log (for example "slave
  2 is EL2008 ...; the configuration expects EL1008 there"): read the bus again
  and use *Update the file from the bus*. A different revision is only a
  warning.
- The bus stops in order by itself when LinuxCNC (or `halcmd stop`) stops the
  threads. Otherwise the slaves would lose their process data in OP and stop
  with an error (sync manager watchdog 0x001B, synchronization error 0x001A),
  and CiA 402 drives latch a communication fault (0x7500 on the ECT60, after one
  or two missed cycles).
  - A stop guard, an RTAPI task with the servo period beside the servo thread,
    sends the process data unchanged when `ecat.write-all` is more than a
    quarter period late.
  - After 10 such cycles in a row it sets every output to zero and takes the
    slaves to PREOP, and unloading waits for it.
  - `ecat.0.guard-state` shows it (0 the servo thread runs, 1 taking the slaves
    down, 2 done) and `ecat.0.guard-cycles` counts the cycles it sent; while the
    machine runs that stays 0.
  - After `halcmd stop` and `start` the slaves are asked back to OP. DC slaves
    (such as the ECT60) then stop in SAFEOP with a synchronization error, as
    they did before the guard: restart instead.
- **Long-term monitoring.** While it runs, the component reads, outside the
  cyclic process data and at a low rate, what the master does not watch by
  itself. Every second:
  - each slave's port error counters (`0x0300`-`0x0313`: rx, phy, lost link);
  - the chip's processing and PDI error counters (`0x030C`, `0x030D`);
  - the watchdog counters (`0x0442` process data, counted in OP only; `0x0443`
    PDI);
  - for a DC slave that is not the reference clock, its system time difference
    (`0x092C`: how far its clock is from the reference clock; the master checks
    that only once, before SYNC0 starts).

  Every ten seconds a DC slave's `0x1C32:0B` (SM events missed) and `0x1C32:0C`
  (cycle time too small); once a slave aborts these it is not asked again (the
  master logs that abort once).

  The event log gets a line:
  - when a counter begins to grow after a quiet minute (to compare with the
    torch, the spindle, ...);
  - every 10 minutes, the growth of each counter that grew and each DC slave's
    largest difference;
  - at once, a DC difference beyond 1 us (at most once a minute per slave);
  - every 10 minutes, the cycles in OP whose working counter was not complete.

  After each 10 minutes, and once ten seconds after the start, it records what
  it monitors (not shown in the event log): the ports that ever had
  communication (ESC DL status `0x0110`; an unused port's counters are left out
  unless they grew) and the counters it could read. When ecat stops, the 10
  minutes begun are written too, so the end of a run is not lost (the event log
  gives that period its own length; a take-down's cycles are not counted against
  the working counter).

  With the userspace master 1.7 or later it also reads the master's own frame
  counts once a second: the frames sent that never came back are recorded the
  same way (an onset, and their number every 10 minutes). With an older master
  they are not counted and `ecat.0.frames-lost` stays 0.

  Pins: `<slave>.dc-diff-ns` (the last difference), `<slave>.dc-diff-max-ns`
  (the largest since loading), `<slave>.error-count` (all monitored counters'
  growth since loading), `ecat.0.wc-bad-cycles` and (master 1.7)
  `ecat.0.frames-lost`. The *Synchronisation* card (test and *Watch LinuxCNC*)
  and the *Long-term counters* card on the *Diagnose* tab show them.
- `ecat.take-down` does the same on request while the thread runs, and
  `ecat-take-down` sets it and waits for PREOP; it is no longer needed in
  `[HAL]SHUTDOWN`.
- The cycle time is the servo thread's period, taken at the first call of
  `ecat.read-all`; distributed clocks are configured then, before the master is
  activated.
- Profiles `cia402`, `mdp` and `generic` are supported. A `cia402` drive gets
  the CiA 402 state machine and scaled position and velocity pins in the
  component, with the pins of the cia402 HAL component ([CiA 402
  drives](#cia-402-drives)).
- Incremental encoder channels laid out as in MDP 511 (EL5101, EL5151, EL5152,
  EL7041, ...) get position, velocity, index and latch pins, like LinuxCNC's
  encoder component ([encoder channels](#encoder-channels)).

A configuration imported from lcec can keep lcec's pin names by naming the
slaves `lcec.0.<name>`, so that existing HAL files work with only the lines
above changed.


### Servo period and performance

How short can LinuxCNC's servo period be with ecat? It depends on the drives,
the network card and the computer; these are numbers from one machine (a plasma
cutter: three Rtelligent ECT60 drives and an EaserCAT 7000 on an Intel N100 with
an `igc` card on `xdp-native`, PREEMPT_RT, the servo thread on an isolated CPU,
LinuxCNC 2.10 with QtPlasmaC, 2026-11-16). They show what is possible, not what
your machine will do: measure yours (below).

| Servo period | What was seen |
|---|---|
| 1 ms | The usual setting. Every earlier test of the component ran here. |
| 250 us | Works. In LinuxCNC with the machine moving and a heavy CPU load (`stress-ng`, 10 min): the servo thread 9-13 us on average, 68 us at most; one lost cycle at the start of the load (before the card's interrupts were pinned, see below). |
| 200 us | Works: 270 s under load in `halrun` and 3 minutes of a running program in LinuxCNC without a lost cycle (with the interrupts pinned). Before they were pinned, one lost cycle came in about 100 s of real use. |
| 175 us | Clean from the start in `halrun` under load (40 s). |
| 150 us | Works: 10 minutes under load with the machine moving, no lost cycle after the start-up burst (below), the servo thread 84 us at most. |
| 125 us | Works, and is the shortest these drives take: 10 minutes under load, SYNC0 at two cycles of turn-around throughout, the servo thread 63 us at most (half the period). |
| 100 us and below | Does not work with these drives: the ECT60 refuses a SYNC0 cycle of 100 us (the bus never reaches OP, AL status 0x0036 "DC Sync0 Cycle Time"; LinuxCNC shows "amplifier fault"). |

What to expect from it:

- **The drives set the floor.** A drive's minimum SYNC0 cycle is in its manual,
  not reliably in the slave: the ECT60's ESI file gives none and its CoE object
  `0x1C32:05` reads nonsense. EtherCAT Setup shows what was measured on a kind
  of device on its slave page (*Measured on the bus*) and warns when the servo
  period is at or below a period the device refused. Find yours by trying, and
  keep it with *Remember this period* ([Measured SYNC0
  cycles](#measured-sync0-cycles)).
- **An isolated CPU for the servo thread, and the network card's interrupts on
  it.** This is the general advice, for every card and every period: the two go
  together.
  - The kernel isolates a CPU for the servo thread (here `isolcpus=3 nohz_full=3
    rcu_nocbs=3 irqaffinity=0-2`; the *Real-time* tab's kernel findings).
  - *Network card's interrupts* on the *Master* page puts the card's interrupts
    on that CPU (CPU 3 for `isolcpus=3`).

  By default they are handled on the CPUs that also run the GUI, the mouse and
  the graphics, and a frame's arrival can wait behind them. A card whose
  interrupt has a thread of its own (Intel's igb and igc) then mostly copes at
  500 us but not at short periods; one without (Realtek's r8169) loses cycles
  even at 500 us. On the isolated CPU the frames compete only with the servo
  thread, which is done by the time they come.

  The *Synchronisation* card says where the interrupts are, and the *Real-time*
  tab's frames' round trip shows how long the frames take to come back.
- **A lost cycle stops the drives.** One cycle in which the working counter is
  not complete shuts the drives down (CiA 402 profile, by design: they stay shut
  down until `enable` drops). At 1 ms it was not seen in the tests; at 250 us
  and shorter it is the thing to watch, in the event log (`working counter
  zero`) and in the *Synchronisation* card.
- **A burst when the bus starts at 150 us and shorter.** About 1.4 s after the
  bus is activated, when the automatic SYNC0 shift takes effect, the working
  counter is lost for about a second (150 events at 150 and 125 us). LinuxCNC is
  in E-stop then and nothing that runs is shut down, but do not switch the
  machine on in the first seconds. It is not the interrupts, and a fixed shift
  did not remove it.
- **The thread's own time grows with the machine.** Alone, `ecat` takes 4-5 us
  per cycle here; with LinuxCNC's motion code and QtPlasmaC in the same thread,
  9-13 us on average and 60-85 us at most. At 125 us that is up to two thirds of
  the period.
- **A single lost cycle does not stop the machine.** A frame that comes back too
  late (the servo thread ran long, for instance while a browser keeps the
  computer's memory busy) leaves one cycle without valid data.
  - ecat holds that cycle: the drives keep running on the last values, and
    LinuxCNC shows a message (the first at once, then at most one a minute with
    the count).
  - Two such cycles in a row shut the drives down.
  - Each one means the period is too short for this computer at times: lengthen
    it, or keep other heavy programs off the computer while the machine runs.
  - A single late frame does not move SYNC0 any more; only repeated ones do.
- **The automatic SYNC0 shift keeps two cycles of turn-around** only while the
  period has room: the two margins and the spread of the frames' send time have
  to fit.
  - The margins start at 50 us, and a sixth of the period when that is less, so
    125 us keeps 83 us for the spread.
  - Once the bus is in OP, ecat measures what each drive with SYNC0 needs (its
    own chip's clock: when its inputs are ready after SYNC0, how long before
    SYNC0 it must have the frame) and uses that instead, plus a tenth and 5 us.
  - The pins `<slave>.inputs-after-sync0-ns` and
    `<slave>.outputs-before-sync0-ns` show it (-1: not measured), and so does
    the *Synchronisation* card (inputs ready after / outputs taken before, per
    slave).
  - An ECT60 needs about 40 us on each side, so 125 us is too short for it to
    keep the turn-around; the Real-time check says so. The *Synchronisation*
    card shows the room.
- Serial channels and EoE share the bus frames; neither was measured at short
  periods.

Measure your own:

1. Copy your configuration and set `SERVO_PERIOD` in the copy (and *Interrupts
   on CPU* on the *Master* page); keep the machine off for the first seconds.
2. Start LinuxCNC (or the workbench, in *EtherCAT Setup*) and read the
   *Synchronisation* card: all slaves in OP, two cycles of turn-around,
   `pll-err` spread, the room for two cycles, where the interrupts are.
3. Load the computer as you will (a running program, the GUI, `stress-ng`) for
   ten minutes, jog and cut, and read the event log: `working counter zero` is a
   lost cycle (a single one is held, two in a row shut the drives down).
   `latency-histogram --nox --base N --servo N` (LinuxCNC's own tool) shows the
   thread's latency without the bus.
4. Shorten the period in steps. When a drive refuses OP, or cycles are lost, go
   back one step. After a run that was good, use *Remember this period for the
   drives...* in the master's *Run*, so that the slave page knows it next time.

#### Bus faster than the trajectory planner

LinuxCNC can run the trajectory planner and the kinematics slower than the servo
thread. Motion then interpolates between the planner's points in each servo
period, so the bus and the drives get a new position every servo period. ecat
needs no change for this. Not tried with ecat yet.

1. Set `[EMCMOT]SERVO_PERIOD` to the bus period, for example `250000`.
2. Set `[EMCMOT]TRAJ_PERIOD` to a multiple of it, for example `1000000`.
3. Give it to motmod: `loadrt [EMCMOT]EMCMOT ... servo_period_nsec=[EMCMOT]SERVO_PERIOD traj_period_nsec=[EMCMOT]TRAJ_PERIOD`.
4. Measure the drive's response on the *Response* card: the interpolation adds
   delay.

### CiA 402 drives

Status: first version, 2026-11-08. It has run a plasma cutter's LinuxCNC
configuration with three CiA 402 closed-loop stepper drives (ECT60) in CSP:
enabling without a jerk, jogging, E-stop at rest and during motion, homing, and
a program with lines and arcs at 1000 and 3000 mm/min. The following errors were
the same as with lcec and the cia402 component (about 0.3 mm at 1000 mm/min and
0.8 mm at 3000 mm/min, from the drives' own position loop).

A slave with the profile *CiA 402 drive* (the *Profile* box on its page) is a
CiA 402 (ETG.6010) drive. The `ecat` component then runs the drive's state
machine in every cycle and gives it scaled position and velocity pins, like the
separate [cia402 HAL component](https://github.com/dbraun1981/hal-cia402) does
together with lcec, but inside `ecat` and without the HAL nets between them.

On the slave's page, *Mode of operation* is the mode the drive runs in when
enabled: CSP (cyclic synchronous position) or CSV (cyclic synchronous velocity)
for a joint, or for a drive that is not a joint, PV (profile velocity, such as a
spindle) or PP (profile position, such as a tool changer or an indexer), below.
*Can also switch to* lists other modes the drive may change to: homing by the
drive's own method, and CSP, CSV, PV and PP to choose with `opmode-cmd`, below.
The profile handles the drive's control and status words, mode, targets and
actual values itself: they get no pins of their own, and the *Process data* card
shows what the chosen modes need and what the PDOs lack.

The drive's mode must be set or seen: either the mode is in the process data
(written every cycle), or it is written once at start (the row `0x6060:00` on
the *InitCmds* card, or a setting of it), or at least the drive's mode display
is mapped, so that the profile enables the drive only when it shows the mode.
EtherCAT Setup proposes the start row where the mode is not mapped
(StepperOnline A6's default PDOs, for example), also for a drive that reports
one mode only: such a drive may still start in mode 0 (no mode). Changing modes
while running needs both mode objects (`0x6060`, `0x6061`) in the process data.

Without `0x6061` the profile cannot see the drive's mode: a drive that did not
take the start value, or is in another mode for another reason, is not noticed.

- EtherCAT Setup therefore recommends a way that maps `0x6061` where the drive
  has one (an own mapping, or a ready set that holds it; *Use* applies it).
- The bring-up's *Mode* row has a ! where it is not mapped.
- With one mode the profile does not need `0x6061`, so a vendor's predefined set
  without it is kept, with the warning only.

Other entries of the drive, such as torque or digital inputs, get ordinary pins.

#### Pins (CiA 402)

Pins are `<slave name>.<pin>`.

| Pin | Type | Dir | |
|---|---|---|---|
| `enable` | bool | in | Enable the drive. Connect `joint.N.amp-enable-out`. |
| `pos-cmd` | real | in | Position command (`csp`), machine units. |
| `velocity-cmd` | real | in | Velocity command (`csv`, `pv`). |
| `fault-reset` | bool | in | A rising edge resets a drive fault. |
| `watchdog` | uint | in | Must change within `watchdog-ms`, if that is set. |
| `pos-fb` | real | out | Position feedback, machine units. |
| `velocity-fb` | real | out | Velocity feedback. |
| `drv-fault` | bool | out | The drive was shut down while enabled; connect `joint.N.amp-fault-in`. |
| `fault-reason` | sint | out | Why, below. |
| `cia-state` | sint | out | The drive's state, below. |
| `statusword` | uint | out | `0x6041` as read. |
| `drv-controlword` | uint | out | `0x6040` as the profile writes it, to look at only: the drive is run by `enable` and `fault-reset`. |
| `drv-opmode`, `opmode-display` | sint | out | `0x6060` as written, `0x6061` as read. |
| `error-code` | uint | out | `0x603F`, if mapped. |
| `drv-actual-position`, `drv-actual-velocity` | sint | out | Unscaled feedback. |
| `drv-target-position`, `drv-target-velocity` | sint | out | Unscaled commands as written. |
| `pos-zero` | sint | out | With `zero-at-start`: the drive's position taken as 0, in counts. |
| `velocity-ff` | real | out | With `0x60B1`: the velocity fed forward, machine units/s (written × `velo-scale`). |
| `torque-ff` | real | out | With `0x60B2`: the torque fed forward, % of rated torque (written in per mille). |
| `stat-switchon-ready`, `stat-switched-on`, `stat-op-enabled`, `stat-fault`, `stat-voltage-enabled`, `stat-quick-stop`, `stat-switchon-disabled`, `stat-warning`, `stat-remote`, `stat-target-reached` | bool | out | Status word bits. |
| `opmode-no-mode`, `opmode-homing`, `opmode-cyclic-position`, `opmode-cyclic-velocity` | bool | out | From `opmode-display`. |
| `waiting-for-cmd` | bool | out | Enabled, but holding its position until `pos-cmd` is within 10 counts of it (CSP; also after a mode change: CSV until `velocity-cmd` is 0). |

Parameters:

| Parameter | Default | |
|---|---|---|
| `pos-scale` | 1.0 | Counts per machine unit. |
| `velo-scale` | 1.0 | Velocity counts per machine unit. |
| `auto-fault-reset` | true | Reset a drive fault on a rising edge of `enable`. |
| `enable-timeout-ms` | 2000 | Time allowed to reach "Operation enabled"; 0 for no limit. |
| `watchdog-ms` | 0 | Watchdog time for the `watchdog` pin; 0 for off. |
| `mode` | | The configured mode, 8 (CSP), 9 (CSV), 3 (PV) or 1 (PP); read only. |
| `ferror-max` | 0 | CSP: shut the drive down when \|`pos-cmd` − `pos-fb`\| is larger, in machine units; 0 for off. The workbench's coarse check that the drive follows; in LinuxCNC, motion's FERROR does this. |
| `ff-velocity-gain` | the kept feedforward, else 0 | With `0x60B1`: the share of the velocity fed forward. |
| `ff-torque-per-accel` | the kept feedforward, else 0 | With `0x60B2`: % of rated torque per machine unit/s². |
| `ff-torque-max` | the kept limit, else 30 | With `0x60B2`: the torque offset's limit, % (never above 300). |

`cia-state`: 0 not ready to switch on, 1 switch on disabled, 2 ready to switch
on, 3 switched on, 4 operation enabled, 5 quick stop active, 6 fault reaction
active, 7 fault, -1 unknown (no valid process data).

`fault-reason`: 0 none, 1 drive fault, 2 no valid process data (the working
counter not complete in two cycles in a row, or the slave not in OP; a single
such cycle is held and the drive keeps running), 3 "Operation enabled" not
reached in time, 4 the drive left "Operation enabled" by itself, 5 watchdog, 6
the drive does not report the configured mode, does not change mode within 1 s,
or does not stop for a mode change within `stop-timeout-ms`, 7 `pos-cmd` (CSP)
or `velocity-cmd` (CSV, PV) is not a finite number (NaN or infinite), and in PP
`pp-target` or `pp-velocity`, or `opmode-cmd` asks for a mode that is not
configured, 8 the drive reports a homing error, 9 homing not done within
`home-timeout-ms`, 10 a PP move not done within `pp-timeout-ms`, 11 the master's
DC sync check for the drive timed out (see Behaviour), 12 the drive moved more
than `home-max-travel` while homing, 13 in CSP the following error |`pos-cmd` −
`pos-fb`| was above `ferror-max`.

#### Behaviour (CiA 402)

- Without `enable` the drive is held in "Ready to switch on" (control word
  `0x06`): power stage off.
- With `enable` the profile steps it through "Switched on" to "Operation
  enabled". It enables operation only if the drive reports the configured mode,
  when `0x6061` is mapped.
- Until the drive is in "Operation enabled", the target position is its actual
  position and the target velocity is 0, so it does not move when it is enabled.
  After that it follows `velocity-cmd`, or in CSP `pos-cmd` once `pos-cmd` is
  within 10 counts of the drive's position.
  - Every enable waits for it (`waiting-for-cmd` is true meanwhile), so that
    enabling never makes the drive jump.
  - A LinuxCNC joint has `pos-cmd` there already (motion keeps it at `pos-fb`
    while the joint is off).
  - A drive that is not a joint, with nothing on `pos-cmd` (0), is enabled and
    stands still. To move it, bring `pos-cmd` to `pos-fb` first, or use the
    workbench's *Move* card.
- If, while `enable` is true, the drive faults, leaves "Operation enabled" by
  itself, does not get there within `enable-timeout-ms`, the process data stops
  being valid, `watchdog` stops changing, or the command is NaN or infinite (it
  is never turned into a target), the profile shuts the drive down and sets
  `drv-fault` and `fault-reason`. It stays shut down until `enable` goes false,
  also if the cause goes away.
- The same holds when the master's DC sync check for the drive timed out
  (`<slave>.slave-dc-sync-failed`, `fault-reason` 11): the master then starts
  SYNC0 on a clock that is not synchronized with the other slaves and the servo
  thread, and the drive is not run at all until a new configuration passes the
  check (needs linuxcnc-ethercat-uspace 0.5 or later).
- A drive fault is reset by a rising edge of `fault-reset`, or of `enable` with
  `auto-fault-reset`; bit 7 of the control word is held for up to 100 ms.

#### A joint in CSV

In CSP the drive closes the position loop itself, at its own rate. In CSV it
only follows a velocity, so LinuxCNC closes the position loop, with a `pid` in
the servo thread between motion and the drive, as for an analog servo amplifier
in velocity mode. CSP is usually the better choice: in CSV the bus delay (two or
three servo cycles from command to feedback) is inside LinuxCNC's loop and
limits the gain.

```
loadrt pid names=x-pid
addf ecat.read-all       servo-thread
addf motion-command-handler servo-thread
addf motion-controller   servo-thread
addf x-pid.do-pid-calcs  servo-thread
addf ecat.write-all      servo-thread

setp x-drive.pos-scale  [JOINT_0]SCALE
setp x-drive.velo-scale [JOINT_0]SCALE
setp x-pid.Pgain     [JOINT_0]P
setp x-pid.Igain     [JOINT_0]I
setp x-pid.Dgain     [JOINT_0]D
setp x-pid.FF1       [JOINT_0]FF1
setp x-pid.maxoutput [JOINT_0]MAX_OUTPUT

net x-enable  joint.0.amp-enable-out => x-drive.enable x-pid.enable
net x-pos-cmd joint.0.motor-pos-cmd  => x-pid.command
net x-vel-cmd joint.0.vel-cmd        => x-pid.command-deriv
net x-pos-fb  x-drive.pos-fb         => x-pid.feedback joint.0.motor-pos-fb
net x-vel-fb  x-drive.velocity-fb    => x-pid.feedback-deriv
net x-vel     x-pid.output           => x-drive.velocity-cmd
net x-fault   x-drive.drv-fault      => joint.0.amp-fault-in
```

- `velo-scale` is the drive's velocity unit per machine unit per second: `SCALE`
  when the drive counts velocity in position counts per second; check the
  drive's manual (some use rpm or counts per millisecond).
- `pid.output` is then a velocity in machine units per second. With `FF1 = 1.0`
  the feedforward gives the velocity of the path, and the P term only corrects
  the error. `P` is in 1/s (velocity per unit of following error): start small,
  such as 20, with `I = D = 0`, and raise it while watching the following error
  in halscope.
- `MAX_OUTPUT` a bit above `MAX_VELOCITY` keeps a fault from asking for full
  speed.
- The order of the functions matters: the pid must run after `motion-controller`
  and before `ecat.write-all`, or its output reaches the drive a cycle late.

#### Changing modes

With modes ticked in *Can also switch to* (for example PV with PP ticked, a
spindle that also positions), the drive gets the pin `opmode-cmd` (sint, in): 0
for *Mode of operation*, or the number of one of the modes: 1 PP, 3 PV, 8 CSP, 9
CSV. `drv-opmode` shows the mode written, `opmode-display` the drive's. A number
that is not a configured mode shuts the drive down (`fault-reason` 7); homing
(6) goes by its own pins.

A drive that is not enabled changes at once, and is enabled only once it reports
the new mode. An enabled drive changes in steps:

1. It is stopped: in PV and PP halted (control word bit 8) until it reports zero
   speed or target reached, at least two cycles; in CSP and CSV the target is
   held at the actual position, or velocity 0, for two cycles. If it does not
   stop within `stop-timeout-ms`, it is shut down (`fault-reason` 6).
2. The new mode is written to `0x6060`, and `0x6061` must follow within 1 s
   (`fault-reason` 6).
3. The new mode starts from the actual values: CSP follows `pos-cmd` only once
   it is within 10 counts of the actual position (until then the drive holds the
   position taken when it entered CSP, a fixed target: writing the moving actual
   position would let a drive that still moves, or feeds the target's velocity
   forward, run on), CSV `velocity-cmd` only once it is 0, PV ramps to
   `velocity-cmd`, and PP moves only on a new `pp-start`.

Asked back to the old mode before step 2, the drive goes on in it. The mode
objects `0x6060` and `0x6061` must be in the process data, and each allowed
mode's objects; PP's limits must be settings (the *Settings* card).

A joint should stay in CSP or CSV: LinuxCNC must be the only one that plans its
motion. The other modes are for drives that are not joints.

#### Profile velocity (PV)

In PV the drive ramps to `velocity-cmd` with its own acceleration and
deceleration (`0x6083`, `0x6084`; set them on the *Settings* card). It is for a
drive that LinuxCNC does not move as a joint: a spindle, a conveyor, a pump. The
drive follows `velocity-cmd` as soon as it is in "Operation enabled", and stands
still at 0.

Extra pins and parameter:

| Pin | Type | Dir | |
|---|---|---|---|
| `at-speed` | bool | out | The drive runs at `velocity-cmd` (status word bit 10). Connect `spindle.N.at-speed`. |
| `zero-speed` | bool | out | The drive reports zero speed (status word bit 12). |

| Parameter | Default | |
|---|---|---|
| `stop-timeout-ms` | 10000 | Time allowed to stop before the drive is switched off; 0 to switch off at once. |

- When `enable` goes false, or the profile shuts the drive down (a NaN command,
  the watchdog, ...), a running drive is first halted (control word bit 8) with
  its own deceleration. It is switched off when it reports zero speed or after
  `stop-timeout-ms`; it does not coast.
  - Enabled again while it slows down, it runs up again.
  - When the drive faults, or the bus stops, it cannot be halted; it does its
    own fault reaction.
- The status word answers a new control word or target two servo cycles later,
  when SYNC0 falls after the frame has reached the drive: the frame sent at the
  end of cycle n is used at SYNC0 in cycle n, and its answer comes with the
  frame of cycle n + 1, read at the start of cycle n + 2. *Global shift time*
  `auto` (the *Master* page) places SYNC0 so, and `ecat.0.turnaround-cycles`
  shows 2.
  - So `at-speed` waits two cycles after a new target, so that it never reports
    the old target as reached, and a drive is halted for at least two cycles
    before "zero speed" is believed.
  - With *Turn-around* *1 cycle* (two frames a cycle) the answer is read a cycle
    sooner, and these waits are one cycle. In a cycle whose input frame was late
    its inputs are a cycle older, and the wait counts them so.
  - A turn-around of three cycles (SYNC0 before the frame, such as a global
    shift time of 0) is a configuration error: these status bits can then be
    taken one cycle too early.

  To be confirmed in use: two cycles is measured only for the mode display
  (`0x6061`) of ECT60 drives. A drive with a slower internal cycle may update
  "target reached" or "zero speed" later; if use shows that, more cycles must be
  allowed, for example as a parameter per drive.

  Please report drives where `at-speed` or a stop comes too early.

For a spindle:

```
net spindle-vel  spindle.0.speed-out-rps => spindle-drive.velocity-cmd
net spindle-on   spindle.0.on            => spindle-drive.enable
net spindle-at   spindle-drive.at-speed  => spindle.0.at-speed
```

with `velo-scale` the drive's velocity units per revolution per second.

#### Profile position (PP)

In PP the drive moves to a position on its own, with its own trajectory: for
positioning that LinuxCNC does not do as a joint, such as a tool changer, an
indexer, a stop or a loader.

- The drive must know its travel, so its software limits `0x607D:01` and
  `0x607D:02` must be settings.
- The maximum profile velocity `0x607F` too where the drive has it (the
  Rtelligent ECT60 has not). With the drive's dictionary, the check gives an
  error when the drive has it and the configuration does not set it.
- EtherCAT Setup proposes the drive's present values as settings rows.
- PV needs `0x607F` the same way.

Acceleration and deceleration are `0x6083` and `0x6084`, also settings.

Extra pins and parameters:

| Pin | Type | Dir | |
|---|---|---|---|
| `pp-target` | real | in | Target position, machine units (`pos-scale`). |
| `pp-velocity` | real | in | Profile velocity (`velo-scale`), if `0x6081` is in the process data; otherwise the drive's setting. |
| `pp-start` | bool | in | A rising edge starts a move to `pp-target`. |
| `pp-relative` | bool | in | The move is relative to the last target. |
| `pp-halt` | bool | in | Stop (control word bit 8); released, the move goes on. |
| `pp-done` | bool | out | At the target of the last move. |

| Parameter | Default | |
|---|---|---|
| `pp-timeout-ms` | 60000 | Time allowed for a move, not counting time halted; 0 for no limit. |
| `pp-immediate` | 0 | Also set control word bit 5, "change set immediately", with every set-point. Off by default: with it the ECT60 acknowledged a set-point and did not move (tried 2026-11-10). |
| `stop-timeout-ms` | 10000 | As in PV. |

- The drive moves only on a rising edge of `pp-start`: enabling it, or changing
  `pp-target`, does not move it.
- The profile does the set-point handshake: it sets control word bit 4 (new
  set-point, with bit 6 for relative, and bit 5 "change immediately" if
  `pp-immediate`), waits for the drive's acknowledge (status word bit 12), and
  clears bit 4. A start during a move replaces it; a start while the drive still
  acknowledges the last one is given as soon as it can be.
- A drive that acknowledges a set-point but does not take it (target reached
  stays set; the ECT60 does this now and then) gets it again: if target reached
  has not cleared 6 cycles after the acknowledge, the profile gives the same
  set-point once more, at most twice. A move too short for the drive to show
  counts as done after that.
- `pp-done` is set when the drive reports target reached after it has
  acknowledged the set-point, so it never answers an earlier move, and not while
  halted (target reached then means standing still) or for two cycles after the
  halt is released.
- When `enable` goes false or the drive is shut down during a move, it is halted
  first, as in PV.

##### From G-code

An indexer or a tool carousel can be moved from G-code with motion's I/O pins:
`M68` sets an analog output (the target), `M64`/`M65` a digital output (the
start), and `M66` waits for a digital input (the result). Motion has four of
each by default (`num_dio` and `num_aio` of `motmod`).

```
net indexer-on     motion.motion-enabled => indexer.enable
net indexer-target motion.analog-out-00  => indexer.pp-target
net indexer-start  motion.digital-out-00 => indexer.pp-start
net indexer-done   indexer.pp-done       => motion.digital-in-00
```

A subroutine, `o<index> call [90]`, in `nc_files/subroutines/index.ngc` (or a
directory in `[RS274NGC]SUBROUTINE_PATH`):

```
o<index> sub
  M68 E0 Q#1            (target)
  M64 P0                (pp-start: rising edge)
  M66 P0 L1 Q10         (wait for pp-done to rise, at most 10 s)
  M65 P0
  o1 if [#5399 EQ -1]
    (abort, indexer did not reach its target)
  o1 endif
o<index> endsub
M2
```

- `M66 ... L1` waits for a rising edge of `pp-done`, not for it to be high: it
  is still high from the last move until the drive takes the new set-point, a
  few cycles after the start.
- `M64`, `M65` and `M68` act at once, not in step with the motion of the joints;
  the program waits at `M66`, with the joints standing.
- For a tool changer, the same lines go into an `M6` remap.
- `drv-fault` can be connected to the E-stop chain or to a `motion.digital-in`
  that the subroutine checks; a drive shut down during a move does not raise
  `pp-done`, so `M66` times out.

#### Several axes

A drive with two or more axes in one slave (ETG.6010 "multi-axis": a two-axis
ECT60x2, ECR60x2 or EL72xx with channel offset) keeps each axis's objects 0x800
apart: the second axis's control word is `0x6840`, its target position `0x687A`,
and so on. EtherCAT Setup gives each axis a name of its own (the slave's, with
`-1`, `-2`).

Each axis then has all of this section's pins and parameters under its own name
(`xy-1.enable`, `xy-2.pos-cmd`, ...) and its own state: one axis can be enabled,
faulted or homing while the other is not. The slave's name is left for its other
pins. The mode, the other modes and *Start position* apply to every axis; every
axis needs the objects of its modes, and in PP its own limits (`0x687D:01` ...)
as settings.

EtherCAT Setup proposes the axes when the drive's process data has a status word
at `0x6841` (and so on), names them after the slave (`-1`, `-2`) and renames
them with it. Joints connect to an axis like to a drive (the *Joints* card), and
the workbench mode moves one axis at a time (choose it in the *Move* card). Its
limits are written to that axis's objects.

Built and unit-tested, not tried on a drive with several axes.

#### Zero at start

Some drives keep their position counter from an earlier run as long as they have
power; the Rtelligent ECT60 does. That is normal, and nothing is needed for it:
while the machine is off LinuxCNC's command follows the feedback (LinuxCNC 2.9
and 2.10 alike), so it starts from wherever the drive stands, and the cia402
profile holds the drive's own position as its target until the drive is in
"Operation enabled". Homing gives the machine its coordinates as usual.

With lcec such a drive could give a following error as soon as the machine was
switched on: lcec's cia402 component sends the command to the drive while it
enables, so a target that does not match the kept position reached the drive.
Writing the drive's Zero Position command at every start (the ECT60's `0x2010`)
hid that; it is not needed with ecat.

A machine that should read 0 at start (no homing, or a DRO that should start at 0)
ticks *Start position: Position counts from 0 at start* on the drive's page.

When the bus first reaches OP after `ecat` is loaded, the drive's position is
taken as 0: it is kept in the pin `pos-zero` (counts), taken off `pos-fb`, and
added to the target written to the drive (`pos-cmd` in CSP, an absolute
`pp-target` in PP). `pos-fb` is 0 until then. Nothing is written to the drive,
so it works on any drive, and the drive's own counts stay visible in
`drv-actual-position` and `drv-target-position`.

- It is taken once per load of `ecat`. A bus that drops and comes back keeps it;
  a drive that lost power counts from its own 0 again, and the machine must be
  homed, as without the option.
- Homing by the drive sets `pos-zero` back to 0: the drive's position is then
  the homed one.
- The 32-bit counter wraps as the drive's does.

This replaces writing a "zero position" command as a setting, such as the
ECT60's `0x2010` (Zero Position), which is a command rather than a setting and
did not take effect as a start-up SDO on the ECT60.

#### Feedforward in CSP

In CSP the drive gets only a position each cycle and works out the velocity and
acceleration itself; a drive whose own feedforward is off or weak lags by
velocity / its position gain (40 /s at 100 mm/s is 2.5 mm). CiA 402 drives can
take them from the controller instead: `0x60B1` (velocity offset) is added to
the drive's velocity reference, `0x60B2` (torque offset, per mille of rated
torque) to its torque reference. Map them in the drive's output PDO (the
*Process data* card), and set the values with the Response card's *Feedforward
from LinuxCNC* row, which tries them on the workbench and keeps them in the
configuration.

- The profile works them out from `pos-cmd`, cycle by cycle: the velocity is the
  step since the last cycle over the period, the acceleration the change of
  that. They come from the same stream as the target, so they are in step with
  it; nothing needs connecting in HAL.
- `0x60B1` gets `ff-velocity-gain` × velocity × `velo-scale`: the drive's
  velocity unit per machine unit/s, counts per second for most drives, the same
  as `pos-scale`. EtherCAT Setup's *Apply* writes `setp
  <drive>.velo-scale` with the joint's `pos-scale` for a drive with
  feedforward, and its drive test sets it in CSP too. Left at its default 1,
  `0x60B1` is `pos-scale` times too small and does nearly nothing. `0x60B2` gets
  `ff-torque-per-accel` × acceleration, within ± `ff-torque-max`.
- Both are 0 unless the drive follows `pos-cmd` in CSP in "Operation enabled":
  while enabling, after a fault, during a mode change or homing, in other modes.
  The first cycle of following starts from velocity 0 and the second from
  acceleration 0, so neither kicks when `pos-cmd` is far from where the profile
  last saw it.
- The drive must be told to use them: a vendor setting, such as StepperOnline
  A6's C01.13 = 5 (speed feedforward from communication) and C01.16 = 5
  (torque). Without that the drive ignores them. Leave the drive's own
  feedforward off when it takes LinuxCNC's.
- `torque` is what the Response card in EtherCAT Setup measures as torque per
  acceleration (with `0x6077` recorded); its *Feedforward from LinuxCNC* row
  tries the values on the workbench and keeps them in the configuration ([tuning
  a servo drive, step by step](#tuning-a-servo-drive-step-by-step)). The card
  also shows whether the lag went: its comparison names the feedforward that
  changed between two measurements.
- `0x60B1` and `0x60B2` are always the profile's when mapped (written 0 without
  feedforward), and the parameters can be changed while the machine runs (`setp
  x.ff-velocity-gain 0.8`).

Built and unit-tested (component/tests: values, scaling, limits, no kick, CSP
only); tried on a bus against a simulated drive (an EaserCAT 3000 firmware,
docs/measurements.md "Feedforward on a simulated CSP drive", with the Response
card at 100 and 1000 counts/mm, and in LinuxCNC 2.10), not yet on a real drive
with these objects (the ECT60 has neither).

#### Homing by the drive

To move a joint from LinuxCNC's own homing to the drive's, step by step, see
[From LinuxCNC's homing to the drive's](#from-linuxcncs-homing-to-the-drives).

With *Homing: Homing by the drive's own method* ticked (and the mode objects
`0x6060` and `0x6061` in the process data), the drive can home by its own method
(CiA 402 mode 6), like the cia402 component's homing. It works with any mode: a
joint in CSP homes through motion (`index-enable`), and a drive that is not a
joint, such as an indexer in PP or a spindle in PV, homes on the `home` pin. The
method, speeds, acceleration and home offset are the drive's objects `0x6098`,
`0x6099`, `0x609A` and `0x607C`; the *Homing by the drive* card sets them.

Extra pins and parameter:

| Pin | Type | Dir | |
|---|---|---|---|
| `index-enable` | bool | io | Connect `joint.N.index-enable`. A rising edge starts homing; it is cleared when the drive has homed. |
| `home` | bool | in | A rising edge starts homing: for a drive that is not a joint (from an M-code, ladder or a tool changer), or for tests without motion. |
| `stat-homing` | bool | out | Homing is in progress. |
| `stat-homed` | bool | out | The drive has homed and follows its command again; until homing starts again. |
| `home-error` | bool | out | The last homing failed, timed out or went beyond `home-max-travel`. |
| `pos-actual` | real | out | The drive's position, as `pos-fb` but also while `pos-fb` follows `pos-cmd` during homing: what the axis really does. |
| `home-travel` | real | out | The distance the drive has covered in this homing, both ways counted, in machine units; 0 when the next homing starts. |

| Parameter | Default | |
|---|---|---|
| `home-timeout-ms` | 60000 | Time allowed for homing; 0 for no limit. |
| `home-max-travel` | 0 | The longest distance the drive may cover while homing, both ways counted, in machine units; 0 for no limit. |
| `home-hold` | false | Homing started by `home` runs only while `home` stays true; dropping it stops homing and the drive goes back to its mode. For a homing module that holds its request (`cia402_homecomp`, [below](#homing-with-cia402_homecomp-test)). False: a rising edge is enough. |
| `home-again-ms` | 200 | With *Enable the drive again after homing*: how long the drive is held where it stands after it is enabled again, before homing is done and it follows `pos-cmd`. |

Homing is started only while the drive is enabled, in "Operation enabled", and
only by a new rising edge. The profile then:

1. in PV and PP, halts the drive (control word bit 8) and waits until it stands
   still, as for a [mode change](#changing-modes): zero speed in PV, target
   reached in PP, at the earliest after two cycles. A drive that does not stop
   within `stop-timeout-ms` is shut down (`fault-reason` 6). In CSP and CSV the
   target is held at once;
2. writes mode 6 and waits for the drive to report it (within 1 s);
3. sets control word bit 4 and waits for "homing attained" and "target reached"
   (status word bits 12 and 10). A drive that still shows these from an earlier
   homing gets 20 ms to clear them;
4. clears bit 4, writes the mode in use, holds the target at the actual
   position, and waits for the drive to report the mode;
5. with *Enable the drive again after homing* (below), takes the drive down to
   "Ready to switch on" (as machine off does; the target follows the drive's
   actual position meanwhile), enables it again (each step within 1 s, or it is
   shut down with `fault-reason` 3), and holds the target there for
   `home-again-ms` (200 ms) before it goes on. An ECT60 whose final move came at
   once after it was enabled again kept an offset of 0.27 and 0.47 mm between
   its target and where it stood;
6. clears `index-enable` and sets `stat-homed`: only now, when the drive follows
   its command again.

If the one who started homing gives up (motion clears `index-enable`, or, with
`home-hold`, `home` drops) the profile clears bit 4, which stops the drive's
homing, and goes back to the mode as in step 4; `stat-homed` stays false.

After homing the drive goes on in its mode from the new position: CSP follows
`pos-cmd` again only once it is within 10 counts of the drive's position, so a
command from before homing does not make it jump back (through motion, `pos-cmd`
matches at once); PV ramps to `velocity-cmd` again; PP waits for a new
`pp-start`. Homing is not a value of `opmode-cmd`: it is started by its edge and
ends in the mode it began in.

Until then, while homing was started by `index-enable`, `pos-fb` follows
`pos-cmd`, so that motion sees no following error while it moves the joint
slowly in its index search. When `index-enable` is cleared, `pos-fb` becomes the
drive's position after homing, as an encoder's count resets at its index, and
motion counts the joint from it (below).

In the INI file, home the joint on an index pulse:

```
HOME_USE_INDEX = YES
HOME_SEARCH_VEL = 0      # start the index search where the joint is
HOME_LATCH_VEL = <small>
```

As with an encoder whose count is reset at its index, motion then takes the
drive's position as counted from the index. It sets the motor offset to
`-HOME_OFFSET` (LinuxCNC's `homing.c`, state `HOME_SET_INDEX_POSITION`), so the
joint is `HOME_OFFSET` where the drive's position is 0, and the drive's position
plus `HOME_OFFSET` everywhere else.

- Where the drive stands after homing does not matter.
- Most drives give the home point the position of their home offset `0x607C`
  (the sign and whether it is applied depend on the drive and the method: an
  ECT60 with method 35 gives it 0 whatever `0x607C` is). The home point is then
  at `HOME_OFFSET` plus that offset in machine coordinates.
- A drive that stops past its home point, or moves to its zero, is still placed
  right: motion counts on the drive's position, not on where the move ended.
- Motion's final move then goes to `HOME`; it is 0 long when the drive stands at
  its position 0 and `HOME` equals `HOME_OFFSET`.
- With `HOME_INDEX_NO_ENCODER_RESET = YES` motion instead gives the joint
  `HOME_OFFSET` where it stands when `index-enable` is cleared.

#### What motion sees while the drive homes

Motion does not see the move. From the rising edge of `index-enable` until the
profile clears it, `pos-fb` follows `pos-cmd`, which motion moves slowly at
`HOME_LATCH_VEL`; the display shows that, not the axis. Motion's following error
check sees nothing, and neither do its soft limits (which it does not apply
before homing anyway). What stops a homing that goes wrong, for example a method
that searches for a switch that is not wired:

- the drive itself: its limit switches, following error and torque limit;
- `home-max-travel`: the profile counts the distance the drive covers
  (`home-travel`, both ways) and shuts it down with `fault-reason` 12 past the
  limit. Set it a little above what one homing needs, at most the axis length. A
  step of more than half the limit in one cycle is taken as the drive setting
  its position at home and is not counted; so read `home-travel` after a homing
  with the limit set (say, to the axis length) to choose the value;
- `home-timeout-ms`;
- `enable` from motion (E-stop, machine off), as always.

`pos-actual` shows the real position meanwhile, for halscope or a display pin.

```
[JOINT_0]
HOME_SEARCH_VEL = 0
HOME_LATCH_VEL = 1
HOME_USE_INDEX = YES
HOME_OFFSET = 10
HOME = 10
```

```
net x-index-enable  joint.0.index-enable <=> x-drive.index-enable
```

In EtherCAT Setup the homing card on the slave's page (*Homing by the drive*)
lists the methods of the standard and marks those the drive supports: a method
the drive itself does not list (`0x60E3`) cannot be chosen; a drive without
`0x60E3` (the ECT60) offers every method, and its manual and notes say which it
has. It writes the choice and the objects it needs as settings, and shows the
INI lines above for the joint that uses the drive, and the HAL lines (the
`index-enable` net, and `home-max-travel` and `home-timeout-ms`), ready to copy.
Apply writes the net; it does not change the INI file or write the other HAL
lines.

*Enable the drive again after homing* is for a drive that reports "Operation
enabled" after homing but ignores its target until it is enabled again. It stays
where homing ended (pressing against the stop, after torque homing) while motion
believes the joint has gone to `HOME`, and motion sees nothing wrong as long as
the difference is within `FERROR`.

- Tick it yourself for such a method (the ECT60's notes: methods 36 and 37).
- The homing test on the *Move* card finds such a drive: after homing it moves
  the target 0.5 mm one way and, if the drive does not get there (a stop that
  way), the other way. It says *Homed, but the drive did not follow* when it
  gets to neither.
- Leave the box off where it is not needed: taking a drive down can set its
  brake or give it a jolt.

The card also tells the profile the fastest homing speed, so that `home-travel`
leaves out the step where the drive sets its position at home (with method 35,
the whole distance from its old zero to the new one).

A homing error (status word bit 13), a timeout or more than `home-max-travel`
shuts the drive down, like the faults above, and sets `home-error` (motion,
waiting on `index-enable`, learns of it only by the fault). With `home-hold` (a
homing module) it only stops the homing instead: the drive goes back to its
mode, enabled, and `home-error` is set. If motion abandons homing (clears
`index-enable`), or `enable` goes false, the profile stops the drive's homing
and returns to the configured mode without a fault.

Tried on a plasma cutter's ECT60 drive (2026-11-09) with method 35 (homing on
the current position):

- homing took 0.25 s;
- with `HOME_OFFSET = HOME = 10` the joint read 10 where the drive homed, also
  with `0x607C` set;
- the drive's position jumped by up to 150 mm when it homed;
- the largest following error, measured every servo cycle through homing, was
  0.02 mm.

A method that finds the same place every time is still to be found for that
machine. Its home switches are not wired to the drives, and the ECT60's torque
homing against a hard stop (methods 36 and 37, set up in `0x2030`) did not work
there:

- Method 36 moves towards the negative end (CCW).
- With the homing velocity `0x6099:01` at 2000 pulses/s the axis moved at about
  a third of that, and at 500 or 1000 pulses/s not at all, also with 80 % of the
  current in `0x2030:01`.
- Each time the drive stopped with error 0x8611 (closed-loop tracking error over
  the limit in `0x2022`). The profile shut the drive down on the drive fault, as
  for any other.

What Rtelligent's manual says (ECT Series User Manual, section 2.4.6;
[PDF](https://rtelligentglobal.com/uploads/Rtelligent-ECT-Series-User-Manual1.pdf)):

- The ECT60 supports the homing methods 17 to 30, 35, 36 and 37 (`0x6098`, INT8,
  default 17).
- Methods 36 and 37 are torque homing, without external limit signals: the drive
  decides from its own torque output that a mechanical stop is reached. The
  manual describes both as running CCW at high speed and ending at the stop (37
  is probably CW; not tried).
- The parameters, the torques in percent of the current set in `0x2000`:
  - `0x2030:01` the maximum torque output;
  - `0x2030:02` the torque that says the motor is at the stop;
  - `0x2030:03` the motor speed at the stop (RPM);
  - `0x2030:04` how long that holds (units of 50 us);
  - `0x2030:05` and `:06` the speed loop's P and I gain during torque homing.
- `0x204C` ("HM method select", 0 or 1) switches between two descriptions of the
  methods; 36 and 37 exist only with 0 (the default).
- Homing starts with a rising edge on control word bit 4 in mode 6, and a rising
  edge on bit 8 stops it, as the profile does it.
- The manual does not say how the torque, speed and time conditions combine.

**Torque homing works on the ECT60 when the speed loop has an integral gain**
(found 2026-11-10, with the drive test, on X; the drive left `0x2030:06` at 0
and torque homing never ended).

- With `0x2030:06` = 0 the speed loop is a P regulator. It pushes the axis
  against the stop with only about 750 mA, never reaching the detect torque
  (`0x2030:02`, 50 % of the 4000 mA in `0x2000` = 2000 mA; `actual-torque` reads
  in mA), and ends in a following-error fault 0x8611 when `0x2022` is too small.
- With the I gain at 100 the current rises to the detect level in about 1.6 s,
  the drive sets "homing attained" (status word bit 12), and the position
  becomes 0 at the stop.
- Two runs in a row, from 10 mm and 30 mm away, both ended this way. The axis
  presses about 0.3 mm further while the current rises, so the stop's stiffness
  sets the repeatability.

The settings that worked, as settings of the slave:

| Object | Type | Value | |
|---|---|---|---|
| `0x6098:00` | SINT | 36 | torque homing, towards CCW (X-) |
| `0x6099:01` | UDINT | 3000 | pulses/s |
| `0x6099:02` | UDINT | 1000 | |
| `0x2030:01` | UINT | 70 | max torque output, % of `0x2000` |
| `0x2030:02` | UINT | 50 | torque that says "at the stop" |
| `0x2030:03` | UINT | 20 | speed at the stop, RPM |
| `0x2030:04` | UINT | 2000 | hold time, 50 us units |
| `0x2030:05` | UINT | 1000 | speed loop P (the drive's own) |
| `0x2030:06` | UINT | 100 | speed loop I (the drive's own: 0) |
| `0x2022:00` | UDINT | 100000 | following-error window, see below |

`0x2022` has to be larger than what the position reference runs away while the
axis is stopped and the current rises: about 4000 counts or more at these
speeds, so the drive's 4000 is too tight. With 20000 and no I gain the drive
still faulted (0x8611) after 4.5 s at the stop; with 100000 and the I gain both
runs ended before any fault.

- Not tried: `0x2030:03` at 200 with the I gain, method 37 (no stop to try it
  against in X+), other axes.
- Run the homing from LinuxCNC only after trying it with the drive test, away
  from the stop at first, with the emergency stop within reach.

Earlier on 2026-11-10 with the drive test and `0x6099:01` at 3000 pulses/s, 70 %
in `0x2030:01`, detect limits of 50 % and 60 % and a following-error window of
200 mm: X moves towards X− at about half the commanded speed, stops softly at
the end stop with 70 to 80 % torque, and the drive never sets "homing attained"
(status word bit 12), so the homing does not end. Method 36 is not usable on the
ECT60 as it is.

**After torque homing the ECT60 follows its target only once enabled again**
(2026-11-24, in LinuxCNC 2.10 on a copy of the plasma cutter's configuration, X,
method 36 with the settings above, `HOME_OFFSET` −3, `HOME` 0).

- Homing ended as it should: "homing attained", back in CSP, `index-enable`
  cleared, motion homed.
- Motion then moved the joint to `HOME`, and the profile wrote the target 300
  counts (3 mm) off the stop. For 8 s the drive stayed at −1 count, pressing
  against the stop with its current (a hum), while its status word said
  "Operation enabled" and "target reached".
- Motion saw nothing (3 mm is within `FERROR` 10).
- With the machine switched off the axis sprang back 0.74 mm (the stop and the
  mechanics had been pressed together); switched on again the drive followed
  every jog.
- After method 35 and method 21 (a switch on IN5) the drive followed at once
  (`HOME` 5 mm from `HOME_OFFSET`).

Hence *Enable the drive again after homing* (the ECT60's notes say it for 36 and
37; 37 assumed alike). The ECT60 has no general torque check besides torque
homing's own (`0x2030`): out of homing, pressing against something ends in the
following-error alarm 0x8611 (`0x2022`).

PP and PV were tried on the same machine on 2026-11-10: PV runs as expected on
X, Y and Z; PP works with the set-point given again as above ([the
workbench](#pp-pv-and-homing-at-the-machine)). The ECT60s were delivered with
`0x6098` = 17 (negative limit switch): a drive that is homed without a switch
drives into its end stop. Use method 35, or choose the method on the *Homing by
the drive* card.

#### Homing with cia402_homecomp (test)

Starting the drive's homing through `index-enable` works with every LinuxCNC,
but motion believes it is looking for an index while the drive homes.
`cia402_homecomp` is a LinuxCNC homing module (`[EMCMOT]HOMEMOD`) from
[linuxcnc-ethercat](https://github.com/linuxcnc-ethercat/cia402_homecomp) that
hands a joint's homing to the drive instead:

- LinuxCNC knows the drive is homing;
- a failure ends in LinuxCNC's own homing abort;
- `HOME_OFFSET` is the machine coordinate of where the drive stands when it
  reports homing done.

ecat offers it beside `index-enable`, as a test. The module is not released yet,
and it must be built for the exact LinuxCNC that runs (it includes LinuxCNC's
`homing.c`); EtherCAT Setup does not build or install it.

Once a homing method is chosen, the homing card has a row *Started by*:
*LinuxCNC's index-enable (standard)* or *The homing module cia402_homecomp
(test)*. It is a choice for a drive that is a joint (*Joints* on the LinuxCNC
tab) when LinuxCNC has the module (`cia402_homecomp.so` among its realtime
modules); otherwise the module is in the list greyed, and its tooltip says which
of the two is missing. With the module chosen, Apply:

- sets `[EMCMOT]HOMEMOD = cia402_homecomp` in the INI file (and takes it out
  again when no joint uses the module);
- puts the module between the joint and the drive in `ecatsetup.hal`: the
  joint's command goes to the drive and to the module, the drive's position to
  the module, and the module's feedback to the joint (it shows the command while
  the drive homes, as `index-enable` homing does); the enable through the
  module; the drive's status (`drv-fault`, `stat-homed`, `stat-homing`,
  `home-error`, `stat-op-enabled`, `opmode-display`) to the module, and its
  `home` request to the drive;
- sets `joint.N.request-custom-homing` and the drive's `home-hold`, so that the
  drive homes only while the module asks for it.

The joint's INI lines differ from `index-enable` homing (the card shows them):
`HOME_SEARCH_VEL = 0`, `HOME_LATCH_VEL = 0`, `HOME_USE_INDEX = NO`, and
`HOME_FINAL_VEL` for the move to `HOME`.

- The module has its own time limit, `joint.N.cia-timeout-ms` (30 s by default);
  the card's HAL lines set it with `home-timeout-ms`.
- `home-max-travel` guards the drive as before.
- A homing error, `home-timeout-ms` or `home-max-travel` only stops the homing
  here (with `home-hold`): the drive goes back to its mode, still enabled,
  `home-error` tells the module, and the module ends LinuxCNC's homing. The
  joint can be jogged or homed again at once.
- When the module gives up by itself (its own time limit, or homing aborted in
  LinuxCNC), it drops `home` and the drive stops homing the same way.

Switching between the two, on the homing card and then Apply, changes
`ecatsetup.hal` and `HOMEMOD` both ways. What Apply leaves to you:

- the joint's INI lines (the card shows them): `HOME_USE_INDEX = NO` and
  `HOME_LATCH_VEL = 0` for the module, `YES` and a small latch velocity for
  `index-enable` (Apply warns about `HOME_USE_INDEX`);
- `HOME_OFFSET`: through `index-enable` it is the machine coordinate where the
  drive's position is 0, through the module where the drive stands when it
  reports homing done. They differ where the drive does not stand at its
  position 0 then: on a plasma cutter's ECT60, torque homing against a springy
  stop, by about 1 mm (with the same `HOME_OFFSET` the drive ended at 300 counts
  through `index-enable`, at 397 through the module). Measure it again after a
  switch; with a home switch the difference is small or none;
- lines of your own for the module, such as `setp joint.N.cia-timeout-ms`: its
  pins exist only while the joint homes through it, and LinuxCNC does not start
  with such a line after switching back. Apply warns about them.

The workbench's *Home (hold)* on the Move card homes the drive the same way for
such a joint (`home-hold` set): the drive's method, the mode changes, enabling
it again and `stat-homed` are tried there, a failure only stops the homing. The
module's own part (LinuxCNC's homing state, its abort, the final move to `HOME`)
is tried only in LinuxCNC: the workbench runs no motion.

Not tried on a machine yet.

#### A gantry: home it through LinuxCNC

A gantry has two joints on one axis, one per side, which LinuxCNC homes
together: the same negative `HOME_SEQUENCE` in both `[JOINT_N]` sections. When
LinuxCNC homes them itself, on home switches, it runs every step of the two
together: they back off, search and latch together, and slow down when the first
side finds its switch, so the sides never get further apart than their switches
are, and motion's following-error check applies all the way.

When the drives home by themselves (through `index-enable` or
`cia402_homecomp`), each searches on its own, at its own speed, and stops on its
own switch. LinuxCNC only waits, and moves the sides together again in the final
move to `HOME`.

Each side still ends where its own switch says (its own `HOME_OFFSET`), so the
gantry is square afterwards. On the way the sides may drift apart, and motion
sees no following error while the drives move. Nothing in ecat can keep them
together while each drive owns its motion.

So home a gantry through LinuxCNC, with home switches on the drives' inputs or
on an I/O terminal. The homing card warns for a joint that is a side of a gantry
once a method is chosen, also when only one side homes by its drive.

#### From LinuxCNC's homing to the drive's

A joint that LinuxCNC homes itself (a home switch read by motion, a search and a
latch move) can be moved over to the drive's own homing (how that works: [Homing
by the drive](#homing-by-the-drive)). The steps, with what was done for a plasma
cutter's X (an ECT60, torque homing against the X− end stop, in a copy of the
machine's configuration):

1. **Keep a way back.** Copy the configuration folder and work in the copy; the
   original is the way back. (X: `QtPlasma` copied to `QtPlasma-torquehome`.)
2. **Choose the method on the drive's page.**
   - On the slave's page, under *CiA 402 modes*, tick *Homing by the drive's own
     method*; the mode objects `0x6060` and `0x6061` must be in the process
     data.
   - On the *Homing by the drive* card choose the method and the speeds.
   - Add what the drive needs besides under Settings (the manual and the notes
     on the device say which).
   - Save.

   (X: method 36, fast 3000 and slow 1000 pulses/s, acceleration 20000
   pulses/s², and the ECT60's `0x2030:01`–`:06` and `0x2022` added under
   Settings, see [Homing by the drive](#homing-by-the-drive).)
3. **Try it on the workbench first** ([PP, PV and homing](#pp-pv-and-homing)):
   in the drive's *Run*, *Move* card, write the limits, tick *The homing may
   move the axis* and hold *Home (hold)*, away from the stop at first, with the
   emergency stop within reach. A switch on the drive's input can be checked
   before, in the workbench (for the ECT60, `0x60FD` bit 2 is HOME).
4. **Write it into LinuxCNC** (*LinuxCNC* tab, *Apply*). It adds one line to
   `ecatsetup.hal`, the `index-enable` handshake between the joint and the drive
   (`net x-index-enable joint.0.index-enable <=> X-drive.index-enable`). Nothing
   else should change: read the list of changes before writing.
5. **Change the joint's homing in the INI file.** *Show the lines for LinuxCNC
   (INI and HAL)* on the homing card has them, with *Copy the INI lines*. In the
   joint's section, replace motion's search and latch:

   | Key | Before (X) | After | Why |
   |---|---|---|---|
   | `HOME_SEARCH_VEL` | −60 | 0 | motion does not search; it waits for the drive |
   | `HOME_LATCH_VEL` | −1 | 1 | the slow move motion makes while it waits; not the axis |
   | `HOME_USE_INDEX` | (missing) | YES | motion homes on the index handshake, which is the drive |
   | `HOME_OFFSET` | −1 | the machine coordinate of the drive's home point | see step 7 |
   | `HOME` | 0 | where the joint goes after homing | |

   `HOME_SEQUENCE` stays. Watch the key names: X's section had `USE_INDEX`,
   which LinuxCNC does not read. The home switch's net (`joint.0.home-sw-in`)
   can stay; motion does not use it without a search.
6. **Guard the move in HAL (optional, recommended for a method that moves the
   axis).** Motion does not see the axis while the drive homes ([What motion
   sees while the drive homes](#what-motion-sees-while-the-drive-homes)): its
   following-error check and soft limits do not apply, so a homing that goes
   wrong (a switch not wired, a method that runs the wrong way) is stopped only
   by the drive's own protection, the time limit or the emergency stop. Two
   parameters help, in one of your own HAL files (X: `custom.hal`); the homing
   card's HAL lines have them with values for the axis:

   ```
   setp X-drive.home-max-travel 720       # axis length (693 mm) and a margin
   setp X-drive.home-timeout-ms 120000    # the whole axis at the homing speed, and more
   ```

   - `home-max-travel` (0, off, by default) shuts the drive down when it has
     covered more than this while homing. Set it a little above the axis length.
   - `home-timeout-ms` is 60000 (60 s) by default. Raise it only when a homing
     can take longer: the whole axis at the homing speed, and slower near the
     end (X: 693 mm at 30 mm/s, slower near the torque limit, is close to a
     minute).

   A method that does not move the axis (35) needs neither. With them set, look
   at the *HAL check* card on the *LinuxCNC* tab (or run `ecatsetup
   --check-hal`): the HAL files must match the configuration.
7. **Find `HOME_OFFSET`.** It is the machine coordinate where the drive's
   position is 0 after homing: for torque homing, the end stop. To keep the old
   coordinates (and so the soft limits and saved offsets):
   1. Home once with a first guess (X: −3).
   2. Jog to a place whose old coordinate you know, such as where the old home
      switch trips (X: −1), and read the coordinate there.
   3. Set `HOME_OFFSET = guess + (old coordinate − coordinate read)`.

   With `HOME` at or above `MIN_LIMIT`, the joint moves off the stop after
   homing.
8. **Home in LinuxCNC,** with the emergency stop within reach. The joint shows
   motion's slow move, not the axis; `X-drive.pos-actual` and
   `X-drive.home-travel` (halshow) show the axis. Check that the coordinates are
   right before running a program.

On the ECT60 torque homing also needs *Enable the drive again after homing*:
without it the drive goes on pressing against the stop and does not follow
motion's move to `HOME` (the homing card ticks it for methods 36 and 37). The
homing test on the *Move* card shows whether a drive needs it.

On the ECT60 torque homing needs `0x2022` (the drive's following-error window)
at 100000 so that the drive does not fault while it presses against the stop. It
is a setting, so it also holds in normal running: the drive no longer faults on
a following error, and LinuxCNC's `FERROR` is the only check left.

#### From lcec and the cia402 component

The *From lcec* card ([From an lcec configuration](#from-an-lcec-configuration))
does this: the cia402 component and its nets to lcec's pins go, the drive gets
the CiA 402 profile, and the other `cia402.<axis>.` pins and parameters become
the slave's (`x-drive.pos-cmd`, `setp x-drive.pos-scale 100`). Connect
`drv-fault` to `joint.N.amp-fault-in`, so that LinuxCNC stops when a drive is
shut down.

### Encoder channels

Status: first version, 2026-11-08. It has run an EL5101 with a 3000-line (12000
counts per turn) encoder, 32-bit counter: counting both ways, velocity, and the
index found twice 12000 counts apart.

An incremental encoder channel whose objects are laid out as in ETG.5001 MDP 511
gets position, velocity, index and latch pins from the `ecat` component, like
LinuxCNC's `encoder` component. This is not tied to one terminal: Beckhoff uses
the layout in the EL5101, EL5151, EL5152, EL7041, EL7047, EL7342, EP5101 and
others (about 40 families in Beckhoff's ESI files), and a slave can have several
channels, also next to a stepper or servo channel.

A channel has its inputs at a status index S (`0x6000 + 0x10 × n`) and its
outputs at S + `0x1000`. The channel handles these entries itself (they get no
pins of their own):

| Object | | |
|---|---|---|
| S:01 | input, 1 bit | latch C valid |
| S:02 | input, 1 bit | latch extern valid |
| S:03 | input, 1 bit | set counter done |
| S:11 | input, 16 or 32 bits | counter value; needed |
| S:12 | input, as S:11 | latch value |
| S+0x1000:01 | output, 1 bit | enable latch C |
| S+0x1000:02 | output, 1 bit | enable latch extern on positive edge |
| S+0x1000:03 | output, 1 bit | set counter |
| S+0x1000:04 | output, 1 bit | enable latch extern on negative edge |
| S+0x1000:11 | output, as S:11 | set counter value |

The channel's other entries, such as the states of inputs A, B and C, open
circuit or frequency, keep ordinary pins.

EtherCAT Setup finds the channels, a "Counter value" at S:11 with "Latch C
valid" at S:01, and proposes them, named `enc`, or `enc-1`, `enc-2`, ... when a
slave has several.

- The EL5101's default PDO assignment has a 16-bit counter; the PDO set
  "Standard 32 Bit (MDP 511)" gives the 32-bit one. Both work, since the count
  is extended (below).
- A how-to: [A spindle encoder (EL5101)](#a-spindle-encoder-el5101).

#### Pins (encoder)

Pins are `<slave name>.<channel name>.<pin>`.

| Pin | Type | Dir | |
|---|---|---|---|
| `pos` | real | out | Position: counts / `pos-scale`, from the index or reset. |
| `velocity` | real | out | Velocity in units per second, over `velocity-window-ms`. |
| `counts` | sint | out | Counts from the index or reset. |
| `raw-count` | sint | out | The terminal's counter as read. |
| `index-enable` | bool | I/O | Set it to find the index: at the index pulse, `pos` becomes 0 and the pin is cleared. Connect it to `joint.N.index-enable` or `spindle.N.index-enable`. Only there when latch C is mapped. |
| `reset` | bool | in | While true, `pos` is 0 at the current count. |
| `latch-enable-pos`, `latch-enable-neg` | bool | I/O | Arm the external latch input for a rising or falling edge; cleared when it latches. Only there when the external latch is mapped. |
| `latch-pos` | real | out | The position at the latched edge. |
| `ok` | bool | out | The process data is valid (working counter, slave in OP). |

Parameters:

| Parameter | Default | |
|---|---|---|
| `pos-scale` | 1.0 | Counts per unit. |
| `velocity-window-ms` | 10 | Time over which `velocity` is measured, at most 256 cycles. Its resolution is one count per window: 100 counts/s at 10 ms. |

#### Behaviour (encoder)

- The counter, 16 or 32 bits, is extended to 64 bits, so `pos` does not wrap.
  The counter must move less than half its range in one cycle (32767 counts for
  16 bits).
- `pos` is 0 when the component starts.
- The terminal's counter is never set; `index-enable` and `reset` move a
  reference instead. So `pos` jumps only at the index or a reset, never through
  a counter write that lands a cycle late.
- An index or latch is taken only after its "valid" bit was seen false since the
  pin was set, so an old latch is not taken for a new one.
- When the process data is not valid, `ok` is false, `pos` holds and `velocity`
  is 0. When it is valid again, counting goes on from there; if the terminal
  lost power meanwhile, the position is off and the axis must be homed again.

#### From lcec

lcec's EL5101 driver had pins such as `enc-pos`, `enc-index-c-enable` and
`enc-pos-scale` (a pin there, a parameter here):

| lcec | ecat |
|---|---|
| `lcec.0.X.enc-pos` | `X.enc.pos` |
| `lcec.0.X.enc-count` | `X.enc.counts` |
| `lcec.0.X.enc-raw-count` | `X.enc.raw-count` |
| `lcec.0.X.enc-index-c-enable` | `X.enc.index-enable` |
| `lcec.0.X.enc-reset` | `X.enc.reset` |
| `lcec.0.X.enc-pos-scale` | `X.enc.pos-scale` (parameter: `setp`) |
| `lcec.0.X.enc-index-ext-pos-enable` | `X.enc.latch-enable-pos` (sets `latch-pos`, does not reset `pos`) |

lcec's EL5101 driver mapped the old (non-MDP) objects at `0x6000`/`0x7000`;
those are not handled here.

### Serial channels

Status: first version (2026-11-15), not tried on a terminal: we have none.

- Tried 2026-11-16 on a real bus against a slave of our own that behaves as an
  EL6021 (bytes and mb2hal over a real wire, 2400 to 115200 baud; see
  [measurements.md](measurements.md#serial-channel-on-the-easercat-3000-as-an-el6021-2026-11-16)). That shows the function, the port and the
  settings at work, not that Beckhoff's manual was read right.
- Built from Beckhoff's manual (EL600x, EL602x 6.2.0) and ESI files.
- The handshake, the function and the port are tested against a simulated
  terminal (component/tests/sim_el60xx.c), with libmodbus, and mb2hal in halrun
  (`scripts/serial-mb2hal-test`), talking Modbus RTU through the port to a
  simulated slave.

Beckhoff's serial terminals (EL6001 RS232, EL6002 two channels, EL6021
RS422/RS485, EL6022 two channels) move bytes in windows of the process data with
a handshake. A serial channel does that handshake and gives the bytes to a
serial port on the computer, so that a program such as `mb2hal` (Modbus RTU to a
VFD) uses the terminal as it would use `/dev/ttyUSB0`.

A channel is two PDOs, which the channel owns completely (none of their entries
gets a pin): the output PDO is a control byte, an output length and the data
bytes; the input PDO a status byte, an input length and the data bytes. On an
EL6021 these are 0x1602/0x1A02 (the default: a 16-bit control word and 22 data
bytes) or 0x1604/0x1A04 (the same bytes, the control bits as single entries);
newer revisions choose them as "Standard 22 Byte (MDP 600)". The larger windows
of "Standard 50 Word" and "Standard 98 Byte" are not handled (22 data bytes at
most), nor the 3 and 5 byte "Legacy" sets.

EtherCAT Setup proposes a channel for each such pair of PDOs (one on an
EL6001/EL6021, two on an EL6002/EL6022, named `port` or `port-1`, `port-2`),
with the port `/dev/ttyECAT<position>` (`-1`, `-2`) at 9600 8N1: set the baud
rate and frame to the device's on the window's *Serial ports* card (which also
sets half duplex for RS485 and gives the lines for mb2hal's INI file).

#### Pins (serial)

| Pin | | |
|---|---|---|
| `<slave>.<name>.state` | uint out | 0 no process data, 1 writing settings, 2 init, 3 ready |
| `<slave>.<name>.tx-bytes`, `.rx-bytes` | uint out | bytes the terminal has taken to send, and given |
| `<slave>.<name>.parity-errors`, `.framing-errors`, `.overrun-errors` | uint out | counted from the status bits |
| `<slave>.<name>.buffer-full` | uint out | times the terminal's receive buffer was full (SW.3; what comes then is lost) |
| `<slave>.<name>.baud` | uint out | the baud rate the terminal has |
| `<slave>.<name>.burst-timeouts` | uint out | with `send-continuous`: buffers the terminal did not confirm in time (0x8000:04 not taken?); sending goes on |
| `<slave>.<name>.settings-error` | bool out | the last change of settings could not be written |
| `<slave>.<name>.port-open` | bool out | a program has the port open |

#### The port

When `ecat` is loaded, each channel gets a pty, and its `port` becomes a
symbolic link to it (`/dev/ttyECAT0 -> /dev/pts/3`; the pty belongs to the user
LinuxCNC runs as); the link is removed when `ecat` is unloaded. A program opens
the port as any serial port. For mb2hal:

```ini
[MB2HAL_INIT]
...
[TRANSACTION_00]
LINK_TYPE=serial
SERIAL_PORT=/dev/ttyECAT0
SERIAL_BAUD=19200
SERIAL_BITS=8
SERIAL_PARITY=even
SERIAL_STOP=1
...
```

- The baud rate the program sets is written to the terminal before what the
  program writes after it is sent; so are its stop bits. A rate the terminal
  does not have is refused with a message, and the terminal keeps its rate.
  (12000 and 14400 can only come from the *Serial ports* card: a program cannot
  set them on a port.)
- Parity and data bits come from the frame on the *Serial ports* card: a pty
  does not pass them on. The terminal makes the parity on the wire itself.
  - Give the frame the device's setting. mb2hal's `SERIAL_PARITY` and
    `SERIAL_BITS` must say the same: the HAL check warns when they differ
    ([Checking the HAL files](#checking-the-hal-files)).
  - Modbus RTU often uses 8E1.
- What the terminal receives while no program has the port open is dropped.
- A path that exists and is not a link to a pty (a real `/dev/ttyS0`, a file) is
  never replaced: `ecat` does not load. A link left by an `ecat` that did not
  stop is replaced.
- Modem lines (RTS, DTR, CTS) are not on the port: the EL6021 has none, and the
  EL6001 uses RTS/CTS itself when its setting says so.

#### Behaviour (serial)

- At start, and when the bus comes back, the channel makes an init (the terminal
  empties its buffers and starts the handshake from the beginning).
- Bytes are sent window by window, each when the terminal has taken the one
  before, and never more than the terminal's send buffer (128 bytes) holds: the
  terminal takes every window and loses what does not fit (Beckhoff's manual),
  so the channel reckons how much the terminal still has to send at the baud
  rate. Received bytes are taken only when there is room for them on the
  computer's side, so none are lost there (the terminal keeps them meanwhile,
  864 bytes; after that it loses them).
- 22 bytes can go each way every second cycle at most: about 11 bytes per ms at
  a 1 ms servo period, which keeps up with 115200 baud (11.5 bytes per ms at
  8N1) only just. A Modbus RTU frame longer than 22 bytes then goes out in
  windows; at 115200 baud there may be a short pause between them on the wire
  (the terminal sends what it has as soon as it has it).
  - *Send continuous* on the *Serial ports* card avoids that: the windows fill
    the terminal's buffer without anything going out. When the program's bytes
    are all in (or 128 bytes), a rising edge of control bit 3 sends them as a
    whole; the terminal sets status bit 2 when they are out, and the channel
    then drops bit 3.
  - A frame of more than 128 bytes goes out in parts.
  - At 38400 baud and below the terminal's buffer does not run empty within a
    frame either way.
  - Tested against the simulated terminal: at 115200 baud, 40 Modbus write
    requests of 49 bytes had 39 pauses without it, none with it.
- New settings asked for while running are written once the bytes queued before
  them have left the terminal, followed by an init; after a power cycle of the
  slave, the master writes the configured settings, and the channel writes the
  ones asked for since again.

### Analog inputs and outputs

Analog terminals that follow ETG.5001 (Beckhoff EL3xxx inputs, EL4xxx outputs,
and others laid out the same way) need no profile and no C code. EtherCAT Setup
proposes them as `generic` slaves whose values are float pins in the terminal's
unit: the value is a float pin (`value`) scaled from the range, and the status
bits are bit pins.

#### The range

The value of a channel (`0x6nn0:11` for inputs, `0x7nn0:11` for outputs, 16
bits) has its full scale `0x7FFF` at the top of the measuring range. The range
is taken from the device's name, as the slave or its ESI file gives it:
`+/-10V`, `±75 mV`, `0-10V`, `4..20 mA`. Then:

| Range | Raw 0 | Raw 0x7FFF | `scale` (input) | `offset` (input) |
|---|---|---|---|---|
| ±10 V | 0 V | 10 V | 10/32767 | 0 |
| 0..10 V | 0 V | 10 V | 10/32767 | 0 |
| 4..20 mA | 4 mA | 20 mA | 16/32767 | 4 |

An input pin is `raw * scale + offset`. An output is written as `(pin + offset) *
scale`, so an output's `scale` is the inverse (32767/10 for 0..10 V) and its
`offset` the negative low end (-4 for 4..20 mA). The program writes both.

A terminal whose name has no range (temperature terminals, for example, which
report 0.1 °C per count) keeps a `sint` pin in raw counts, with a note. Change
`hal-type` to `real` and set `scale` by hand, or leave it.

#### Status and settings

The status bits (`underrange`, `overrange`, `limit-1`, `limit-2`, `error`, ...)
are bit pins under their own names. Connect `error` to whatever must stop when
the signal is lost, such as the THC's enable.

The channel settings `0x8nn0` (filter, user scaling, presentation) are offered
as settings rows with their dictionary names. A terminal with user scaling
enabled (`0x8nn0:01`) reports scaled raw values; the pin's `scale` must then be
set to match.

#### Not yet

- Tried with unit tests only, not on a terminal.
- Ranges come from the name. Where the name has none, a [device
  file](#device-files) can give the value's pin its `scale` and `offset` under
  `pins`.

### Stepper and DC motor terminals

Stepper terminals such as the Beckhoff EL7031, EL7041, EL7041-0052 and EP7041,
and DC motor terminals such as the EL7342, are handled as ordinary `generic`
slaves: no profile and no code of their own. EtherCAT Setup proposes a pin for
each object, named after it (`enable`, `reset`, `reduce-torque`, `velocity`,
`ready-to-enable`, `error`, ...).

What is special about a product goes into a [device file](#device-files). The
EL7041 has one, `beckhoff-el7041.yaml`, which gives:

| Object | Pin | |
|---|---|---|
| `0x7010:01` Enable | `enable` (bit, in) | The output stage is on while true. |
| `0x7010:02` Reset | `reset` (bit, in) | A rising edge clears an error. |
| `0x7010:03` Reduce torque | `reduce-torque` (bit, in) | The reduced current (`0x8010:02`) while true. |
| `0x7010:21` Velocity | `velocity` (float, in) | Velocity interface: -1..1 of the speed range. |
| `0x6010:04` Error | `error` (bit, out) | |

and HAL lines that reset an error when `enable` comes on again (below). For
another terminal, copy that file, change `match` and the objects, and put it in
`~/.config/ecatsetup/devices/`: its pins and notes are read, its HAL lines are
not (they come only with the program; write them in a HAL file of your own).
Without a device file, the velocity is a `sint` pin in raw values (±32767).

`nn` is the channel: the EL7041's motor is `0x7010`/`0x6010`, its encoder
`0x7000`/`0x6000`. The encoder channel is handled by the [encoder
function](#encoder-channels) when its counter and latch C are mapped.

With the device file, the velocity pin has `scale: 32767`: 1.0 is the top of the
speed range set in `0x8nn2:05` (0: 1000, 1: 2000, 2: 4000, 3: 8000, 4: 16000, 5:
32000 full steps per second). The terminal holds the written value within
±32767.

#### Settings (stepper)

The channel settings `0x8nn0` (motor: maximum and reduced current in mA, nominal
voltage, coil resistance, full steps, encoder increments, ...) and `0x8nn2`
(features: operation mode, speed range, feedback, microsteps, ...) are offered
as settings with their dictionary names. Take the motor's values from its data
sheet and the units from the terminal's documentation.

The operation mode `0x8nn2:01` chooses the interface: the default (automatic)
follows the process data mapped; 3 is the position interface (EL7031,
EL7041-0052 with `0x7nn0:11`).

#### A joint with the velocity interface

The terminal runs at a velocity; a PID closes the position loop on the encoder
(or on the terminal's internal microstep counter when `0x8nn2:08`, feedback, is
off):

```
loadrt pid names=pid.x
addf pid.x.do-pid-calcs servo-thread

setp x-stm.enc.pos-scale 800          # counts per mm
setp pid.x.Pgain 50
setp pid.x.FF1 0.01                   # 1 / (mm/s at velocity 1.0)
setp pid.x.maxoutput 1.0

net x-pos-cmd  joint.0.motor-pos-cmd => pid.x.command
net x-pos-fb   x-stm.enc.pos         => pid.x.feedback joint.0.motor-pos-fb
net x-vel      pid.x.output          => x-stm.velocity
net x-enable   joint.0.amp-enable-out => pid.x.enable x-stm.enable
net x-fault    x-stm.error           => joint.0.amp-fault-in
```

`FF1` is the inverse of the velocity at 1.0: with a 4000 full steps/s range, a
200-step motor and a 5 mm lead, 1.0 is 100 mm/s, so `FF1` is 0.01.

#### A joint with the position interface

The position pin is a raw `sint` in microsteps. On the *Process data* card, make
it a float pin (HAL type `real`) with the scale in microsteps per mm (6400,
say), and connect it:

```
net x-pos-cmd joint.0.motor-pos-cmd => x-stm.position joint.0.motor-pos-fb
net x-enable  joint.0.amp-enable-out => x-stm.enable
```

The terminal reports no position back in this interface, so the command is the
feedback, as with lcec's el70x1 driver.

#### From lcec (stepper)

Importing an lcec XML file translates the stepper drivers' `modParam`s into
settings ([lcec translations](reference.md#lcec-translations)):

| lcec type | modParams |
|---|---|
| `EL7041`, `EL7041-1000`, `EP7041` | `maxCurrent`, `reducedCurrent` (A, written as mA), `nominalVoltage`, `coilResistance`, `motorEMF` (×1000, as lcec wrote them), `motorFullsteps`, `encoderIncrements`, `startVelocity`, `driveOnDelay`, `driveOffDelay`, `maxSpeed` (1000..32000 → 0..5), `encoder` (0x8012:08), `microsteps` (1..64 → 0..6) |
| `EL7031`, `EL7041-0052` | `maxCurrent`, `redCurrent`, `nomVoltage`, `coilRes`, `motorEMF` (as given), and `0x8012:01 = 3` (position interface), which the driver always set |

Others, such as `kp` and `ki`, get a note. lcec's EL7041 driver had no `break`
after `motorEMF` and the cases after it, so a `motorEMF` there was also written
into `motorFullsteps`, `encoderIncrements` and the following objects; the import
writes each value only into its own object. The pins differ from lcec's
(`enable` instead of `srv-enable`, and so on): the HAL files must be changed.

#### Resetting an error

lcec's EL7041 driver pulsed `reset` when `enable` came on again after an error.
The device file does the same in HAL: when the configuration is written into
LinuxCNC, `ecatsetup.hal` gets, for a terminal `x-stm`,

```
loadrt and2 names=x-stm-auto-reset
loadrt edge names=x-stm-enable-edge
addf x-stm-enable-edge servo-thread
addf x-stm-auto-reset servo-thread
...
setp x-stm-enable-edge.in-edge FALSE
setp x-stm-enable-edge.out-width-ns 10000000
net x-enable => x-stm-enable-edge.in
net x-stm-enable-rise x-stm-enable-edge.out => x-stm-auto-reset.in0
net x-stm-error x-stm.error
net x-stm-error => x-stm-auto-reset.in1
net x-stm-reset x-stm-auto-reset.out => x-stm.reset
```

The lines are left out, with a note, when nothing drives `enable` yet, when your
HAL files connect `reset` themselves, or when they load `edge` or `and2` (HAL
loads a component once).

#### Not yet (stepper)

- Tried with unit tests only, not on a terminal.
- Writing a joint to a stepper terminal is not in *LinuxCNC*; connect it in your
  HAL files as above.

### Network over EoE (status)

- EoE needs the master package 1.4 (uspace-v1.4) or later, which carries the
  Ethernet frames in the cyclic frames, keeps a slave's SDO responses apart from
  them and sets the host's address. With 1.3 and earlier the master's log says
  "No EoE processing because of missing callbacks!", the device is silent, a
  slave with settings may not reach OP, and for the host's address `ecat` prints
  that this master cannot set it ([design.md](design.md#eoe)).
- Tried on one slave, an EaserCAT 3000 with SOES and lwIP, without motion
  ([design.md](design.md#eoe)): ping, a web page and SDO reads while
  the bus was in OP, about 0.5 Mbit/s each way at 1 ms, no change in the servo
  thread's jitter; then in LinuxCNC with traffic while the machine homed and
  jogged. Not tried on a bought device, nor with two EoE slaves. A step-by-step
  guide: [A device's web page over EoE](#a-devices-web-page-over-eoe).

### Modular devices

Most EtherCAT I/O is modular in a way that needs nothing special: an EK1100
coupler with terminals is one slave per terminal on the bus, and each terminal
is configured on its own.

The harder case is one slave with modules in slots behind it, such as a coupler
from another vendor with I/O modules, or a box with plug-in cards (ETG.5001
"modular device"). Its process data depends on which modules are in it. Support
is **best effort** for now; reports from users with such devices will decide
what comes next.

What EtherCAT Setup does:

- When the slave has them, it reads the modules the slave detects (`0xF050`,
  Detected Module Ident List) and those it is configured for (`0xF030`,
  Configured Module Ident List).
- With an ESI file that describes its slots (`Slots` and `Modules`), the
  modules' PDOs come from there: each module the slave detects is put in the
  slot that takes it, and the indexes the file marks `DependOnSlot` move by the
  slot's number (counted from 0) times the slot increment (`SlotPdoIncrement`
  for PDOs, `SlotIndexIncrement` for entries and InitCmds; a slot's own
  increment over the device's), `DependOnSlotGroup` ones by the slot group. The
  modules' InitCmds are rows on the *InitCmds* card as the device's own are, and
  where the file asks for it (`DownloadModuleIdentList`) the configured list
  `0xF030` is written at start (count 0, the idents, the count). A module that
  fits no slot, or is not in the file, is named in the notes.
- Without such an ESI file the process data is taken **as the slave maps it
  now**, from its SII and CoE: a coupler that maps its modules by itself works.
- The detected modules are kept in the configuration, so that EtherCAT Setup
  notices a change; the `ecat` component does not read them.
- A note says when `0xF030` differs from `0xF050`: some devices refuse OP until
  the configured list matches the modules in them. Write `0xF030` with the
  vendor's tool, or as settings (one row per subindex), and read the bus again.
- When the modules on the bus differ from the configuration (a module added,
  removed or swapped), *Update the file from the bus* and the check say so:
  propose that slave again, since its process data depends on the modules.

Not yet:

- Tried on no device that needs slots (built and unit-tested from ESI files,
  2026-11-21); slot numbers counted from 0 are not confirmed.
- The `ecat` component's start check compares slaves, not modules.

## Real-time timing

The *Real-time* tab checks whether the computer keeps time well enough for the
machine, for any LinuxCNC computer (EtherCAT, Mesa Ethernet, a parallel port):
how late the real-time threads start, what comes with the late cycles, and what
to change. "Fast enough" is always for a servo period, and a longer period is
the simplest cure for most of what makes a computer too slow, so the top card is
about the period: **Servo period check**.

- It needs *+ EtherCAT* beside the title (ecat in LinuxCNC, best with a G-code
  program running, or the workbench: it measures ecat's send time and the
  frames); otherwise its *Measure* is grey, and its tooltip says what is
  missing.
- With LinuxCNC and ecat running, its *Measure* tests the period beside the
  machine with load in steps ([Servo period check](#servo-period-check)); the
  latest test stays shown, with its time, until the next.
- Without one it answers from the threads' measurement: *Suitable*, *Suitable,
  with less margin* or *Not reliable*, with how much of the slowest thread's
  cycle was left and whether EtherCAT frames came back every cycle.

**Thread latency** below is the diagnosis. Use it when the period does not suit
and a longer one does not help (a network card whose interrupt has no thread, a
kernel without PREEMPT_RT, the wrong CPU for the interrupts, a bus fault), when
you want to keep a short period, and for I/O other than ecat (Mesa, a parallel
port).

- With *Measure and change* it leads through the work in steps (*Procedure*:
  every step in order, the ones done ticked, the present one marked; the check
  moves on by itself, the steps are not buttons), and says when it is done.
- *Measure only* changes nothing; the choice of mode sits beside the findings.
- What a run's length can prove (fewer than so many spikes per hour) is the
  tooltip of *Duration*.
- When a run is done, a few lines under *Measure* sum it up: per thread how much
  of the period is left and how late it started, better or worse than the run
  before, and how many findings there are, which can be tried at once and which
  has the most to gain. *Findings* and *Full result* lead to the rest.

![The Real-time tab: the servo period test on top, after two baseline runs, with Measure and change on](images/gui-timing.png)

**What it needs.** A PREEMPT_RT kernel and LinuxCNC (2.9 or 2.10); ecat's
EtherCAT component is not needed. The package recommends two programs that apt
installs with it; when one is missing the check says so:

- `stress-ng` for the loads *stress-ng* and *stress-ng incl. cache* (`sudo apt
  install stress-ng`);
- `ethtool` to read the network cards' interrupt coalescing (`rx-usecs`) and
  Energy Efficient Ethernet (`sudo apt install ethtool`).

Optional: `rtla` (package `rtla`) for *Root (sudo)*, and sudo without a password
for *Try* (otherwise the window shows the commands for a terminal).

**Choose the machine's INI file**, even when LinuxCNC is not running (File >
Open the INI file..., or `--ini`). The check learns the threads, the servo
period, the I/O (Mesa Ethernet, EtherCAT, a parallel port) and the I/O's network
card from it and its HAL files.

Without it the rules about that card (its interrupt, coalescing, EEE, the LAN on
the same card) cannot look at it, and a quiet list then says nothing about the
card. The card is found from the *Master* page's network card, or for `hm2_eth`
from the card whose address range holds `board_ip`: the computer's line *The
I/O's network card* shows which.

1. **Inventory.** Read when the tab is first shown, and summed up in one line at
   the bottom of the page (*System inventory*).
   - *Show all* lists every fact: the kernel, isolated CPUs, frequency, idle
     states, where every interrupt goes, the network cards, the graphics, the
     BIOS, the INI's threads and the I/O.
   - Hover over a value to see where it was read.
   - *Re-read* after a change made elsewhere.
2. **Baseline: measure twice the same way.** What runs meanwhile is shown beside
   the page title ([The measuring state](#the-measuring-state)): beside a
   running HAL (LinuxCNC or the workbench: run the machine as usual meanwhile;
   nothing that talks to your I/O card is loaded), or the INI's threads alone in
   halrun when no HAL runs.
   - *Load*: *Current use*, *Idle*, *stress-ng* (`stress-ng` keeping the CPUs,
     memory and disk busy), or *stress-ng incl. cache* (the same and
     `stress-ng`'s cache stressor, which empties the caches the cores share).
     The cache load is a worst case that ordinary use hardly reaches: on our
     N100 it alone made 20 to 120 EtherCAT frames a minute come back just after
     the cycle, with the card's interrupt on the isolated CPU, where the other
     load made none.
   - The package recommends `stress-ng`. When it is missing the page says so
     under *Load* and *Measure* does not start: `sudo apt install stress-ng`.
   - *Duration*: the line under it says what a run of that length can show ("no
     spike in 15 min means fewer than 12 per hour").
   - *Root (sudo)* counts SMIs and runs `rtla timerlat` (only when sudo needs no
     password; otherwise use the command line).
   - Beside a running HAL with ecat (LinuxCNC, or the workbench) the run also
     counts the **EtherCAT frames**: the cycles with a wrong working counter (a
     frame late or lost), the frames lost, and the turn-around once a second. A
     tried change is judged by them too (halved is better).
   - A network card that lost its link during the run is named (the kernel's
     count of link losses), since no frame comes back while it is down.
   - The threads alone in halrun send no frames: the run says so.
   - *EtherCAT frame round trip* adds a figure of how long each frame takes to
     come back ([The frames' round trip](#the-frames-round-trip)).

   The two runs show how much the numbers move by chance: a later change counts
   as better or worse only by more than that. From then on the state, load and
   length stay the baseline's (*New baseline* to change them; *Root (sudo)* then
   says *locked by baseline*).
3. **Findings**, most to gain first, each with what was seen, why it matters,
   what to do, the risk and cost, how to check it, how to undo it, where the
   knowledge comes from and whether we have seen it on our own computers. A late
   cycle that came with a counter no rule knows is listed as such; what the
   rules look at is listed below ([What the check looks
   at](#what-the-check-looks-at)).
4. **Change.** The page has two modes, a switch beside the page title: *Measure
   only* changes nothing; *Measure and change (sudo)* also lets you try changes
   (it asks first).
   - There, press *Try* on a run-time change (with *Measure only* the button is
     there but greyed out). It shows the command and asks again.
   - A run-time change never needs a restart: *Undo* takes it back at once, and
     a restart takes it back too.
   - The change then stays at the top of the findings as *On trial*, with *Undo*
     and *Keep* beside it. Its commands run as root with sudo and the change is
     logged.
   - If sudo needs a password, the window shows the commands for a terminal and
     you press *I ran it* when done.
   - Kernel parameters, the BIOS and advice are for you to do (a restart).
5. **Verification**: measure again, the same way. *Latest run* says better,
   worse or no change against the run before, with the noise taken into account.
   Then *Keep change* or *Undo change*.
6. Back to the findings, until the status line says *Done* (at least half the
   period left and nothing of high gain), or nothing is left that it can change
   at run time.
7. **Manual changes.** A kept change lasts until the next restart: EtherCAT
   Setup changes nothing that lasts. *Manual changes (GRUB, sysctl, BIOS)...*
   (top of *Findings*) shows a list to save or copy, made from the changes you
   kept and the findings not yet done, in the forms that last, one group per
   edit:
   - the kernel parameters as one new `GRUB_CMDLINE_LINUX_DEFAULT` line (your
     present line from `/etc/default/grub` with them put in; one of the same
     name, such as `isolcpus=3`, is replaced), with the backup, `update-grub`
     and what to do if the computer does not start;
   - sysctl settings (`/etc/sysctl.d/90-ecatsetup-rt.conf`);
   - kernel module options (`/etc/modprobe.d/ecatsetup-rt.conf`);
   - the run-time commands that have no other lasting form as a start-up service
     (`ecatsetup-rt.service`, the whole unit file written out);
   - commands to run once (`systemctl disable irqbalance`);
   - files (NetworkManager leaving the I/O card alone);
   - other commands;
   - the BIOS and advice.

   Each group says how to take it back. A finding not tried yet is marked so:
   try it first. Make one group at a time and measure again; `ecatsetup
   --rt-todo [FILE]` writes the same.

*Change log* lists every change already made (from the window or the command
line) with its state: tried, kept or undone (taken back). The changes still to
try are the findings; *Undo selected* takes one back.

- Everything is in `~/.local/state/ecatsetup/rt-changes.yaml`.
- `rt-undo.sh` beside it has the undo commands of what is still in force, newest
  first, to read and run (`sudo sh ~/.local/state/ecatsetup/rt-undo.sh`).
- Run-time changes are gone after a restart anyway.
- *Save report...* writes one file with the computer, every run, the changes and
  their measurements, the findings and what was done in order: what to send when
  asking for help with timing.

### The measuring state

Beside the page title, three columns say what runs while the computer is
measured, each adding one thing to the one before, so that two runs in
neighbouring states show where a cause is:

- **Computer + LinuxCNC**: always there; with nothing else, the INI's threads
  are measured alone in halrun.
- **+ NIC**: a master holds the network card. *✓ Master (idle)* when the idle
  master runs: the IgH master's idle phase, with no program using it, the slaves
  in PREOP and only a few frames a second (not one every cycle); else the blue
  *Start master (idle)*. The kernel master is named instead: ecat needs the
  userspace master (stop `ethercat.service` first).
- **+ EtherCAT**: ecat runs in a HAL and exchanges cyclic process data, a frame
  every servo cycle; measured beside it, with the EtherCAT frames and their
  round trip.
  - *✓ Master (cyclic) · configuration* or *· LinuxCNC* (amber when not all
    slaves are in OP: the working counter and the sync are then not judged).
  - Else the blue *Start master (cyclic)*: the master with this configuration in
    halrun (the workbench), without LinuxCNC.
  - LinuxCNC is never started from here: start it with this configuration
    yourself. A LinuxCNC without ecat is named; close it for the workbench.

Nothing is stopped. Every run records its state (shown in its first line), and a
baseline keeps it: *Measure* waits until the same state holds again, or *New
baseline*.

### What the check looks at

Each finding comes from a rule in a catalogue shipped with the package
(`ecatsetup/rtrules/*.yaml`, one file per area; a rule with the same `id` in
`~/.config/ecatsetup/rtrules/` replaces the shipped one). A rule speaks only on
its evidence: what the computer is, or what came with the late cycles.

| Area | What it looks at |
|---|---|
| Kernel | PREEMPT_RT, a virtual machine; isolated CPUs (`isolcpus`): none, one isolated but used by no real-time thread and not sharing its core (`isolcpus=1,2,3` with the threads on 3 and 1 its sibling: `isolcpus=1,3` frees CPU 2 for the rest), the `managed_irq` flag; `irqaffinity`, irqbalance; `nohz_full`, `rcu_nocbs`; memory statistics, timer migration, transparent huge pages; signals between CPUs (RES, CAL, TLB, IWI) that came with late cycles |
| Processor | hyperthread sibling not isolated, deep idle states, frequency governor, turbo, heat throttling, battery, SMIs (as root); the caches the real-time CPU shares with the other CPUs and whether the processor can divide them (CAT) or limit the others' memory bandwidth (MBA), as a finding at a servo period of 250 us or less or with more than half of the period used (see [Servo period check](#servo-period-check)) |
| Devices | interrupts on the real-time CPU (USB, wireless, any other), ACPI GPE storms, Intel graphics power states, sound card and NVMe power saving, PCIe ASPM |
| Network | the I/O card's interrupt on the real-time CPU (EtherCAT: *Network card's interrupts*; Mesa: moved at run time), EtherCAT's card handling its frames at normal priority (its interrupt without a thread, no isolated CPU), the frames' round trip (frames back later than a cycle while the bus itself is quick: the computer held them; a bus that takes much of the cycle on the wire), the I/O card losing its link during the run, the turn-around (beside a running HAL with ecat: *1 cycle* would fit, from when the read began, the frame was sent and the margins; with *1 cycle* chosen, input frames late in more than 0.1 % of the cycles, or 2 cycles measured), the slaves' own times around SYNC0 taking more than half the cycle, coalescing (`rx-usecs`) on a Mesa card, EEE on the I/O card, the I/O card also carrying the LAN, NetworkManager on the Mesa card, Realtek r8169 with Mesa, ethtool missing |
| LinuxCNC | too little of the period left, a HAL function taking much of it, a tight base thread, measured without load |

The same from a terminal: `ecatsetup --rt-check <machine>.ini --improve`
measures twice, then offers the run-time changes one at a time, measures again
and asks whether to keep each ([Command line](#command-line)).

Tried 2026-11-17: on our N100 (threads only at 1 ms under `stress-ng`: turbo off
by `--improve`, measured again, no change beyond the noise, undone); on turner,
one kernel parameter at a time taken away and found again; and by a user alone
on a Mesa Ethernet computer with LinuxCNC 2.9.4, from the window only. That test
gave the stress-ng and ethtool messages and the rules for unused isolated CPUs
and the Mesa card's interrupt.

### The frames' round trip

With *EtherCAT frame round trip* ticked (under *Measure*; beside a running HAL
with ecat only: LinuxCNC, or the workbench), the EtherCAT master stamps every
frame during the run and *Latest run* shows a figure: for each frame the time
from when the master sent it until its answer was back, as the share of frames
per microsecond on a logarithmic scale, with the cycle as a dashed line, and
which run it is (when, the load, how long) above it. The scale is two cycles
wide unless a frame came later, so that runs at one period compare at a glance.

![The round trip of a Realtek card with r8169, its interrupt not on the isolated CPU: a long tail past the cycle](images/gui-roundtrip.png)

Two times:

- **Computer** (send → answer received): from the master's send until the answer
  reached the computer's receive path. It holds the bus and the time the answer
  waited in the computer: a long tail to the right, past the cycle, is frames
  the computer held back (the card's interrupt or the kernel's receive path; see
  [A card whose interrupt has no
  thread](#a-card-whose-interrupt-has-no-thread)).
- **Wire** (NIC stamps: cables + slaves): from the network card sending the
  frame until it received the answer, by the card's own clock: the slaves and
  the cables alone. On the plasma cutter's bus (five slaves) it is 7 us.
  - It needs the raw transport and a card that stamps frames, such as Intel's
    igc. With the XDP transports and on Realtek cards only the time to the
    computer is measured.
  - The legend says which of the two it was: the transport the master runs is
    read from its command line (`-t`).
  - For the wire time with XDP, stop LinuxCNC and start the master again without
    `-t xdp-native` (raw then also measures raw's own receive path, not XDP's).

A frame later than a cycle is read by the master one cycle late: a wrong working
counter. The figure shows how close the others came, which the count of bad
cycles does not.

- Nothing on the network card or in the kernel is switched for the measurement
  (the master prepares the stamps when it starts), so it can run beside a
  machine that runs.
- It needs the EtherCAT master (linuxcnc-ethercat-uspace) 1.8 or newer; with an
  older one the run says so.
- Hover over the figure for the frames of a bin.
- The run's text has the figures too (frames, median, 99.99 %, the longest, the
  frames later than a cycle), and the findings use them.

From a terminal, beside any running master:

```
ethercat-uspace roundtrip start
ethercat-uspace roundtrip show     # or: bins (one line per microsecond)
ethercat-uspace roundtrip stop
```

### Servo period check

*Servo period check* (the top of the *Real-time* tab) answers whether the servo
period LinuxCNC runs now suits this computer, with this bus and your LinuxCNC
configuration, and estimates a longer or a shorter one.

1. Start LinuxCNC as usual and, best, run a G-code program: what LinuxCNC does
   in a cycle while the machine moves is part of what is measured.
2. Check the card's *Target* line: it names the configuration it measures beside
   (the INI's `[EMC]MACHINE` and its path, from the running LinuxCNC). With no
   LinuxCNC running it says so and the card is grey until one starts.
3. Choose the *Loads* and the *Duration per load*, then *Measure*.

For each of the loads in turn (30 s, 1 or 2 minutes each) it reads how late in
the cycle ecat sent its frame at the latest (`ecat.N.send-offset-max`, set to 0
at the start of each load), the lost cycles and how much of the time the machine
moved:

1. *None*: no added load;
2. memory load: `stress-ng --stream` on the CPUs that are not isolated
   (*Memory*; can be left out);
3. memory and graphics load: the same with `glxgears`, whose spinning gears
   **cover the whole screen** for the step and close by itself at its end or at
   the first lost cycle (*Memory + graphics*; can be left out; skipped without a
   screen or without the `mesa-utils` package). It is harder than a browser with
   moving pages, on purpose.

What decides is whether cycles are lost at the period LinuxCNC runs now. With no
added load and no lost cycle, the period suits a computer that only runs
LinuxCNC while the machine works. The two loads say what other programs would
do: where cycles are lost with them, keep such programs (a browser with moving
pages, video) off the computer while it works, or choose a longer period. A
result on the plasma cutter (N100, 125 us):

```
125 µs: no lost cycles without added load.
With memory and graphics load (stress-ng stream, glxgears): cycles lost at 125 µs. With such programs running beside the machine (browser, video): estimated minimum 224 µs; verify by measuring at that period.
Set in [EMCMOT]SERVO_PERIOD (INI file).

Load               Lost cycles  Max send time  Motion  Est. cycle need  Min. period (25 % margin)
None               none         69 µs          65 %    162 µs           217 µs
Memory             none         76 µs          57 %    169 µs           226 µs
Memory + graphics  1            75 µs          55 %    168 µs           224 µs                     load stopped at the first lost cycle

Round trip max 93 µs (all loads). Need = max send time + round trip; min. period = need / 0.75.
Estimates above 125 µs without lost cycles: both maxima added as if in the same cycle, which is rare; lost cycles decide. Longer runs show rarer delays.
```

The window shows the same as a table, lost cycles in red and none in green.

The frames' round trip is measured too, its longest (the master 1.8 or newer;
otherwise 40 us is assumed and the result says so). Per load:

- *Est. cycle need* = *Max send time* + the longest round trip;
- *Min. period (25 % margin)* = the need divided by 0.75.

The sentences above the table use them for a longer period where cycles were
lost, or a shorter one where there is room. They are on the safe side, as the
two longest seldom come in the same cycle (above: 125 us held with no added load
where the estimate says 217 us): set the period and measure again there.

Nothing is changed: you choose the period and set it in the INI yourself. The
load is stopped at the first lost cycle, so that it does not stop a machine that
moves (a single lost cycle is held and only gives a message: see [Servo period
and performance](#servo-period-and-performance)). Measured with little motion,
the result says so (*Motion* in per cent): LinuxCNC's planner had little to do,
and the send times are too low.

Why memory: an isolated CPU keeps other programs and interrupts away, but it
still shares the caches and the memory with the other CPUs and the graphics. A
browser with animated pages can make the servo thread run tens of microseconds
longer, which matters at 125 us and not at 1 ms.

From a terminal: `ecatsetup --fastest-period [--rt-seconds 60]`. Each result is
kept in `~/.local/state/ecatsetup/period-runs/` (text and json).

### The master's own traffic at short periods

A few seconds after start the EtherCAT master reads every slave's object
dictionary by itself, and it sends SDOs (the window's, the start settings) in
the same frames as the process data. It may put only as much into a cycle as the
frames have time for: ecat tells it half the servo period.

With an older master (linuxcnc-ethercat-uspace before 1.9) it cannot be told and
assumes 4 ms. At a servo period of 125 us that gave over a hundred cycles with
the working counter zero about 3 s after every start (the plasma cutter, five
slaves), while the master read the dictionaries. A drive enabled in those
seconds is shut down; nothing is lost at 500 us or more.

### A card whose interrupt has no thread

On a PREEMPT_RT kernel every interrupt gets a thread of its own, at real-time
priority (`irq/<number>-<card>`, FIFO 50), unless the card's driver asks for
none. `r8169`, the driver of Realtek's RTL8111/8168 cards (common on the board
of an AMD computer), does.

The card's received frames are then handled in `ksoftirqd`, at normal priority,
on the CPUs the desktop uses. Now and then a frame is handled after the next
cycle has begun: the master reports *skipped*, *unmatched* and *timed-out*
datagrams, the working counter is zero, and the drives fall out of "Operation
enabled". The servo thread itself can be on time: a latency test does not show
it, as it sends no frames.

The *Real-time* tab (rule `ethercat-nic-softirq`), the Master page and the event
log's *What this means* say so. Measured on the plasma cutter's bus (three ECT60
and an I/O board, 500 us, raw transport, 60 s at rest and 120 s under
`stress-ng`, 2026-11-29), with the same bus on the computer's Intel card for
comparison:

| The Realtek card (r8169) | Bad cycles | Turn-around |
|---|---|---|
| Interrupts where the system put them | about 50 a second | often 3 |
| *Network card's interrupts* on a CPU that is not isolated | about 50 a second | often 3 |
| Threaded NAPI at FIFO 50, no isolated CPU (bare `halrun`) | 0.3 a second | 3 |
| The same, from the *Real-time* tab's *Try* beside the workbench (before: 10.8 a second) | none | 2 |
| *Network card's interrupts* on the CPU isolated for the servo thread | none | 2 |
| (the Intel card, igc, with `xdp-native`) | none | 2 |

What to do, in that order:

1. Isolate a CPU for the servo thread (the *Real-time* tab's kernel findings:
   `isolcpus`, `nohz_full`, `rcu_nocbs`) and set *Network card's interrupts* on
   the Master page to it.
2. Without an isolated CPU: threaded NAPI at real-time priority (both as root,
   until the next start):

   ```
   echo 1 > /sys/class/net/<card>/threaded
   chrt -f -p 50 <pid of the kernel thread napi/<card>-...>
   ```

   The finding's *Try* on the *Real-time* tab does it, and *Undo* takes it back.
   Measure beside the running HAL to see the frames before and after: far fewer
   bad cycles or none; once the turn-around became three cycles.
3. A driver whose interrupt is threaded: Realtek's own `r8168`, as Debian's
   `r8168-dkms` package (non-free). Its interrupt has a thread of its own at
   FIFO 50, so the frames are received in time wherever the interrupt is.
   - It has no XDP: use the raw transport.
   - Or use a card with an Intel chip (igb, igc), which can also do
     `xdp-native`.

#### r8169 and r8168 measured

The same Realtek card, the plasma cutter's bus without the test board (three
ECT60 and an I/O board), raw transport, 500 us, `isolcpus=3`, 60 s at rest and
120 s under `stress-ng --cpu 4 --vm 2 --io 2`, no drive enabled (2026-11-29).
The driver was changed at run time (`modprobe -r r8169; modprobe r8168`):

![r8169 and r8168: bad cycles](images/realtek-drivers.png)

The count of bad cycles shows only the frames that came too late. How close the
others came shows in each frame's round trip, from the moment it is sent to the
moment the kernel has received it back, taken with `tcpdump` on the card in the
same runs:

![Frame round trip with r8169 and r8168](images/realtek-roundtrip.png)

- None of them is a normal distribution: a narrow peak and a long tail to the
  right. The scale is logarithmic so that the tail shows; the dashed curve is
  the normal distribution with the same mean and spread, for comparison.
- r8169 with its interrupt on the desktop's CPUs: the tail runs flat out to 4
  ms. Every frame past the period's line is a bad cycle.
- r8169 with its interrupt on the isolated CPU: the tightest of the four, 70 us
  typical and 143 us at most under load.
- r8168: about 24 us slower at the median (93 us), but the tail stays under 300
  us wherever its interrupt is: at 500 us more than 200 us to spare.
- In both runs with the interrupt on CPU 3 the link to the first slave went down
  once for about 3 s (both drivers, only at rest). It was not seen without
  `tcpdump`, and its cause was not found; the starred values come from it.

#### With IgH's kernel master

The steps above are for the userspace master. With IgH's kernel master the
driver decides. Measured on the same bus, IgH 1.7.0, 250 us (2026-12-27).
"Read" is the time from the frame's send until its inputs are read; one cycle
needs it under about 60 us.

Intel i226, 50 s at rest:

| Driver | Turn-around 1 cycle | Turn-around 2 cycles |
|---|---|---|
| `ec_igc` | fits: read 38 us, at most 75 | no fault |
| `ec_generic` + igc | 95 % of the input frames late | 9 bad cycles |
| `ec_generic` + igc, tuned | fits: read 46 us, at most 85 | no fault |

Realtek RTL8111H, EEE off, 60 s at rest and 120 s under `stress-ng`; read
median and 99.99 %:

| Driver | Read (us) | Turn-around 1 cycle | Turn-around 2 cycles |
|---|---|---|---|
| `ec_r8169` | 44, 64 | fits, no fault | no fault |
| `ec_generic` + r8169 | 48, 144-200 | 949-3 210 bad cycles | 841-4 031 bad cycles |
| `ec_generic` + r8169, tuned | 50, 72 | fits, 1 bad cycle | no fault |
| `ec_generic` + r8168 | 50, 240-254 | does not fit: 1 % over 100 us | 31-82 bad cycles |
| `ec_generic` + r8168, tuned | 52, 126-130 | does not fit: 1 % over 100 us | no fault (once 9 941 bad cycles) |

- Untuned, r8168 gives far fewer bad cycles than r8169: its interrupt has a
  thread of its own. Tuned, both are clean at turn-around 2.
- Only r8169 fits turn-around 1: r8168 has a long tail.
- r8168 switches EEE on. EEE adds about 28 us to every frame (`ec_r8169`:
  read 72 us instead of 44). The setting stays in the card until it is
  powered off, also with another driver.

Choose:

- Intel i225/i226: `ec_igc`.
- Realtek RTL8111/8168: `ec_r8169`.
- `ec_generic` only when the card has no IgH driver. Tune it after each start:
  - the card's interrupt on the servo thread's CPU at FIFO 99 (r8168: its
    `irq/<n>-<card>` thread too);
  - Realtek: threaded NAPI (`echo 1 > /sys/class/net/<card>/threaded`), its
    `napi/<card>` thread on that CPU at FIFO 99;
  - igc: `ethtool -C <card> rx-usecs 0`.
- `ec_generic` with `r8168`: turn-around 2 cycles only. Switch EEE off:
  `ethtool --set-eee <card> eee off`.

#### Why the frames and the servo thread can share a CPU

With *Network card's interrupts* on the CPU isolated for the servo thread, the
two share that CPU. The servo thread runs at FIFO 98, above the reception
(r8169: `ksoftirqd`, normal priority; r8168: its interrupt thread, FIFO 50), so
a frame that comes back while the servo thread still runs waits until the thread
has finished. That does no harm because of the order within a cycle:

1. The servo thread wakes; ecat reads the previous cycle's answer and sends the
   next frame.
2. The frame comes back about 70-90 us later.
3. If the servo thread still runs (motion, kinematics), the reception waits for
   it, then runs at once: nothing else on that CPU competes.
4. The answer is needed only when the servo thread wakes again, a period after
   the start.

As long as the servo thread's work and the reception fit in the period, no frame
is late; when the thread alone does not fit, the period is too short whatever
the card. What the servo thread does feel is r8169's interrupt itself, which has
no thread and interrupts it for a few microseconds per frame: a little more
jitter in the thread (measured: 6.5 us a cycle on average with the interrupt
there, 5.1 us without; the CPU busy 4 % and 2 %).

On a CPU that is not isolated the reception competes with every ordinary program
at the same priority (the desktop, a compiler, `stress-ng`) and can wait for
milliseconds. On the isolated CPU it waits only for the servo thread: briefly,
and at a known moment.

## Event log and report

When something unexpected happens in LinuxCNC, the cause has often passed by the
time anyone looks. The `ecat` component therefore keeps a flight recorder: an
event log of the bus, written while LinuxCNC runs and kept after it stops.
EtherCAT Setup shows it and puts it, with everything else needed, into one
report file to attach when asking for help.

### The event log

The component records, with the time to the millisecond:

| Event | |
|---|---|
| ecat loaded, master activated, ecat unloading | The run's start, the start of cyclic operation (with the servo period), and the end. |
| link up, link DOWN | The network card's link. |
| slaves' states | All slaves' AL states together (INIT, PREOP, SAFEOP, OP), when they change. |
| slaves respond | How many slaves answer, when it changes. |
| working counter | complete, incomplete or zero: whether every slave exchanged its process data. Recorded at the cycle it changes. |
| slave N: state | A slave's AL state, `+ ERROR` when it reports an error (its AL status code is in the diagnosis). |
| slave N online / offline / operational | |
| DC sync check | The master's check that a slave's clock is within 10 us before SYNC0 starts. |
| drive fault | A CiA 402 drive's fault, with its error code (`0x603F`) as text. |
| the profile shut the drive down | The cia402 profile's `fault-reason` (watchdog, enable timeout, no valid process data, ...), see [cia402](#cia-402-drives). |
| take-down | An orderly stop began: LinuxCNC's shutdown (`ecat-take-down`) or the workbench's stop zeroes the outputs and takes the slaves to PREOP while process data still flows. |
| stop guard | The servo thread stopped: the guard takes the slaves to PREOP, and says whether they got there (or it gave up, with the states they were left in); or the servo thread runs again. |
| servo thread late | The guard sent a cycle for a servo thread more than a quarter period late (at most one line a second, with the number left out). |
| SYNC0 shift | `sync0-shift-ns: auto` chose a shift, with the turn-around in cycles. |
| DC clock at most N ns off, DC clock N ns off | Long-term monitoring of a DC slave: every 10 minutes its largest system time difference to the reference clock, and at once a difference beyond 1 us. |
| ... began to grow, ...: +N in 10 min | Long-term monitoring: a port's rx, phy or lost-link counter, the PDI or processing error counter, a watchdog counter, or `0x1C32:0B`/`:0C`, when it begins to grow after a quiet minute, and its growth every 10 minutes. |
| working counter not complete in N cycles | Long-term monitoring: the cycles in OP in the last 10 minutes whose working counter was zero or incomplete (frames lost or late). |
| master: frames lost ... | Long-term monitoring (master 1.7): frames the master sent that never came back, when they begin and their number every 10 minutes. A frame that comes back but not every slave processed shows as an incomplete working counter instead. |
| master: ... | The master's own messages (its log, up to level info), such as "EtherCAT WARNING 0-2: Slave seems not to support distributed clocks!" or an SDO abort while it configures a slave. Shown between the events at their time; one repeated right after itself is shown once, with the count. The master reads a slave's object dictionary up to each object's highest subindex, so an object with gaps in its subindexes (allowed; `0x1C32`/`0x1C33` have them) gives two warnings per gap: they are shown as one information line, "object dictionary: N subindexes of ... do not exist". |

Slave states are read once a second, as for the component's state pins; the
working counter, drive faults and the guard every cycle.

The log holds the last 4096 events and the master's last 512 messages in
`/dev/shm/ecat-events`; the run before is kept as `/dev/shm/ecat-events.prev`.
Both are gone after the computer restarts.

- Writing an event costs a few memory stores in the servo thread.
- The master's messages from before the log opens (the bus scan at the start)
  are not in it.
- A log written by an older `ecat` (before 0.16) has no messages of the master;
  it is still read.

The master's messages also go to `ecat`'s output, as before: the terminal of
`halrun`, the workbench's `halrun.log`, or LinuxCNC's print file (stdout; the
master's own default before was stderr).

After a cable break the master reads the whole bus again and every slave is
offline for a while, and the working counter shows zero or incomplete while the
slaves climb back to OP. The log shows these as information (with the reason),
not as errors, when the events before them explain them: a slave beyond the
number that respond is still reported offline.

A stop looks like a fault, too: the working counter drops as the slaves go to
PREOP, the last servo cycle comes late, and the master, closing, may report an
unmatched datagram or a failed state read. From the take-down on (or, with an
`ecat` older than that event, from the end of the run back over such events, at
most 3 s) these are information, marked *(at the stop)*; they do not mark the
*Diagnose* tab and *What this means* does not count them. A slave that goes to
an error state, a link down or a drive fault during the stop is still an error.

To see it:

- in the window: the *Diagnose* tab, *Event log*, newest first, refreshed every
  2 s; *This run* or *The run before*, and *Only this slave*. *This run* also
  has the idle master's messages of the window's session ("idle master: ...",
  see [Diagnose](#diagnose));
- on the command line: `ecatsetup --events` (this or the last run), `ecatsetup
  --events prev`; `ecatsetup --diagnose` shows each slave's messages from the
  master (from the latest run that has any) and ends with the last 20 events;
- in a terminal: `scripts/ecat-events-follow`, events and the master's messages
  as they come.

### What the event log means

When the log shows a known problem, the *Event log* card starts with a box *What
this means*: what the events mean in plain words and the problem's usual causes,
each judged against this computer:

| Mark | |
|---|---|
| likely | This computer has it (EEE on the EtherCAT card, say). What to do is under it. |
| possible | A known risk is there (a Realtek card whose interrupt could not be looked at), not proof. |
| not checked | Nothing here tells; under it, how to find out (the *Real-time* tab, *Examine all*). |
| ruled out | Checked, and it is not that. |

The likely causes come first. The judgement changes nothing and uses:

- the event log of the run shown;
- the EtherCAT masters on the computer;
- the computer as the [real-time check](#real-time-timing) reads it;
- the configuration's network card;
- after *Examine all*, the slaves' port error counters.

The same text is at the top of the [report](#the-report) and after `ecatsetup
--events`.

The first problem it knows (2026-11-18), from a user whose drives would not stay
enabled:

**Frames were lost or came back too late**: working counter zero while running
(not while the slaves come up), or the master's *skipped*, *unmatched* or
*timed-out* datagrams. In such a cycle no process data is exchanged and ecat
shuts every drive down (`fault-reason` 2): a drive reaches "Operation enabled"
and falls back at once.

Late frames are mostly timing or a second user of the card, seldom the cable.
The causes looked at:

- the servo thread late (ecat's *servo thread late* events, a turn-around of 3
  cycles);
- no PREEMPT_RT kernel, no isolated CPU;
- EEE on the card, or the card also carrying the LAN;
- the card's interrupt not on the real-time CPU (while LinuxCNC runs);
- the card's received frames handled at normal priority (its interrupt without a
  thread, such as a Realtek card's with `r8169`);
- a cable or a slave's power (link down, slaves offline, port error counters).

With the long-term monitoring (and the userspace master 1.7, which counts the
frames that never came back) it tells **lost** from **late**:

| What the log shows | What it means | Judged |
|---|---|---|
| Working counter zero, unmatched or skipped datagrams, but no frame lost | The frames came back after the next cycle had started | *The frames came back late; none was lost* likely: timing (this computer, the card's interrupt). The cable is ruled out. |
| Frames lost, and a slave's port counters grew during the run | Lost on the wire at that port | *A cable, a connector or a slave's power* likely, with the port and when it began |
| Frames lost, no port counter grew | Lost in this computer | *Frames were lost in this computer* possible; likely when the card has dropped received frames (`rx_dropped`, `rx_missed_errors`, ... in `/sys/class/net/<card>/statistics`) |

The *servo thread late* cause also says how many of the faults (working counter,
lost frames) came within 2 s after a late servo cycle. A run of an ecat or a
master without these counters leaves the first two causes *not checked*.

The idle master (`ec_master`, reading the bus without LinuxCNC) runs without
real-time priority: the event log's line on it gives its lost frames
(`ethercat-uspace master`), and says that its unmatched or timed-out datagrams
say little about LinuxCNC's timing: the workbench, with ecat in the servo
thread, is what tells.

The problems are data, `ecatsetup/explain/*.yaml` (the format is at the top of
`ecatsetup/explain.py`), with the real-time check's safe expressions. A file of
your own in `~/.config/ecatsetup/explain/` replaces a shipped problem of the
same `id`. Each problem and each cause carries its own tests.

### The report

*Save report...* on the *Diagnose* tab, or

```
ecatsetup --report [FILE] --ini <machine>.ini
```

writes one Markdown file (`ethercat-report-<date>-<time>.md`) with:

- first, when this run's event log shows a known problem, [what it
  means](#what-the-event-log-means) and its causes judged on this computer;
- versions: the packages (`linuxcnc-ecat`, `linuxcnc-ethercat-uspace`,
  LinuxCNC), the kernel (and whether it is PREEMPT_RT), the system, and where
  EtherCAT Setup runs from (a run-in-place archive's version from its
  `BUILD-INFO`, a checkout's `git describe`);
- the configuration (the INI file's `[ETHERCAT]`, an old `[ETHERCAT]CONFIG`, or
  `--check FILE`), its check, the network card's driver, whether it can do
  `xdp-native`, and the transport the file asks for;
- the INI lines that matter: `SERVO_PERIOD`, `[ETHERCAT]`, `[HAL]` files,
  `[KINS]`, `[TRAJ]` units and velocity, each joint's limits, following error,
  scale and homing;
- `ecatsetup-load.hal` and `ecatsetup.hal`;
- the EtherCAT masters on the computer: free userspace masters with their
  command lines, and whether LinuxCNC and `rtapi_app` run; and the running
  master's own status (`ethercat-uspace master`: link, frames, lost frames);
- the computer as the [real-time check](#real-time-timing) reads it (kernel
  command line, CPUs and isolation, governor, network cards with driver, EEE and
  coalescing, the I/O card, the threads' CPUs), each line with its source;
- a diagnosis of every slave, if a master can be reached (LinuxCNC with `ecat`
  running, or `sudo ethercat-uspace start`): states, error counters, the slaves'
  messages, CiA 402 state;
- both event logs;
- with IgH's kernel master loaded: its messages in the kernel log since it was
  loaded (the last 300 lines; read with `sudo -n` when the user is not in the
  group `systemd-journal` or `adm`), since the component records none of the
  kernel master's messages.

It only reads, and sends nothing anywhere. Disk UUIDs on the kernel command line
(`root=`, `resume=`, ...) are left out, MAC addresses are replaced by the card's
name, and the home folder is written `~`. It still holds file paths and the
machine's configuration: look it through before posting it.

### A capture of the bus

When a device does not work and the developer does not have one, a capture gives
them the device as the program sees it. *Save capture...* on the *Diagnose* tab,
beside *Save report...*, or

```
ecatsetup --capture [FILE] --esi <ESI folder> [--ini <machine>.ini]
```

writes `ecat-capture-<date>-<time>.tar.gz`. The window uses its ESI folders,
configuration and INI file, shows the progress in the status bar and what the
file holds when it is done.

- To have the frames of a bus in OP, save the capture while the workbench (or
  LinuxCNC) runs.
- A master must be running (`sudo ethercat-uspace start`, or LinuxCNC with
  `ecat`; it is offered when none answers).

It reads, and keeps with their answers:

- the slave list, the master, the topology, the configuration and domains the
  master holds;
- for each slave: its identity and state, the SII, the CoE dictionary with the
  value of every entry it answers for in its present state (`--no-values` leaves
  them out), the PDO assignment, the ESC registers 0x0000-0x0FFF, and what a
  proposal reads;
- the report (as `--report`, with the configuration and INI lines if given);
- the ESI description of each slave from the ESI folders given, only that
  device, not the vendor's whole file;
- a few seconds of the EtherCAT frames on the wire (`--frames-seconds`, default
  3; 0 for none), if `tcpdump` is installed and can run as root (`sudo` without
  a password, or run the capture with `sudo`). A master using `xdp-native` hides
  its frames from tcpdump.

Reading takes time: about 20 s for a drive with 270 objects. Nothing is written
to the slaves. `ecatsetup --capture-info FILE` shows what a capture holds.

With `--from-capture FILE` the program reads the bus from a capture instead of
the master: the proposal, `--diagnose`, `--check` and `--gui` work without the
devices, with the capture's ESI files added. Anything that writes (SDO
downloads, the workbench) cannot be answered from a capture and fails.

For the component's C tests, `ecatsetup --capture-c FILE --c-name NAME` prints a
header with the captured slaves as fakes: their process data layout and, from
frames of a bus in OP, each cycle's values ([Developing
ecat](development.md#build-and-test)).

### Tried (event log and report)

Capture on the plasma cutter's bus (2026-11-14, idle master, PREOP, ESI folder
given, no tcpdump): 4 slaves, 1029 tool calls in 73 s, 42 kB; 21 of each ECT60's
271 readable objects refused an upload.

- Read back with `--from-capture`, the proposal, `--diagnose` and `--check` gave
  what they give against the bus; the window (offscreen) read the four slaves
  from it.
- Frames, with tcpdump installed and the master on `raw`: 497 frames sent and
  497 back in 3 s from the idle master, 76 kB.
- In OP (ecat in halrun with the plasma cutter's configuration on `raw`, drives
  not enabled): 1029 calls, 1.2 MB of frames in 3 s, decoded into each slave's
  process data per cycle.
- *Save capture...* in the window (offscreen, the same bus in OP under halrun):
  88 s, the progress slave by slave, the same contents and frames.
- Not tried: a master on `xdp-native`.

On the plasma cutter (2026-11-10, halrun with the servo thread, no motion): the
log showed the load, the activation 4 s later, the four slaves from PREOP to OP
within a second, the working counter coming up, and at the stop the late servo
thread, the guard taking over and its done 55 ms later.

*Save report* in the window (2026-11-10, the plasma cutter's configuration and
INI, the dialog answered by a script): with LinuxCNC running it wrote the report
in 6.6 s, with versions, the configuration, the INI lines, the bus diagnosis of
all four slaves (states, ports, CiA 402 state) and the event logs of this run
and the one before; with LinuxCNC closed, in 0.5 s, saying that no master could
be reached and what to start, and with the closing run's stop guard in the log.
The file name is proposed next to the INI file, and nothing is written there
unless the dialog is accepted. Its paths show the user's home folder name; look
the report through before posting it.

### Measured SYNC0 cycles

A slave's page says, under the Sync row, what SYNC0 cycle it gets (the servo
period times the cycle factor) and what was measured on this kind of device: for
example "250 us ok, 200 us ok, ..., 100 us refused (AL 0x0036); measured
2026-11-16".

- A servo period at or below one that was refused is a warning (also in the
  check list).
- One between the periods that were tried is a note.
- At or above the shortest that worked: nothing.

This is separate from what the slave says about itself (ESI, SII, CoE
0x1C32/0x1C33), which the same page also shows. The ECT60's ESI gives no minimum
cycle and its CoE object reads nonsense, so for it the measurements are the only
thing there is. See [Synchronisation, in the master's
Run](#synchronisation-in-the-masters-run) for how they are recorded.

A result is kept with the slave's revision (the number in its identity), and the
slave page says when it was measured on another one ("some on revision
0x00000202, this one is 0x00000300: check it again"): a new revision may behave
differently, and a result without a revision says nothing either way.

`ecatsetup --device-data` lists what device data there is, yours and what came
with the program (device files and measured results), and what to look at: a
file that cannot be read, a result more than a year old or without a date, a
result of yours that contradicts a shipped one for the same period (yours is
used), a device file of yours that replaces a shipped one for the same device
(what only the shipped file says is then not used), results that do not say
which revision they are for.

## Device files

A device file tells EtherCAT Setup what it cannot read from a device's ESI file,
SII or object dictionary: better pin names, a scale, an object that is a command
and not a setting, where a drive keeps a limit, HAL lines a device needs. ecat
has no product drivers; a device that needs something special gets a device file
instead.

HAL lines come only in the program's own files: they are a recipe that is tried
before it is shipped. A file of yours is read without them: put such lines in
your own HAL file (*Apply* leaves them). How lcec's settings translate is not in
the device files ([lcec translations](reference.md#lcec-translations)).

Device files act only through what EtherCAT Setup writes (`[ETHERCAT]`,
`ecatsetup.hal`) or does in its workbench. The `ecat` component never reads
them, so the written files say everything that happens.

### Notes on a device

The main part of a device file is a text, its notes: what is worth knowing about
the device beyond the standards and its own data, such as which objects are
commands (the ECT60's `0x2010` Zero Position must never be a setting), where its
inputs get their function and polarity, what its tuning objects do, what an
error code means. Up to OP, the device's SII, its ESI file and its dictionary
are enough; after that the manual governs, and the notes are where the practical
part of it is kept.

*Notes* at the top of a slave's page shows the card *Notes on this device*
(*Hide* puts it away again): the notes that came with the program first, then
yours. A sentence that names an object (`0x2010`, `0x2007:03`, a range
`0x2007:03-06`, or `0x2510-0x2515`) also shows as the tooltip of that object on
the Settings and Process data cards, in the workbench's watch list and on *From
lcec*.

### Where they are

| Folder | |
|---|---|
| `~/.config/ecatsetup/devices/*.yaml` (or `$ECATSETUP_DEVICES`) | Your own. A file here for a vendor and product is laid over the one that comes with the program, fact by fact: where both say something, yours is used; the rest of the shipped file stays. |
| `ecatsetup/devices/*.yaml` in the program | Those that come with EtherCAT Setup: `rtelligent-ect60.yaml`, `stepperonline-a6.yaml`, `gerui-ec1.yaml`, `lichuan-cl3.yaml`, `beckhoff-el7041.yaml`, `leadshine-2cs3e-2em3e.yaml`. |

*Save as device file...* in the window *Notes and device data* writes one from a
slave as you have configured it: its identity, the pin names, HAL types, scales
and offsets of its process data, and its settings.

- It is saved as `<vendor>-<product>.yaml` in your folder.
- The next slave of that device (vendor and product) is proposed with them.
- Your notes stay in the file.
- HAL lines come only in the program's own files: a file of yours is read
  without them.

Until 2026-11-28 a device file had a key per kind of fact (commands, homing
methods, limits, tuning objects, error codes, whether the drive keeps its
position), and *Remember ...* buttons on the cards wrote them. They are notes
now: a file that still has those keys is read without them. The window no longer
acts on them: a command lcec wrote as a setting is offered as a setting on *From
lcec*, with the notes' warning as its tooltip, and the drive's own homing
methods are chosen by number.

A file that cannot be read is skipped, with a warning in the window and from
`ecatsetup --check`.

### Shared device data (prototype)

**A prototype, being tried; it uses a test repository that will go.** *Notes...*
on the card *Notes on this device* (shown with *Device notes* in a slave's top
card) opens the window *Notes and device data*, with everything known about its
device type in one place.

First the notes: those that came with the program, and yours in a field to write
in (*Save the notes*; empty: none of yours). Drag the bar under them to give
them or the rest more room; the window can be made as low as you like, and then
scrolls. What the manual says that matters goes there, in plain words:

- which objects are commands;
- where the inputs get their function;
- what the drive's own homing methods do and the settings they need;
- what its tuning objects do;
- what its error codes mean.

Then the rest, grouped (settings, timing with the measured SYNC0 periods,
process data, HAL), each with:

- its value;
- where it comes from (came with the program, the manual, tried on a machine,
  shared);
- a link to **the card that owns it**;
- for yours, *forget*.

A setting is changed on its card, where it is used and can be tried. *Show what
is not known yet* adds, in amber, what is missing (such as: no notes on the
device yet).

What a device file says is advice, never a rule: you can always choose otherwise
on the card. Facts are of three sorts, and the page says which (a property is
not marked):

- a **property** of the device holds for every one of them, perhaps for a
  firmware: the notes (that `0x2010` is a command, which bit is IN5, which
  homing methods there are, what a tuning object does);
- **experience from a machine** is a value that worked there, such as a setting
  (`0x2009` = 2000 on a plasma cutter in CSP): it says where it worked, and may
  not suit yours;
- **advice** is a recipe made from properties: HAL lines (the program's own, not
  shared).

When you remember a fact, you say where it comes from (the manual with its
version and section, a test, ...); for experience also where it worked, and for
a list whether it is all there is or only what worked.

- **Share...** opens a new post in the data repository
  ([MetalMusings/ecat-devices-test](https://github.com/MetalMusings/ecat-devices-test))
  in your browser with your notes and settings; your pin names and scales are
  left out. Sending it needs a GitHub account. It is checked automatically there
  and shared under CC0 (anyone may use it); nobody reviews it beforehand.
- **Fetch shared data** downloads what others shared, only when you press it (no
  account needed). Each file is checked again here.
- **Open a file...** and **Paste...** take a device file from elsewhere, such as
  one posted in a forum (the file itself, or a post with it in a ` ```yaml `
  block). It is checked the same way, refused when it is for another device, and
  gone through fact by fact like a fetched one; each fact you use says it came
  from that file.
- **You review what you take.** Choose a file (with its up-votes and reports);
  *Show the whole shared file* shows it grouped the same way, each fact marked
  new, the same, or with what is in use now. Its facts that differ from yours
  are then shown one at a time: what is in use, what the file says and where it
  comes from.
  - A property that differs is a conflict (one of them is wrong, or the firmware
    differs: look at both sources).
  - Experience that differs is another machine's, and both can be right.
  - *Use it* puts the fact into your own file (with where it came from); shared
    notes go under yours, headed by where they came from, so that you keep your
    own and can edit both.
  - *Skip* leaves it.
  - A shared setting can be tried first: *Try it* writes it into the drive's RAM
    while the drive stands disabled, keeping the drive's own value, and *Undo*
    (or stopping the workbench) puts that back.
- **Report...** tells how a file worked for you (worked, partly, did not work,
  and your own words): the report is copied and the file's thread opens, to
  paste it as a comment. You can edit it later or add another.
- **forget** (on a fact of yours) takes it out of your file again; one that came
  with the program comes back.

The format of a device file is in the reference ([Device
files](reference.md#device-files)): it is still a part of the program under
development, and may change.

### The files that come with the program

- `rtelligent-ect60.yaml`: notes: `0x2010` (Zero Position) is a command, never a
  setting; it keeps its position while it has power; error `0x8611`; it ignores
  `0x607D` in CSP; its homing methods and torque homing (`0x2030`, enable again
  after 36 and 37); its inputs (`0x2007`, `0x2008`); its tuning objects
  (`0x2009`, `0x2011`, `0x2023`, `0x2026`); `0x6077` does not report the torque.
- `stepperonline-a6.yaml`, `gerui-ec1.yaml`: notes on their inputs (and the
  EC1's fault-clearing commands), from the manuals.
- `lichuan-cl3.yaml` (CL3-E57H): `0x60FD` has its 16-bit words the other way
  round (neg, pos and home switch on bits 16, 17 and 18), measured by a user;
  bit pins for LinuxCNC, the input functions `0x2510`-`0x2515`.
- `beckhoff-el7041.yaml`: pin names and the velocity scale; HAL lines that reset
  an error when `enable` comes on again (as lcec's driver did). See [stepper
  terminals](#stepper-and-dc-motor-terminals).
- `leadshine-2cs3e-2em3e.yaml` (2CS3E, 2EM3E, two axes): notes from the manuals:
  the shortest servo period `0x5400:01` (factory 500 us), the command smoothing
  `0x2010:01`, peak current, control mode, the input functions `0x2152` and the
  GPIO bits 4 to 7 of `0x60FD`, the alarm code `0x3FFE:01`, and two objects to keep
  out of the settings (`0x2073`, `0x2013`). Not tried on a bus.

## Command line

Most of what the window does can be done from the command line too; two commands
are worth knowing:

```
ecatsetup --gui --ini <machine>.ini --esi <ESI folder>
ecatsetup --report --ini <machine>.ini
```

`--gui` opens the window on a configuration, and `--report` writes the file to
attach when asking for help ([The report](#the-report)). Installed from the
package the command is `ecatsetup`; from a checkout, `python3 -m ecatsetup`.
Every option: [the reference](reference.md#command-line), or `ecatsetup --help`.
