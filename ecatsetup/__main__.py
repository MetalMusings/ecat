"""ecat setup prototype: propose a configuration for the slaves on the bus,
from their own data and ESI files, and compare it with an lcec XML file.

    python3 -m ecatsetup [--esi DIR] [--ini FILE] [--compare XML] [-p POS]
    python3 -m ecatsetup ... --write ethercat.ini [--interface IF] [--transport T]
    python3 -m ecatsetup --check ethercat.ini
    python3 -m ecatsetup --import ethercat-conf.xml --write ethercat.ini
    python3 -m ecatsetup --gui [--ini machine.ini] [--esi DIR]

Only reads from the bus; nothing is written to the slaves.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict

import yaml

from . import config, diagnose, esi, events, importxml, iniconfig, integrate, kernelcheck, lcecxml, masterkind, masterstart, netif, pdoreq, propose, tool, update
from .i18n import T_
from . import session
from .session import compare_bus, ini_value, read_slave, servo_period  # noqa: F401


def entry_line(e, coe):
    name = (coe.name(e.index, e.subindex) if coe else "") or e.name
    what = {"profile": "(cia402 profile)", "encoder": "(encoder function)",
            "serial": "(serial function)", "gap": "(gap)"}.get(e.role, "%-28s %s" % (e.pin, e.hal_type))
    return "      0x%04X:%02X %3d  %-30s %-6s %s" % (e.index, e.subindex, e.bitlen, name[:30],
                                                    e.data_type, what)


def report(info, coe, p, period, hand, out):
    w = out.append
    w(T_("Slave %d  %s") % (p.position, p.name))
    w("  vendor 0x%08X  product 0x%08X  revision 0x%08X  serial %s  state %s"
      % (p.vendor_id, p.product_code, p.revision,
         "0 (cannot be told apart by serial number)" if not p.serial else "0x%08X" % p.serial,
         info["state"]))
    if p.profile:
        w("  Profile: %s (from %s)" % (propose.PROFILE_NAMES[p.profile], p.profile_source))
    else:
        w("  Profile: none recognised; configured from its process data only")
    if p.drive_modes:
        w("  Drive modes (0x6502): %s; using %s" % (" ".join(p.drive_modes), p.mode.upper()))
    w("  ESI: %s" % (p.esi_path or "no matching file"))
    w("  Process data (%s):" % p.pdo_source)
    if p.pdo_sets:
        w("    predefined in the ESI: %s" % "; ".join(p.pdo_sets))
    for pd in p.pdos:
        w("    SM%d %s 0x%04X \"%s\"" % (pd.sm, "out" if pd.direction == "rx" else "in",
                                        pd.index, pd.name))
        for e in pd.entries:
            w(entry_line(e, coe))
    if p.dc_assign is not None:
        cycle = "%d x servo period" % p.dc_sync0_factor
        if period:
            cycle += " = %d ns" % (p.dc_sync0_factor * period)
        w("  Distributed clocks: assignActivate 0x%04X, SYNC0 %s, shift %d ns (from %s)"
          % (p.dc_assign, cycle, p.dc_shift, p.dc_source))
    else:
        w("  Distributed clocks: not used")
    if p.settings:
        names = ", ".join("0x%04X %s" % (e.index, coe.name(e.index, e.subindex))
                          for e in p.settings[:4])
        w("  Settings: %d writable vendor objects, e.g. %s" % (len(p.settings), names))
    for n in p.notes:
        w("  Note: %s" % n)
    if hand is not None:
        compare(p, coe, hand, out)
    w("")


def compare(p, coe, h, out):
    w = out.append
    w(T_("  Compared with the XML file's slave %d \"%s\" (%s):") % (h.idx, h.name, h.type))
    if (h.vendor_id, h.product_code) != (p.vendor_id, p.product_code):
        w("    identity differs: XML 0x%08X/0x%08X" % (h.vendor_id, h.product_code))

    def key_set(entries):
        return {(sm, e.index, e.subindex): e for sm, e in entries}
    mine = key_set([(pd.sm, e) for pd in p.pdos for e in pd.entries if e.role != "gap"])
    theirs = key_set([(sm, e) for (sm, _pdo), es in h.pdos.items() for e in es])
    if not h.pdos:
        w(T_("    PDOs: the XML file keeps the slave's own mapping"))
    elif set(mine) == set(theirs):
        w("    PDOs: the same entries")
    else:
        for k in sorted(set(mine) - set(theirs)):
            w("    PDOs: only in the proposal: SM%d 0x%04X:%02X %s" % (k[0], k[1], k[2], mine[k].name))
        for k in sorted(set(theirs) - set(mine)):
            w("    PDOs: only in the XML file:  SM%d 0x%04X:%02X %s"
              % (k[0], k[1], k[2], coe.name(k[1], k[2]) if coe else ""))
    for k in sorted(set(mine) & set(theirs)):
        e, x = mine[k], theirs[k]
        if x.bits:
            pins = [b.pin for b in x.bits if b.pin]
            used = "%d bit pins (%s ... %s)" % (len(pins), pins[0], pins[-1]) if len(pins) > 1 \
                else "one bit pin (%s), the other bits unused" % pins[0]
            w("    Pins: the XML file splits 0x%04X:%02X into %s; proposal: one %s pin \"%s\""
              % (k[1], k[2], used, e.hal_type or "-", e.pin or e.role))
        elif e.role in ("profile", "encoder", "serial"):
            pass
        elif x.pin and x.pin != e.pin:
            w("    Pins: 0x%04X:%02X  XML \"%s\" (%s), proposal \"%s\" (%s)"
              % (k[1], k[2], x.pin, x.hal_type, e.pin, e.hal_type))
    if h.assign_activate is None and p.dc_assign is None:
        w("    DC: neither uses it")
    elif h.assign_activate == p.dc_assign:
        w("    DC: the same (assignActivate 0x%04X, sync0Cycle %s)" % (p.dc_assign, h.sync0_cycle))
    else:
        w("    DC: XML %s, proposal %s" % (
            "none" if h.assign_activate is None else "0x%04X" % h.assign_activate,
            "none" if p.dc_assign is None else "0x%04X" % p.dc_assign))
    for index, sub, data in h.sdos:
        entry = coe.entries.get((index, sub)) if coe else None
        w("    Setting in the XML file: 0x%04X:%02X %-32s = %s"
          % (index, sub, (coe.name(index, sub) if coe else "")[:32], propose.decode(data, entry)))


def main(argv=None):
    from . import i18n
    i18n.use_terms()            # slave/master or ETG's terms, as the window has them
    prog = os.path.basename(sys.argv[0])
    prog = "python3 -m ecatsetup" if prog == "__main__.py" else prog
    ap = argparse.ArgumentParser(prog=prog, description=T_(__doc__.split("\n")[0]))
    ap.add_argument("--esi", action="append", default=[], help="ESI file or folder (repeatable)")
    ap.add_argument("--ini", help="LinuxCNC INI file, for the servo period")
    ap.add_argument("--compare", help="lcec XML file (ethercat-conf.xml) to compare with")
    ap.add_argument("--mode", default="csp", choices=pdoreq.main_modes(),
                    help="mode for CiA 402 drives: csp or csv for joints, pv (profile "
                         "velocity) for a spindle or conveyor, pp (profile position) for "
                         "positioning that is not a joint")
    ap.add_argument("--pdo-set", action="append", default=[], metavar="POS=NAME",
                    help=T_("use the ESI's predefined PDO assignment NAME for slave POS"))
    ap.add_argument("-p", "--position", type=int, action="append", help=T_("only these slaves"))
    ap.add_argument("--json", action="store_true", help="the proposals as JSON")
    ap.add_argument("--write", metavar="FILE.ini", help="write the proposals as an ecat configuration "
                    "(an INI file of the bus alone, [ETHERCAT])")
    ap.add_argument("--interface", help=T_("network interface, for --write (default: the one the "
                    "master reads the bus through)"))
    ap.add_argument("--transport", choices=sorted(config.TRANSPORTS),
                    help=T_("master transport, for --write (default: xdp-native if the interface "
                    "can do it, else raw)"))
    ap.add_argument("--update", metavar="FILE",
                    help="update an ecat configuration from the bus, keeping its choices; "
                         "written back with a .bak copy, or to --write")
    ap.add_argument("--events", nargs="?", const="now", metavar="prev|FILE",
                    help="show the ecat component's event log (the flight recorder): of the "
                         "running or last run, 'prev' for the run before, or a saved FILE")
    ap.add_argument("--report", nargs="?", const="", metavar="FILE",
                    help="write a report to attach when asking for help: versions, the "
                         "configuration (--check FILE or --ini), the INI lines, a diagnosis of "
                         "the bus and the event logs; FILE defaults to ethercat-report-<time>.md")
    ap.add_argument("--capture", nargs="?", const="", metavar="FILE",
                    help=T_("write a capture of the bus to send to a developer: every slave's "
                         "identity, SII, dictionary and values, registers, the report and a "
                         "few seconds of frames; FILE defaults to ecat-capture-<time>.tar.gz"))
    ap.add_argument("--no-values", action="store_true",
                    help="for --capture, leave out the object values (faster)")
    ap.add_argument("--frames-seconds", type=float, default=3.0, metavar="S",
                    help="for --capture, seconds of frames on the wire (0: none; needs "
                         "tcpdump and root)")
    ap.add_argument("--device-data", action="store_true",
                    help="list the device files and measured results, the user's own and the shipped ones, and "
                         "what looks stale or wrong")
    ap.add_argument("--capture-info", metavar="FILE", help="show what a capture holds")
    ap.add_argument("--rt-check", nargs="?", const="", metavar="INI",
                    help="the real-time check (Look: changes nothing): what the computer is, how its "
                         "real-time threads keep time, and the period's budget. With LinuxCNC "
                         "running it measures beside it; else halrun with the INI's threads")
    ap.add_argument("--rt-way", choices=("auto", "threads", "attach", "inventory"), default="auto",
                    help="--rt-check: threads only (halrun), attach (beside a running HAL), "
                         "inventory (no measurement); auto: attach when HAL runs")
    ap.add_argument("--rt-seconds", type=float, default=60.0, metavar="S",
                    help="--rt-check: how long each measurement runs (default 60)")
    ap.add_argument("--rt-load", choices=("rest", "stress", "heavy", "as-used"), default=None,
                    help="--rt-check: at rest, under stress-ng (heavy: also its cache stressor, a worst case), or as the computer is used "
                         "(default: rest for threads only, as-used beside LinuxCNC)")
    ap.add_argument("--rt-twice", action="store_true",
                    help="--rt-check: measure twice, to see how much the numbers move by chance")
    ap.add_argument("--rt-root", action="store_true",
                    help="--rt-check: also what needs root (sudo asks): the SMI count and rtla "
                         "timerlat's wake-up latency with its analysis of the first spike")
    ap.add_argument("--rt-roundtrip", action="store_true",
                    help=T_("--rt-check beside the running HAL with ecat: also the frames' round trip "
                         "(the master stamps every frame; master 1.8 or newer)"))
    ap.add_argument("--improve", action="store_true",
                    help="--rt-check: measure twice, then offer the run-time changes of the findings "
                         "one at a time (sudo), measure again, keep or undo each")
    ap.add_argument("--rt-report", metavar="FILE",
                    help="--rt-check --improve: write the check's report there at the end")
    ap.add_argument("--rt-todo", metavar="FILE", nargs="?", const="-",
                    help="the real-time check's lasting changes to make by hand (kernel parameters, sysctl, a "
                         "start-up service, BIOS), from what was kept and found so far; to FILE, or printed")
    ap.add_argument("--fastest-period", action="store_true",
                    help="beside a running LinuxCNC with ecat (best with a G-code program running): whether "
                         "the servo period now suits, by the cycles lost with no added load, memory load and "
                         "memory and graphics load, --rt-seconds each (default 60), with estimates of a longer "
                         "or shorter one; nothing is changed")
    ap.add_argument("--no-memory-load", action="store_true",
                    help="--fastest-period: leave out the step with memory load")
    ap.add_argument("--no-graphics-load", action="store_true",
                    help="--fastest-period: leave out the step with memory and graphics load (glxgears covers "
                         "the whole screen for it)")
    ap.add_argument("--from-run", metavar="FILE", help="show a saved real-time check run")
    ap.add_argument("--response", metavar="FILE",
                    help="analyse a response recording (the Response card's samples file) again; "
                    "with --ini, against the joint's MAX_VELOCITY and MAX_ACCELERATION")
    ap.add_argument("--capture-c", metavar="FILE",
                    help=T_("print a C header with fake slaves from a capture, for the "
                         "component's tests (component/tests)"))
    ap.add_argument("--c-name", default="capture", metavar="NAME",
                    help="for --capture-c, the prefix of the C names")
    ap.add_argument("--c-cycles", type=int, default=1000, metavar="N",
                    help=T_("for --capture-c, at most N cycles of process data per slave"))
    ap.add_argument("--from-capture", metavar="FILE",
                    help=T_("read the bus from a capture instead of the master (with the "
                         "proposal, --diagnose, --check, --gui); its ESI files are added"))
    ap.add_argument("--check-hal", nargs="?", const="", metavar="INI",
                    help="check the HAL files of a LinuxCNC configuration against its "
                         "[ETHERCAT]: pins that do not exist, pins on two signals, two "
                         "writers; INI defaults to --ini or $INI_FILE_NAME (as LinuxCNC sets it)")
    ap.add_argument("--diagnose", action="store_true",
                    help=T_("diagnose the slaves: state, cables, the slave's messages, CiA 402"))
    ap.add_argument("--seconds", type=float, default=2.0,
                    help="for --diagnose, how long to watch the error counters")
    ap.add_argument("--check", metavar="FILE", help="check an ecat configuration, and the bus against it")
    ap.add_argument("--import", dest="import_xml", metavar="XML",
                    help="import an lcec XML file; with --write, write it as an ecat configuration")
    ap.add_argument("--apply", metavar="FILE",
                    help="write an ecat configuration (an INI file's [ETHERCAT], or an old "
                         "ethercat.yaml) into the LinuxCNC configuration of --ini: the bus into "
                         "its [ETHERCAT], ecatsetup-load.hal, ecatsetup.hal and the INI changes, "
                         "after showing them; joints connected to drives in the machine's HAL files "
                         "are taken over; an ethercat.yaml the INI file named is kept as .bak")
    ap.add_argument("--into-ini", action="store_true", help=argparse.SUPPRESS)  # what --apply does now
    ap.add_argument("--export-hal", nargs=2, metavar=("FILE", "DIR"),
                    help="write ecat's HAL files for an ecat configuration into DIR as they are on "
                         "their own, without a LinuxCNC configuration: ecatsetup-load.hal, "
                         "ecatsetup.hal, the configuration and ecatsetup-ini.txt (what the INI "
                         "file needs)")
    ap.add_argument("--try-config", nargs="+", metavar=("FILE", "DIR"),
                    help="make a LinuxCNC configuration to try an ecat configuration in, in a new "
                         "folder DIR (default: ~/linuxcnc/configs/ecat-try, -2, ...): AXIS, a "
                         "joint per CSP drive in bus order, the scales guessed, careful limits, "
                         "the e-stop only in the program")
    ap.add_argument("--yes", action="store_true", help="for --apply, --export-hal and --try-config, write without asking")
    ap.add_argument("--overwrite-edited", action="store_true",
                    help="for --apply and --export-hal, replace ecatsetup.hal or ecatsetup-load.hal even though "
                         "they were changed by hand")
    ap.add_argument("--net", action="append", default=[], metavar="PIN=PIN[,PIN...]",
                    help=T_("for --apply, connect a slave's pin to LinuxCNC pins (repeatable); "
                         "PIN= with nothing after it removes the connection"))
    ap.add_argument("--take-over-io", action="store_true",
                    help=T_("for --apply, also take over the slaves' I/O pins as the machine's HAL files "
                         "(not the POSTGUI ones) connect them"))
    ap.add_argument("--gui", nargs="?", const="", metavar="FILE",
                    help="open the EtherCAT Setup window, with this configuration file if given")
    args = ap.parse_args(argv)

    if args.capture_c:
        from . import capture, capturec
        try:
            sys.stdout.write(capturec.header(args.capture_c, args.c_name, args.c_cycles))
        except capture.CaptureError as e:
            sys.exit(str(e))
        sys.exit(0)
    if args.device_data:
        from . import measured
        print(measured.report())
        sys.exit(0)
    if args.capture_info:
        sys.exit(capture_info(args.capture_info))
    if args.from_run:
        sys.exit(from_run(args.from_run))
    if args.rt_todo:
        sys.exit(rt_todo(args.rt_todo))
    if args.rt_check is not None:
        sys.exit(rt_check(args))
    if args.fastest_period:
        sys.exit(fastest_period(args))
    if args.response:
        sys.exit(response_info(args.response, args.ini))
    if args.from_capture:
        use_capture(args)
    if args.capture is not None:
        sys.exit(write_capture(args))

    if args.gui is not None:
        try:
            from . import gui
        except ImportError as e:
            sys.exit("The window needs PyQt5 (apt install python3-pyqt5): %s" % e)
        sys.exit(gui.main(args.gui or None, args.esi, args.ini, args.mode))

    if args.apply:
        sys.exit(apply_file(args))
    if args.export_hal:
        sys.exit(export_hal(args))
    if args.try_config:
        sys.exit(try_config(args))
    if args.check_hal is not None:
        sys.exit(check_hal(args))
    if args.report is not None:
        sys.exit(write_report(args))
    if args.check:
        sys.exit(check_file(args.check, args.esi))
    if args.events:
        sys.exit(show_events(args))
    if args.diagnose:
        sys.exit(diagnose_bus(args))
    if args.import_xml:
        sys.exit(import_file(args))

    esi_devices = esi.load_dirs(args.esi)
    period = servo_period(args.ini) if args.ini else None
    pdo_sets = {}
    for a in args.pdo_set:
        pos, _, name = a.partition("=")
        if not pos.isdigit() or not name:
            sys.exit("--pdo-set takes POS=NAME, such as 3=\"Standard 32 Bit (MDP 511)\"")
        pdo_sets[int(pos)] = name
    hand = {s.idx: s for s in lcecxml.load(args.compare).slaves} if args.compare else {}

    try:
        try:
            positions = args.position or tool.slave_positions()
        except tool.ToolError:
            if not masterstart.offer_terminal():
                raise
            positions = args.position or tool.slave_positions()
    except tool.ToolError as e:
        sys.exit(masterkind.commands(T_("Cannot reach a master: %s\nStart one with: sudo ethercat-uspace start")) % e)

    out, proposals = [], []
    if args.esi:
        out.append("ESI: %d device descriptions read" % len(esi_devices))
    if period:
        out.append("Servo period: %d ns (from %s)" % (period, args.ini))
    out.append("")
    for pos in positions:
        info, coe, p = read_slave(pos, esi_devices, args.mode, pdo_sets.get(pos))
        proposals.append(p)
        report(info, coe, p, period, hand.get(pos) if args.compare else None, out)

    if args.json:
        print(json.dumps([asdict(p) for p in proposals], indent=2, default=str))
    else:
        print("\n".join(out))
    if args.update:
        sys.exit(update_file(args, proposals, period))
    if args.write:
        try:
            if masterkind.is_kernel():      # IgH's kernel master: its card is in /etc/ethercat.conf
                iface, transport = args.interface, args.transport
            else:
                iface = args.interface or netif.master_interface()
                transport = args.transport or netif.default_transport(iface)
            config.write(config.from_proposals(proposals, iface, transport, period), args.write)
        except ValueError as e:
            sys.exit(str(e))
        print("Wrote %s" % args.write)


def apply_file(args):
    """Write a configuration into a LinuxCNC configuration. Returns an exit code."""
    if not args.ini:
        print("--apply needs --ini, the machine's INI file")
        return 2
    try:
        cfg = config.load(args.apply)
    except (OSError, ValueError) as e:
        print("Cannot read %s: %s" % (args.apply, e))
        return 1
    for j, (name, scale) in sorted(integrate.propose_joints(args.ini, cfg).items()):
        integrate.set_joint(cfg, j, name, scale)
        print("joint %d -> %s, scale %g (as connected in the machine's HAL files)" % (j, name, scale))
    if args.take_over_io:
        for sig, pins in sorted(integrate.propose_nets(args.ini, cfg).items()):
            own = [x for x in pins if integrate.is_own(cfg, x)]
            integrate.set_net(cfg, own[0], [x for x in pins if x != own[0]], sig)
            print("net %s: %s (as connected in the machine's HAL files)" % (sig, " ".join(pins)))
    for spec in args.net:
        pin, _, rest = spec.partition("=")
        others = [x.strip() for x in rest.split(",") if x.strip()]
        integrate.set_net(cfg, pin.strip(), others)
    errors = config.check(cfg)
    if errors:
        print("The configuration has errors:\n  " + "\n  ".join(errors))
        return 1
    # the configuration into the INI file's [ETHERCAT] (--into-ini is the only way
    # now; the flag stays for scripts); an ethercat.yaml the INI file named is kept as .bak
    name = os.path.basename(args.ini)
    p = integrate.plan(args.ini, cfg, name)
    dest = os.path.abspath(args.ini)
    named = integrate.ini_config(args.ini)
    moved = named if named and not iniconfig.is_ini(named) and os.path.exists(named) else None
    if not p.changes and not p.errors:
        print("Nothing to change: %s is up to date" % os.path.dirname(dest))
        return 0
    integrate.describe(p)
    if p.errors:
        return 1
    if p.edited and not args.overwrite_edited:
        print("\nNothing written: %s changed by hand. Move the change into a HAL file of the "
              "machine's own, or give --overwrite-edited." % ", ".join(p.edited))
        return 1
    if not args.yes:
        try:
            if input("\nWrite %s and these files? [y/N] " % dest).strip().lower() not in ("y", "yes"):
                print("Nothing written.")
                return 1
        except EOFError:
            print("Nothing written.")
            return 1
    # the plan writes the INI file, the configuration in it
    for path in integrate.apply(p, overwrite_edited=args.overwrite_edited):
        print("Wrote %s" % path)
    if moved:
        os.replace(moved, moved + ".bak")
        print("Kept %s as %s.bak: the configuration is in %s now" % (
            os.path.basename(moved), os.path.basename(moved), name))
    return 0


def try_config(args):
    """Make a configuration to try the bus in (tryconfig). Returns an exit code."""
    from . import tryconfig
    if len(args.try_config) > 2:
        print("--try-config takes FILE and at most one DIR")
        return 2
    src = args.try_config[0]
    try:
        cfg = config.load(src)
    except (OSError, ValueError) as e:
        print("Cannot read %s: %s" % (src, e))
        return 1
    d = args.try_config[1] if len(args.try_config) > 1 else None
    p = tryconfig.make(cfg, d)
    for e in p.errors:
        print("error: %s" % e)
    if p.errors:
        return 1
    by = {j["joint"]: j.get("slave") for j in integrate.joints(p.cfg)}
    print("A configuration to try in %s (AXIS):" % p.directory)
    for n, x in enumerate(p.letters):
        print("  %s: %s" % (x, "simulated (no drive)" if n in p.simulated else
                            by[n] + (", scale guessed" if n in p.guessed else "")))
    for n in p.notes:
        print("note: %s" % n)
    print("The e-stop is only in the program (F1): no input of the machine stops it.")
    if not args.yes:
        try:
            if input("\nWrite it? [y/N] ").strip().lower() not in ("y", "yes"):
                print("Nothing written.")
                return 1
        except EOFError:
            print("Nothing written.")
            return 1
    try:
        ini, written = tryconfig.write(p)
    except (OSError, ValueError) as e:
        print("Not all was written: %s" % e)
        return 1
    for x in written:
        print("Wrote %s" % x)
    print("Start it with: linuxcnc %s" % ini)
    return 0


def export_hal(args):
    """Write ecat's HAL files on their own (integrate.export_hal). Returns an exit code."""
    src, d = args.export_hal
    try:
        cfg = config.load(src)
    except (OSError, ValueError) as e:
        print("Cannot read %s: %s" % (src, e))
        return 1
    if not os.path.isdir(d):
        print("%s is not a folder" % d)
        return 2
    p = integrate.export_hal(cfg, d)
    if not p.changes and not p.errors:
        print("Nothing to change: the files in %s are up to date" % d)
        return 0
    integrate.describe(p)
    if p.errors:
        return 1
    if p.edited and not args.overwrite_edited:
        print("\nNothing written: %s changed by hand. Give --overwrite-edited to replace it."
              % ", ".join(p.edited))
        return 1
    if not args.yes:
        try:
            if input("\nWrite these files in %s? [y/N] " % d).strip().lower() not in ("y", "yes"):
                print("Nothing written.")
                return 1
        except EOFError:
            print("Nothing written.")
            return 1
    for path in integrate.apply(p, overwrite_edited=args.overwrite_edited):
        print("Wrote %s" % path)
    return 0


def diagnose_bus(args):
    """Diagnose the slaves on the bus. Returns an exit code."""
    try:
        try:
            positions = args.position or tool.slave_positions()
        except tool.ToolError:
            if not masterstart.offer_terminal():
                raise
            positions = args.position or tool.slave_positions()
        found = diagnose.diagnose(positions, args.seconds)
    except tool.ToolError as e:
        if masterkind.is_kernel():
            print(T_("Cannot reach a master: %s") % e)
            for line in kernelcheck.explain(kernelcheck.check()):
                print(line)
        else:
            print(T_("Cannot reach a master: %s\nStart one with: sudo ethercat-uspace start") % e)
        return 2
    print("No problems found" if not found else "%d problem%s found" % (found, "" if found == 1 else "s"))
    try:
        log = events.read()
        print()
        events.report(log, last=20)
    except events.EventsError:
        pass
    return 1 if found else 0


def check_hal(args):
    """The HAL check. Returns 1 if HAL would refuse something, else 0."""
    from . import halcheck
    ini = args.check_hal or args.ini or os.environ.get("INI_FILE_NAME")
    if not ini:
        print("--check-hal needs the INI file (or INI_FILE_NAME, as LinuxCNC sets it)")
        return 2
    path = integrate.ini_config(ini) if os.path.exists(ini) else None
    if not path:
        print("%s has no [ETHERCAT]CONFIG and no configuration in [ETHERCAT]" % ini)
        return 2
    try:
        cfg = config.load(path)
    except (OSError, yaml.YAMLError, ValueError) as x:
        print("Cannot read %s: %s" % (path, x))
        return 1
    found = halcheck.check(ini, cfg)
    for f in found:
        print("ecatsetup: %s" % f)
    errors = sum(1 for f in found if f.severity == "error")
    if errors:
        print("ecatsetup: the HAL files do not match %s: %d error%s (EtherCAT Setup, HAL & "
              "LinuxCNC page, shows them)" % (os.path.basename(path), errors, "" if errors == 1 else "s"))
    elif not found:
        print("ecatsetup: the HAL files match %s" % os.path.basename(path))
    return 1 if errors else 0


def write_report(args):
    """Write the report file. Returns an exit code."""
    from . import report
    path = args.report or report.default_name()
    try:
        tool.slave_positions()
    except tool.ToolError:
        # the report reads the bus: offer a master (on a terminal, after a yes) first;
        # declined, the report says that none answered
        masterstart.offer_terminal()
    text = report.build(args.check, args.ini, seconds=args.seconds)
    with open(path, "w") as f:
        f.write(text)
    print("Wrote %s (%d lines). Look it through before posting it." % (path, text.count("\n")))
    return 0


def fastest_period(args):
    """--fastest-period: rtperiod.measure() beside the running HAL, printed."""
    from . import rtcheck, rtperiod
    secs = int(args.rt_seconds or 60)
    steps = tuple(s for s in rtperiod.STEPS if not (s == "memory" and getattr(args, "no_memory_load", False))
                  and not (s == "graphics" and getattr(args, "no_graphics_load", False)))
    print("Measuring beside the running LinuxCNC: %d s with each of %s. Ctrl-C ends it." % (
        secs, ", ".join(rtperiod.STEP_TEXT[s] for s in steps)))
    if "graphics" in steps:
        print("In the last step glxgears covers the whole screen; it closes by itself (--no-graphics-load "
              "leaves it out).")
    try:
        run = rtperiod.measure(secs, progress=lambda t: print("\r" + t + "\033[K", end="", flush=True),
                               steps=steps)
    except rtcheck.RtError as e:
        print("Cannot measure: %s" % e)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 1
    print("\n" + run.text())
    print("Saved in " + rtperiod.save(run).replace(".json", ".txt"))
    return 0


def from_run(path):
    from . import rtcheck
    try:
        run = rtcheck.Run.load_file(path)
    except (OSError, ValueError, KeyError) as e:
        print("Cannot read %s: %s" % (path, e))
        return 1
    if run.inventory:
        print(rtcheck.inventory_text(run.inventory))
        print()
    print(run.text())
    if run.inventory:
        print()
        print(rt_findings(run.inventory, run))
    return 0


def rt_findings(inv, run):
    """The rule catalogue applied to an inventory and a run (or None)."""
    from . import rtrules
    ctx = rtrules.evidence(inv, run)
    found = rtrules.analyse(ctx)
    return "Findings (most to gain first):\n" + rtrules.report(found, ctx)


def _rt_measure(args, way, threads, load, inv, n):
    """One measurement for --rt-check, printed and saved."""
    from . import rtcheck

    def progress(text):
        if sys.stdout.isatty():
            print("\r  run %d: %s   " % (n, text), end="", flush=True)
    if way == "attach":
        r = rtcheck.measure_attach(args.rt_seconds, load, inv, progress, args.rt_root,
                                   roundtrip=getattr(args, "rt_roundtrip", False))
    else:
        r = rtcheck.measure_threads(threads, args.rt_seconds, load, inv, progress, args.rt_root,
                                    roundtrip=getattr(args, "rt_roundtrip", False))
    if sys.stdout.isatty():
        print()
    print(r.text())
    return r


def _ask(question, input_fn=input):
    try:
        return input_fn(question).strip().lower()
    except EOFError:
        return ""


def rt_check(args, input_fn=input):
    """--rt-check: the inventory, a measurement (or two), the budget and the
    findings; with --improve, the guided work of rtflow on a terminal."""
    from . import rtcheck, rtflow
    ini = args.rt_check or args.ini or os.environ.get("INI_FILE_NAME") or None
    if ini and not os.path.exists(ini):
        print("No such INI file: %s" % ini)
        return 1
    flow = rtflow.Flow() if args.improve else None
    if flow is not None:
        flow.reset()
        inv = flow.take_inventory(ini)
    else:
        inv = rtcheck.inventory(ini=ini)
    print(rtcheck.inventory_text(inv))
    print()
    way = args.rt_way
    if way == "inventory":
        print(rt_findings(inv, None))
        return 0
    running = rtcheck.hal_running()
    if way == "auto":
        way = "attach" if running else "threads"
    threads = inv.data.get("threads") or []
    if way == "threads" and not threads:
        print("No INI file with [EMCMOT]SERVO_PERIOD: measuring a 1 ms servo thread")
        threads = [("servo-thread", 1000000)]
    load = args.rt_load or ("as-used" if way == "attach" else "rest")
    twice = args.rt_twice or args.improve
    print("Measuring %s for %s%s%s; Ctrl-C ends it" % (
        "beside the running HAL" if way == "attach" else "the threads only (halrun)",
        rtcheck.duration_text(args.rt_seconds), ", twice" if twice else "",
        ", with stress-ng" if load == "stress" else ", with stress-ng and its cache stressor"
        if load == "heavy" else ""))
    if (args.rt_root or args.improve) and subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0 \
            and subprocess.run(["sudo", "-v"]).returncode != 0:
        print("sudo refused: measuring without root%s" % (", and nothing can be changed" if args.improve else ""))
        args.rt_root = False
        if args.improve:
            return 1
    runs = []
    try:
        for i in range(2 if twice else 1):
            r = _rt_measure(args, way, threads, load, inv, i + 1)
            runs.append(r)
            if flow is not None:
                flow.add_run(r)
                print("Saved: %s" % flow.latest)
            else:
                print("Saved: %s" % r.save())
            print()
        if len(runs) == 2:
            for a, b in zip(runs[0].stats, runs[1].stats):
                n = rtcheck.noise(a.summary(), b.summary())
                print("%s, the two runs differ by: lateness 99.99 %% %.0f us, largest %.1f us: a "
                      "change counts as one only when it moves more than that" % (
                          a.thread, n["late_p9999_us"], n["late_max_us"]))
            print()
        if flow is None:
            print(rt_findings(inv, runs[-1]))
            return 0
        return _rt_improve(args, flow, way, threads, load, input_fn)
    except rtcheck.RtError as e:
        print("\n%s" % e)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.%s" % (" Changes still in force: see %s" % rtflow.undo_script_path()
                                 if flow is not None else ""))
        return 1


def _rt_improve(args, flow, way, threads, load, input_fn=input):
    """--rt-check --improve: one run-time change at a time, measured again
    and kept or undone, until the check says it is done or the user stops."""
    from . import rtflow, rtrules
    while True:
        found, ctx = flow.findings()
        print("Findings (most to gain first):")
        print(rtrules.report(found, ctx))
        print()
        step, text = flow.step()
        print("Step %d of %d, %s: %s" % (step + 1, len(rtflow.STEPS), rtflow.STEPS[step], text))
        tryable = [f for f in found if flow.tryable(f)]
        if not tryable:
            break
        print()
        for f in tryable:
            print("  %d. %s" % (found.index(f) + 1, f.title))
        a = _ask("Try which (its number), or q to stop? ", input_fn)
        if not a.isdigit() or not 1 <= int(a) <= len(found) or found[int(a) - 1] not in tryable:
            break
        f = found[int(a) - 1]
        print("Running as root:")
        for c in f.commands:
            print("  " + c)
        try:
            ch = rtflow.try_change(flow.log, f, flow.reference)
        except rtflow.SudoError as e:
            print("Not changed: %s" % e)
            continue
        flow.tried(ch)
        print("Measuring again the same way...")
        r = _rt_measure(args, way, threads, load, flow.inventory, len(flow.baseline) + 1)
        result = flow.add_run(r)
        if result:
            print(rtflow.comparison_text(*result))
        a = _ask("Keep it (k) or undo it (u)? [u] ", input_fn)
        if a.startswith("k"):
            flow.keep()
            print("Kept. It is gone after a restart; %s" % (
                "to keep it: kernel parameter %s" % ch.kernel_param if ch.kernel_param else
                "the finding says how to keep it"))
        else:
            flow.undo()
            print("Undone.")
        print()
    live = [c for c in flow.log.changes if c.in_force]
    if live:
        print("Still in force (run-time, gone after a restart): %s" % ", ".join(c.title for c in live))
        print("Undo script, to read and run: %s" % rtflow.undo_script_path())
    if args.rt_report:
        with open(args.rt_report, "w") as f:
            f.write(rtflow.report(flow))
        print("Report: %s" % args.rt_report)
    print("Lasting changes to make by hand: ecatsetup --rt-todo [FILE]")
    return 0


def rt_todo(path):
    """The list of lasting changes (rttodo.py) from the Computer tab's state."""
    from . import rtflow, rttodo
    text = rttodo.text(rtflow.Flow())
    if path == "-":
        print(text)
    else:
        with open(path, "w") as f:
            f.write(text + "\n")
        print("Written: %s" % path)
    return 0


def response_info(path, ini_path=None):
    """Print what a response recording shows (response.py)."""
    from . import response
    try:
        rec = response.Recording.load(path)
    except (OSError, ValueError, KeyError) as e:
        print("cannot read %s: %s" % (path, e), file=sys.stderr)
        return 1
    ini = None
    if ini_path:
        try:
            cfg_path = integrate.ini_config(ini_path)
            cfg = config.load(cfg_path) if cfg_path and os.path.exists(cfg_path) else {}
        except Exception:      # noqa: BLE001 - only the joint's limits are looked up
            cfg = {}
        ini = response.ini_values(ini_path, cfg, rec.meta.get("drive")) or None
    res = response.analyse(rec, ini)
    print("%s, %s" % (rec.meta.get("drive"), rec.meta.get("when", "")))
    print("\n".join(response.report(res, rec)))
    return 0


def capture_info(path):
    from . import capture
    try:
        print("\n".join(capture.describe(path)))
    except capture.CaptureError as e:
        print(e)
        return 1
    return 0


def use_capture(args):
    """Serve the bus from a capture file; its ESI files go to a temporary folder."""
    import atexit
    import shutil
    import tempfile
    from . import capture
    try:
        replay = capture.Replay(args.from_capture)
    except capture.CaptureError as e:
        sys.exit(str(e))
    tmp = tempfile.mkdtemp(prefix="ecatsetup-capture-")
    atexit.register(shutil.rmtree, tmp, True)
    if replay.esi_dir(tmp):
        args.esi.append(tmp)
    replay.install()
    print("Reading the bus from the capture %s (%s)" % (
        args.from_capture, replay.manifest.get("time", "?")), file=sys.stderr)


def write_capture(args):
    """Write a capture file. Returns an exit code."""
    from . import capture
    if args.from_capture:
        print("--capture reads the bus, not a capture")
        return 2
    path = args.capture or capture.default_name()
    try:
        tool.slave_positions()
    except tool.ToolError:
        masterstart.offer_terminal()
    try:
        notes = capture.record(path, args.esi, args.check, args.ini, seconds=args.seconds,
                               pcap_seconds=args.frames_seconds, values=not args.no_values)
    except capture.CaptureError as e:
        print("No capture: %s" % e)
        return 1
    except tool.ToolError as e:
        print(masterkind.commands(T_("No capture: no master could be reached (%s). Start one with "
              "`sudo ethercat-uspace start`, or run LinuxCNC.")) % str(e).strip())
        return 1
    print("\n".join(capture.describe(path)))
    print("Wrote %s. It holds bus data, the configuration and INI lines the report "
          "holds, and no other files." % path)
    return 0


def show_events(args):
    """Print the component's event log. Returns an exit code."""
    path = {"now": events.PATH, "prev": events.PATH + ".prev"}.get(args.events, args.events)
    try:
        log = events.read(path)
    except events.EventsError as e:
        print(e)
        return 1
    names = {}
    cfg = None
    if log.config and os.path.exists(log.config):
        try:
            cfg = config.load(log.config)
            names = events.names_of(cfg)
        except (OSError, yaml.YAMLError):
            pass
    events.report(log, names)
    # what it means on this computer (explain.py)
    from . import explain, report, rtcheck
    try:
        found = explain.findings(explain.context(
            log, names, masters=report.master_facts(
                interface=((cfg or {}).get("master") or {}).get("interface")),
            inv=rtcheck.inventory(ini=args.ini),
            interface=((cfg or {}).get("master") or {}).get("interface")))
    except Exception as e:      # a bad symptom file must not hide the log
        print("\n(cannot say what the log means: %s)" % e)
        return 0
    if found:
        print("\nWhat this means, judged against this computer:\n")
        for line in explain.text_lines(found):
            print(line)
    return 0


def update_file(args, proposals, period):
    """Update a configuration file from the proposals. Returns an exit code."""
    try:
        old = config.load(args.update)
    except (OSError, yaml.YAMLError) as e:
        print("Cannot read %s: %s" % (args.update, e))
        return 1
    fresh = config.from_proposals(proposals, args.interface, args.transport or "raw", period)
    changes = update.compare(old, fresh)
    cfg, notes = update.merge(old, fresh)
    notes += netif.fill_master(cfg, args.interface or netif.master_interface(),
                               keep_transport=bool(args.transport))
    print("Update of %s:" % args.update)
    for n in notes:
        print("  %s" % n)
    if args.ini:
        for n in update.consequences(old, changes, args.ini):
            if ":" in n.split(" ", 1)[0]:     # a HAL file's line
                print("  then: %s" % n)
    errors = config.check(cfg)
    for e in errors:
        print("Error: %s" % e)
    if errors:
        return 1
    out = args.write or args.update
    if cfg == old and out == args.update:
        print("  no changes: the file matches the bus")
        return 0
    if out == args.update:
        shutil.copyfile(args.update, args.update + ".bak")
        print("Kept the old file as %s.bak" % args.update)
    config.write(cfg, out)
    print("Wrote %s" % out)
    return 0


def import_file(args):
    """Import an lcec XML file, using the bus if a master runs."""
    xml_cfg = lcecxml.load(args.import_xml)
    period = servo_period(args.ini) if args.ini else None
    bus = {}
    try:
        positions = set(tool.slave_positions())
        esi_devices = esi.load_dirs(args.esi)
        for x in xml_cfg.slaves:
            if x.idx in positions:
                bus[x.idx] = read_slave(x.idx, esi_devices, args.mode)
        print(T_("Read %d slaves from the bus") % len(bus))
    except tool.ToolError:
        print(T_("No master running: imported from the XML file alone"))
    cfg, notes = importxml.import_lcec(xml_cfg, bus, period)
    for n in notes:
        print("Note: %s" % n)
    errors = config.check(cfg)
    for e in errors:
        print("Error: %s" % e)
    if args.write and not errors:
        config.write(cfg, args.write)
        print("Wrote %s" % args.write)
    elif not args.write:
        print(config.dumps(cfg))
    return 1 if errors else 0


def check_file(path, esi_paths=()):
    """Check a configuration file, then the bus against it, and that ecat can
    load in the LinuxCNC in use. Returns an exit code."""
    from . import lcnc_env
    code = _check_file(path, esi_paths)
    bad = lcnc_env.unsupported()
    if bad:
        print("Error: %s" % bad)
    return code or (1 if bad else 0)


def _check_file(path, esi_paths=()):
    try:
        cfg = config.load(path)
    except (OSError, ValueError, yaml.YAMLError) as e:   # ValueError: an INI file without [ETHERCAT]
        print("Cannot read %s: %s" % (path, e))
        return 1
    errors = config.check(cfg)
    for e in errors:
        print("Error: %s" % e)
    from . import quirks
    quirks.load()
    for e in quirks.problems:
        print("Warning: device file not read: %s" % e)
    if errors:
        return 1
    print(T_("%s: %d slaves, no errors in the file") % (path, len(cfg["slaves"])))
    ref = config.ref_clock(cfg)
    if ref is not None:
        print(T_("DC reference clock: slave %s (%s), the first with dc: (ETG.1020)") % (ref["position"], ref.get("name")))
    for text in config.dc_warnings(cfg):
        print("Warning: %s" % text)
    for text in config.serial_notes(cfg):
        print("Note: %s" % text)
    for text in config.eoe_warnings(cfg):
        print("Warning: %s" % text)
    if esi_paths:
        # settings against the ESI files' object dictionaries
        sess = session.Session(esi_paths)
        sess.cfg = cfg
        for level, text in sess.setting_problems() + sess.pdo_problems():
            print("%s: %s" % (level.capitalize(), text))
    try:
        positions = set(tool.slave_positions())
    except tool.ToolError:
        print(T_("No master running: the bus was not checked"))
        return 0
    problems, notes = compare_bus(cfg, positions)
    # way A: a slave on its own mapping must have the mapping the file has (the window's
    # check and the component's start check say the same)
    for s in cfg.get("slaves") or []:
        if s.get("configure-pdos") is not False or s.get("unused") or s.get("position") not in positions:
            continue
        try:
            if not session.same_kind(s, tool.slave_info(s["position"])):
                continue
            text = pdoreq.own_differs(s, tool.pdos(s["position"]))
        except tool.ToolError:
            continue
        if text:
            problems.append(T_("slave %d (%s): %s") % (s["position"], s.get("name"), text))
    for m in problems + notes:
        print("Bus: %s" % m)
    # DC settings against what each slave can do (warnings only)
    from . import dcinfo, esi
    devices = esi.load_dirs(esi_paths) if esi_paths else []
    for s in cfg.get("slaves") or []:
        if s.get("position") not in positions:
            continue
        try:
            d = dcinfo.read(s["position"], devices)
            if not session.same_kind(s, tool.slave_info(s["position"])):
                continue
        except tool.ToolError:
            continue
        for level, text in dcinfo.problems(s, d, ref_clock=ref is s):
            print(T_("%s: slave %s (%s): %s") % (level.capitalize(), s["position"], s.get("name"), text))
    bad = len(problems)
    if not bad:
        print("Bus: matches the file")
    return 1 if bad else 0


if __name__ == "__main__":
    main()
