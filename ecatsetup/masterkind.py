"""Which EtherCAT master ecat is built for: the userspace master
(linuxcnc-ethercat-uspace, the default) or IgH's kernel master.

The installed component decides: an ecat.so built against the kernel
master's library (`make -C component ETHERCAT_MASTER=kernel`) links
libethercat.so.1, the userspace master's libethercat.so.2. ECAT_MASTER
("kernel" or "uspace") overrides it (tests, a checkout tried against the
other master).
"""

import os

from . import lcnc_env

USPACE = "uspace"
KERNEL = "kernel"

_cache = {}


def links_kernel_library(path):
    """Whether the shared object at `path` needs libethercat.so.1 (the kernel
    master's library); None when it cannot be read."""
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return b"libethercat.so.1\0" in data


def kind():
    """USPACE or KERNEL."""
    env = os.environ.get("ECAT_MASTER", "").strip().lower()
    if env in (USPACE, KERNEL):
        return env
    path = os.path.join(lcnc_env.module_dir(), "ecat.so")
    if path not in _cache:
        _cache[path] = KERNEL if links_kernel_library(path) else USPACE
    return _cache[path]


def is_kernel():
    return kind() == KERNEL


def tool():
    """The master's command-line tool."""
    return "ethercat" if is_kernel() else "ethercat-uspace"
