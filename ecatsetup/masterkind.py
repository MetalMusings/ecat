"""Which EtherCAT master ecat works with: the userspace master
(linuxcnc-ethercat-uspace) or IgH's kernel master (1.7 or newer).

ecat is installed with a part for each master (component/ecat_variant.h):
ecat_uspace.so and ecat_kernel.so beside the loader ecat.so. A part counts
as installed when its file is there and so is its master: the userspace
master's tool `ethercat-uspace`, or IgH's `libethercat.so.1`. Which one is
used:

1. ECAT_MASTER ("uspace" or "kernel": tests, a checkout tried against the
   other master);
2. the configuration's master.variant, when that master is installed (the
   session's configuration, follow());
3. the one that is installed; with both, the kernel master while it is
   loaded (/dev/EtherCAT0), else the userspace master (as the loader does).

The window shows the choice only when both are installed (the user,
2026-12-25).
"""

import os
import shutil
import subprocess

from . import lcnc_env

USPACE = "uspace"
KERNEL = "kernel"
VARIANTS = (USPACE, KERNEL)
KERNEL_DEVICE = "/dev/EtherCAT0"
TOOLS = {USPACE: "ethercat-uspace", KERNEL: "ethercat"}

_cache = {}
_config = [lambda: None]     # the configuration to follow (follow())


def links_kernel_library(path):
    """Whether the shared object at `path` needs libethercat.so.1 (the kernel
    master's library); None when it cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return b"libethercat.so.1\0" in data


def _kernel_library():
    """Whether IgH's libethercat.so.1 is in the system's library cache."""
    if "kernel-lib" not in _cache:
        try:
            out = subprocess.run(["/sbin/ldconfig", "-p"], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        _cache["kernel-lib"] = any(line.strip().startswith("libethercat.so.1 ") for line in out.splitlines())
    return _cache["kernel-lib"]


def installed():
    """The variants whose part and master are both installed, in VARIANTS'
    order. An ecat without parts (before 0.38: ecat.so itself linked to one
    master) counts as the one it is linked to."""
    d = lcnc_env.module_dir()
    key = ("installed", d)
    if key not in _cache:
        parts = {v: os.path.isfile(os.path.join(d, "ecat_%s.so" % v)) for v in VARIANTS}
        if not any(parts.values()):
            old = links_kernel_library(os.path.join(d, "ecat.so"))
            _cache[key] = [KERNEL] if old else [USPACE]
        else:
            have = {USPACE: shutil.which(TOOLS[USPACE]) is not None, KERNEL: _kernel_library()}
            _cache[key] = [v for v in VARIANTS if parts[v] and have[v]] or \
                [v for v in VARIANTS if parts[v]][:1]
    return list(_cache[key])


def choosable():
    """Whether the window offers the choice: both masters are installed."""
    return len(installed()) > 1


def follow(get_config):
    """Take master.variant from the configuration get_config() returns (the
    session's), each time it is asked."""
    _config[0] = get_config


def wanted(cfg=None):
    """master.variant of cfg (default: the followed configuration), or None."""
    cfg = _config[0]() if cfg is None else cfg
    v = ((cfg or {}).get("master") or {}).get("variant") if isinstance(cfg, dict) else None
    return v if v in VARIANTS else None


def kind(cfg=None, kernel_device=None):
    """USPACE or KERNEL (see the module's text)."""
    env = os.environ.get("ECAT_MASTER", "").strip().lower()
    if env in VARIANTS:
        return env
    have = installed()
    want = wanted(cfg)
    if want in have:
        return want
    if len(have) == 1:
        return have[0]
    if KERNEL in have and os.path.exists(kernel_device or KERNEL_DEVICE):
        return KERNEL
    return USPACE


def is_kernel(cfg=None):
    return kind(cfg) == KERNEL


def tool(cfg=None):
    """The master's command-line tool."""
    return TOOLS[kind(cfg)]


USPACE_START = "sudo ethercat-uspace start"
KERNEL_START = "sudo systemctl start ethercat"


def commands(text, cfg=None):
    """text (translated) with the userspace master's commands made the kernel
    master's when that is the one in use: its start, and its tool's name."""
    if not is_kernel(cfg):
        return text
    return text.replace(USPACE_START, KERNEL_START).replace(TOOLS[USPACE] + " ", TOOLS[KERNEL] + " ")


def running(variant, kernel_device=None, proc="/proc"):
    """Whether that master runs now: the kernel master loaded, or the
    userspace master's idle master (ec_master)."""
    if variant == KERNEL:
        return os.path.exists(kernel_device or KERNEL_DEVICE)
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
