"""Starting the free-running userspace master with sudo, after the user has
confirmed. Everything about that lives here, so that a polkit helper can
replace it later. Nothing here runs by itself: callers show `text(plan)`,
ask, and only then call `run(plan, ...)`. The window never runs as root.

The command is `sudo [-n] ethercat-uspace start [-- -i NIC -t TRANSPORT]`.
NIC and transport come from the file's `master:` section when it names
them, otherwise from ethercat-uspace.conf (the tool reads it). If the
kernel master has the card (kernelmaster.conflict) the plan also has
`sudo systemctl stop ethercat`, visibly: it may be in use on purpose.
"""

import os
import shlex
import shutil
import subprocess

from . import config, kernelmaster, masterkind, tool
from .i18n import T_, tr

SYS_NET = "/sys/class/net"
SYS = "/sys"
KERNEL_MASTER_DEVICE = "/dev/EtherCAT0"
# processes that mean LinuxCNC owns the bus: no master is to be started
LINUXCNC_PROCESSES = {"linuxcncsvr", "milltask", "linuxcnc"}


class Plan:
    """The commands to run, in order, and what the user should know first."""

    def __init__(self, commands, notes, interface=None, needs_interface=False, switch=False,
                 kernel=False):
        self.commands = commands    # list of argv lists, without "sudo"
        self.notes = notes          # list of text lines
        self.interface = interface  # the network card passed with -i, if any
        # neither the file, the caller nor ethercat-uspace.conf names a card:
        # the master would not start, so the user is asked for one
        self.needs_interface = needs_interface
        # from one master to the other: only shown, never run from here (the
        # user, 2026-12-25): it takes the network card from one to the other
        self.switch = switch
        # IgH's kernel master: a failed start is explained by kernelcheck.py
        self.kernel = kernel


def conf_path():
    """ethercat-uspace.conf of the installed tool (<prefix>/etc), or None."""
    exe = shutil.which("ethercat-uspace")
    if not exe:
        return None
    prefix = os.path.dirname(os.path.dirname(os.path.realpath(exe)))
    path = os.path.join(prefix, "etc", "ethercat-uspace.conf")
    return path if os.path.exists(path) else None


def conf_interface(path=None):
    """The INTERFACE an active line of ethercat-uspace.conf sets, or None."""
    path = path or conf_path()
    if not path:
        return None
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    nic = None
    for line in lines:
        t = line.split("#", 1)[0].strip()
        if t.startswith("INTERFACE="):
            nic = t[len("INTERFACE="):].strip().strip("\"'") or None
    return nic


def wired(sys_net=SYS_NET):
    """[(name, has a link)] of the network cards a master can use: those with a
    device (not lo, bridges or tunnels), with a link first."""
    out = []
    try:
        names = sorted(os.listdir(sys_net))
    except OSError:
        return []
    for name in names:
        d = os.path.join(sys_net, name)
        if name == "lo" or not os.path.exists(os.path.join(d, "device")) or \
                os.path.isdir(os.path.join(d, "wireless")):
            continue
        try:
            with open(os.path.join(d, "carrier")) as f:
                up = f.read().strip() == "1"
        except OSError:
            up = False
        out.append((name, up))
    return sorted(out, key=lambda x: not x[1])


def linuxcnc_running(proc="/proc"):
    """True if a LinuxCNC process runs (it takes the NIC itself)."""
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open(os.path.join(proc, pid, "comm")) as f:
                if f.read().strip() in LINUXCNC_PROCESSES:
                    return True
        except OSError:
            continue
    return False


def uspace_master_running(proc="/proc"):
    """True if the userspace master's idle master (ec_master) runs."""
    try:
        pids = [p for p in os.listdir(proc) if p.isdigit()]
    except OSError:
        return False
    for pid in pids:
        try:
            with open(os.path.join(proc, pid, "comm")) as f:
                if f.read().strip() == "ec_master":
                    return True
        except OSError:
            continue
    return False


def kernel_plan(cfg=None, sys_net=SYS_NET, interface=None, kernel_confs=kernelmaster.CONFS,
                proc="/proc"):
    """The plan for IgH's kernel master: its service. The card is the one its
    configuration names (MASTER0_DEVICE); the file's or the chosen interface
    is only compared with it. While the userspace master runs it is a switch
    (shown only)."""
    commands, notes = [], []
    switch = uspace_master_running(proc)
    if switch:
        commands.append([os.path.abspath(shutil.which("ethercat-uspace") or "ethercat-uspace"), "stop"])
        notes.append(tr("The userspace master has the network card."))
    commands.append(["systemctl", "start", "ethercat"])
    path, device = kernelmaster.main_device(kernel_confs)
    if path and not device:
        notes.append(tr("%s: MASTER0_DEVICE not set") % path)
    nic = interface or ((cfg or {}).get("master") or {}).get("interface")
    if device and nic and "/" not in str(nic):
        mac = kernelmaster._mac(str(nic), sys_net)
        if device not in (nic, mac) and (not mac or device.lower() != mac.lower()):
            notes.append(tr("%s gives the kernel master %s, not %s.") % (path, device, nic))
    return Plan(commands, notes, switch=switch, kernel=True)


def from_kernel_commands(nic, kernel_confs=kernelmaster.CONFS, sys=None):
    """The commands that take the network card from the kernel master back to
    its own driver: the service stopped, the card's driver loaded again when
    the kernel master had replaced it (igc for ec_igc), the card up."""
    commands = [["systemctl", "stop", "ethercat"]]
    own = sorted({d[3:] for d in kernelmaster.loaded_drivers(sys or SYS) if d != "ec_generic"} |
                 {d for d in kernelmaster.card_drivers(kernel_confs) if d != "generic"})
    for d in own:
        commands.append(["modprobe", d.replace("_", "-") if d == "dwmac_intel" else d])
    if nic and "/" not in str(nic):
        commands.append(["ip", "link", "set", str(nic), "up"])
    return commands


def plan(cfg=None, sys_net=SYS_NET, kernel_device=KERNEL_MASTER_DEVICE, interface=None,
         conf=None, kernel_confs=kernelmaster.CONFS):
    """What to run to get a master. `cfg` is the loaded file (or None);
    `interface` a network card the user chose, used in place of the file's.
    Interface and transport are passed only when they are valid (an existing
    NIC, a known transport); nothing else is ever passed on. conf: the path of
    ethercat-uspace.conf (default: the installed tool's)."""
    if masterkind.is_kernel(cfg):
        return kernel_plan(cfg, sys_net, interface, kernel_confs)
    master = (cfg or {}).get("master") or {}
    start = [os.path.abspath(shutil.which(tool.name()) or tool.name()), "start"]
    notes, extra = [], []
    nic, transport = master.get("interface"), master.get("transport")
    if interface:
        nic = interface
        if master.get("interface") not in (None, interface):
            transport = None
    if nic and os.path.isdir(os.path.join(sys_net, str(nic))) and "/" not in str(nic):
        extra += ["-i", str(nic)]
        if transport in config.TRANSPORTS:
            extra += ["-t", transport]
    elif nic:
        notes.append(tr("The file names the interface %s, which does not exist here; "
                        "the master's own settings are used.") % nic)
    if extra:
        start += ["--"] + extra
    commands = [start]
    passed = extra[1] if extra else None
    # the kernel master only when it is in the way of this card (kernelmaster.py)
    in_way = kernelmaster.conflict(passed or conf_interface(conf), device=kernel_device,
                                   confs=kernel_confs, sys_net=sys_net, cfg=cfg)
    if in_way:
        # a switch from the kernel master: shown, not run (it may be in use on purpose)
        commands[:0] = from_kernel_commands(passed or conf_interface(conf), kernel_confs)
        notes.append(in_way)
    needs = passed is None and not conf_interface(conf)
    return Plan(commands, notes, passed, needs, switch=bool(in_way))


def master_status(text):
    """What `ethercat-uspace master` says: {"mac", "link", "slaves", "active"}
    (None for what it does not say)."""
    import re
    m = re.search(r"^\s*Main:\s+([0-9a-f]{2}(?::[0-9a-f]{2}){5})", text, re.M | re.I)
    link = re.search(r"^\s*Link:\s+(UP|DOWN)", text, re.M | re.I)
    n = re.search(r"^\s*(?:Slaves|SubDevices):\s+(\d+)", text, re.M)
    active = re.search(r"^\s*Active:\s+(\w+)", text, re.M)
    return {"mac": m.group(1).lower() if m else None,
            "link": link.group(1).upper() == "UP" if link else None,
            "slaves": int(n.group(1)) if n else None,
            "active": active.group(1).lower() == "yes" if active else None}


def stale_reason(status, cfg=None, sys_net=SYS_NET):
    """Why a running master is not the one the file wants, or "": it has no
    link, sees no slaves, or runs on another network card than the file's
    `master.interface`. A master a program has activated (LinuxCNC) is never
    called stale: it is in use."""
    if not status or status.get("active"):
        return ""
    nic = None if masterkind.is_kernel(cfg) else ((cfg or {}).get("master") or {}).get("interface")
    mac = status.get("mac")
    if nic and mac and "/" not in str(nic):
        try:
            with open(os.path.join(sys_net, str(nic), "address")) as f:
                want = f.read().strip().lower()
        except OSError:
            want = ""
        if want and want != mac:
            return tr("runs on another network card (%s) than the file's %s (%s)") % (mac, nic, want)
    if status.get("link") is False:
        return tr("has no link on its network card")
    if status.get("slaves") == 0:
        return tr("sees no slaves")
    return ""


def restart_plan(cfg=None, sys_net=SYS_NET, kernel_device=KERNEL_MASTER_DEVICE):
    """The plan of `plan`, with the running master stopped first."""
    if masterkind.is_kernel(cfg):
        return Plan([["systemctl", "restart", "ethercat"]], [], kernel=True)
    p = plan(cfg, sys_net, kernel_device)
    stop = [os.path.abspath(shutil.which(tool.name()) or tool.name()), "stop"]
    return Plan([stop] + p.commands, p.notes)


def argv(command, noninteractive):
    return ["sudo"] + (["-n"] if noninteractive else []) + command


def text(p):
    """The commands as the user would type them, one per line."""
    return "\n".join(" ".join(shlex.quote(a) for a in argv(c, False)) for c in p.commands)


def run(p, noninteractive=True, runner=subprocess.run):
    """Run the plan. With `noninteractive` (the window) sudo never asks for a
    password: if one is needed the answer says so. Without it (a terminal)
    sudo asks by itself. Returns (ok, message). A switch from one master to
    the other is never run here."""
    if p.switch:
        return False, tr("Master can not be switched") + "\n" + text(p)
    for command in p.commands:
        try:
            if noninteractive:
                proc = runner(argv(command, True), capture_output=True, text=True)
            else:
                proc = runner(argv(command, False), stderr=subprocess.PIPE, text=True)
        except OSError as e:
            return False, tr("Could not run sudo: %s") % e
        if proc.returncode != 0:
            err = (proc.stderr or "").strip()
            if "password is required" in err or "a terminal is required" in err:
                return False, (tr("sudo needs a password here. Run this in a terminal:\n%s")
                               % text(Plan([command], [])))
            message = "%s: %s" % (" ".join(command[-3:]), err or tr("failed (%d)") % proc.returncode)
            if p.kernel:
                from . import kernelcheck
                message = "\n".join([message, ""] + kernelcheck.explain(kernelcheck.check()))
            return False, message
    return True, tr("The master is running.")


def confirm_terminal(p, input_fn=input, out=print):
    """Ask on a terminal; True on yes. Only call this when stdin is a tty."""
    out(T_("No master is running. To start one:"))
    for line in p.notes:
        out("  " + line)
    for line in text(p).splitlines():
        out("  " + line)
    try:
        return input_fn("Run it now? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def offer_terminal(cfg=None, stdin=None, stderr=None, input_fn=input, out=print, runner=subprocess.run,
                   sys_net=SYS_NET, conf=None):
    """For the command line: when no master answers, offer to start one.
    Returns True if one was started. Nothing is offered without a terminal
    (a script must not hang), nor while LinuxCNC runs (it has the bus)."""
    import sys
    stdin, stderr = stdin or sys.stdin, stderr or sys.stderr
    if not (stdin.isatty() and stderr.isatty()) or linuxcnc_running():
        return False
    p = plan(cfg, sys_net=sys_net, conf=conf)
    if p.needs_interface:
        cards = wired(sys_net)
        out(T_("No master is running, and nothing names its network card (no file, and no "
            "INTERFACE in ethercat-uspace.conf)."))
        if not cards:
            out("No wired network card found.")
            return False
        out("Network cards: " + ", ".join("%s (%s)" % (n, "link" if up else "no link")
                                           for n, up in cards))
        try:
            nic = input_fn(T_("Start the master on [%s]: ") % cards[0][0]).strip() or cards[0][0]
        except EOFError:
            return False
        if nic not in [n for n, _ in cards]:
            out("%s is not one of them." % nic)
            return False
        p = plan(cfg, sys_net=sys_net, interface=nic, conf=conf)
    if p.switch:
        out(T_("Network card is in use. Commands to switch:"))
        for line in p.notes:
            out("  " + line)
        for line in text(p).splitlines():
            out("  " + line)
        return False
    if not confirm_terminal(p, input_fn, out):
        return False
    ok, msg = run(p, noninteractive=False, runner=runner)
    out(msg)
    return ok
