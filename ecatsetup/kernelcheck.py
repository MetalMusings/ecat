"""Why IgH's kernel master does not work: a ladder of checks, read only.

ecat uses the kernel master as it is (docs/design.md "The IgH kernel
master"); how to install and set it up is IgH's documentation. When it does
not answer, these checks name the first thing that is wrong, from the
bottom up, and the command that shows more:

1. the module is not built for the running kernel (DKMS after a kernel
   update);
2. the module is not loaded: the service failed (its log, read with
   sudo -n like the kernel log) or was not started; the userspace master
   may have the card;
3. the module is older than 1.6;
4. its device file is missing;
5. its configuration names no card (MASTER0_DEVICE);
6. it waits for its card: the card's own driver still has it, or the
   master's driver (ec_igc ...) is not loaded, or no card has that address;
7. the card has no link; 8. no slaves answer.

After the ladder, not stopping it: the device file not writable for this
user (settings cannot be written), and an EoE network device that is up
with IgH older than 1.7 (eoe_notes: its EoE thread then drops the slave's
CoE answers from the shared mailbox). Nothing here changes anything.
"""

import glob
import os
import re
import subprocess

from . import kernelmaster, masterlog, masterstart
from .i18n import tr

DOCS = "https://gitlab.com/etherlab.org/ethercat"
MIN_VERSION = (1, 6)
EOE_FIXED = (1, 7)      # IgH 1.7 keeps a mailbox buffer per protocol
LOG_LINES = 15


class Roots:
    """Where the checks look (fake trees in tests)."""

    def __init__(self, sys="/sys", lib_modules="/lib/modules", device=kernelmaster.DEVICE,
                 confs=kernelmaster.CONFS, proc="/proc", release=None):
        self.sys, self.lib_modules, self.device = sys, lib_modules, device
        self.confs, self.proc = confs, proc
        self.release = release or os.uname().release

    @property
    def sys_net(self):
        return os.path.join(self.sys, "class", "net")


class Finding:
    """One thing wrong: the text, and what shows more (a command, or log lines)."""

    def __init__(self, text, more=(), stop=True):
        self.text, self.more, self.stop = text, list(more), stop

    def lines(self):
        return [self.text] + ["  " + m for m in self.more]


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def version(text):
    """(major, minor) of /sys/module/ec_master/version ("1.6.8 1.6.8.g...")."""
    m = re.match(r"\s*(\d+)\.(\d+)", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else None


def module_built(roots):
    pattern = os.path.join(roots.lib_modules, roots.release, "**", "ec_master.ko*")
    return bool(glob.glob(pattern, recursive=True))


def service_log(run=subprocess.run, access=None):
    """The service's last log lines (read with sudo -n where needed), or []."""
    prefix, _why = (access or masterlog.journal_access)()
    if prefix is None:
        return []
    try:
        r = run(list(prefix) + ["journalctl", "--quiet", "--unit=ethercat", "--boot", "--no-pager",
                                "--output=cat", "--lines=%d" % LOG_LINES],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    return [l for l in r.stdout.splitlines() if l.strip()] if r.returncode == 0 else []


def service_state(run=subprocess.run):
    try:
        r = run(["systemctl", "is-active", "ethercat"], stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None


def master_text(run=subprocess.run):
    """What `ethercat master` prints, or None."""
    try:
        r = run(["ethercat", "master"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def waiting(text):
    """Whether the master waits for its card (not attached)."""
    return bool(re.search(r"^\s*Phase:\s+Waiting for device", text, re.M | re.I)
                or re.search(r"^\s*Main:.*\(waiting", text, re.M | re.I))


def card_of(device, sys_net):
    """The interface MASTER0_DEVICE names (by name or MAC address), or None."""
    if os.path.isdir(os.path.join(sys_net, device)):
        return device
    try:
        names = sorted(os.listdir(sys_net))
    except OSError:
        return None
    for name in names:
        mac = _read(os.path.join(sys_net, name, "address"))
        if mac and mac.lower() == device.lower():
            return name
    return None


def card_driver(interface, sys_net):
    try:
        return os.path.basename(os.readlink(os.path.join(sys_net, interface, "device", "driver")))
    except OSError:
        return None


def _waiting_why(device, roots):
    drivers = [d for d in kernelmaster.card_drivers(roots.confs) if d != "generic"]
    loaded = kernelmaster.loaded_drivers(roots.sys)
    card = card_of(device, roots.sys_net)
    own = card_driver(card, roots.sys_net) if card else None
    if card and own and own in drivers:
        return Finding(tr("%s still has its own driver %s: ec_%s cannot take the card.") % (card, own, own),
                       ["readlink /sys/class/net/%s/device/driver" % card])
    missing = [d for d in drivers if "ec_" + d not in loaded]
    if missing:
        return Finding(tr("The kernel master waits for its network card: DEVICE_MODULES has %s, "
                          "but %s is not loaded.") % (" ".join(drivers), ", ".join("ec_" + d for d in missing)),
                       ["lsmod | grep ec_"])
    if card is None and ":" in device:
        return Finding(tr("The kernel master waits for %s: no network card has this address.") % device,
                       ["ip -br link"])
    return Finding(tr("The kernel master waits for its network card (%s).") % device,
                   ["ethercat master"])


def check(roots=None, run=subprocess.run, access=None, writable=None):
    """The findings, the first wrong step first ([] when nothing is wrong)."""
    roots = roots or Roots()
    out = []
    if not os.path.isdir(os.path.join(roots.sys, "module", "ec_master")):
        if not module_built(roots):
            return [Finding(tr("IgH's kernel module (ec_master) is not built for the running kernel "
                               "%s.") % roots.release, ["dkms status"])]
        if masterstart.uspace_master_running(roots.proc):
            return [Finding(tr("The userspace master has the network card."), ["ethercat-uspace master"])]
        state = service_state(run)
        if state == "failed":
            return [Finding(tr("ethercat.service failed:"),
                            service_log(run, access) or ["systemctl status ethercat"])]
        return [Finding(tr("The kernel master is not running."), ["sudo systemctl start ethercat"])]
    v = version(_read(os.path.join(roots.sys, "module", "ec_master", "version")))
    if v is not None and v < MIN_VERSION:
        return [Finding(tr("IgH %d.%d is loaded: ecat needs 1.6 or newer.") % v,
                        ["cat /sys/module/ec_master/version"])]
    if not os.path.exists(roots.device):
        return [Finding(tr("ec_master is loaded, but %s is missing.") % roots.device, ["ls -l /dev/EtherCAT*"])]
    path, device = kernelmaster.main_device(roots.confs)
    if path and not device:
        return [Finding(tr("%s: MASTER0_DEVICE not set") % path)]
    text = master_text(run)
    if text is not None:
        status = masterstart.master_status(text)
        if waiting(text):
            out.append(_waiting_why(device or "", roots))
        elif status.get("link") is False:
            out.append(Finding(tr("The kernel master's network card has no link."), ["ethercat master"]))
        elif status.get("slaves") == 0:
            out.append(Finding(tr("The kernel master sees no slaves."), ["ethercat master"]))
    if not (writable(roots.device) if writable else os.access(roots.device, os.W_OK)):
        out.append(Finding(tr("%s: no permission to write")
                           % roots.device, ["ls -l %s" % roots.device], stop=False))
    return out + eoe_notes(roots, v)


def eoe_notes(roots=None, v=None):
    """EoE network devices (eoe0s<n>) that are up while IgH is older than 1.7: its EoE
    thread reads the slave's mailbox and drops the CoE answers (SDOs) it finds there.
    Not stopping; [] without the kernel master."""
    roots = roots or Roots()
    if v is None:
        v = version(_read(os.path.join(roots.sys, "module", "ec_master", "version")))
    if v is None or v >= EOE_FIXED:
        return []
    out = []
    for name in sorted(os.listdir(roots.sys_net)) if os.path.isdir(roots.sys_net) else []:
        if not name.startswith("eoe"):
            continue
        try:
            up = int(_read(os.path.join(roots.sys_net, name, "flags")) or "0", 16) & 0x1
        except ValueError:
            continue
        if up:
            f = Finding(tr("%s is up: IgH %d.%d loses this slave's SDO answers while it is up.")
                        % ((name,) + v), ["sudo ip link set %s down" % name], stop=False)
            f.device = name
            out.append(f)
    return out


def explain(findings):
    """The findings as lines, with the pointer to IgH's documentation."""
    lines = []
    for f in findings:
        lines += f.lines()
    if any(f.stop for f in findings):
        lines.append(tr("Setting up the kernel master: IgH's documentation, %s") % DOCS)
    return lines

