"""The wiring of a configuration in the INI file, read back from ecat's own
HAL files (experiment, branch ini-config).

With the configuration in the INI file's [ETHERCAT], the HAL files are the
one place of what is connected: the joints, the inputs' and outputs' nets,
the parameters' values, the settings' hal-value and the HAL check at start
are not in [ETHERCAT] but read from ecatsetup.hal and ecatsetup-load.hal as
they are, so that a line changed there by hand applies. Write puts them
there again from the configuration (integrate.ecat_hal), and names the
lines of the files it would not make again (lost_lines) before it writes.
"""

import copy
import re

from . import config

# the configuration's keys that live in the HAL files (linuxcnc.*)
WIRING = ("joints", "nets", "params", "check-hal-at-start", "ready-to-motion")


def without_wiring(cfg):
    """A copy of the configuration without what the HAL files hold: for
    writing [ETHERCAT]."""
    out = copy.deepcopy(cfg)
    lc = out.get("linuxcnc")
    if isinstance(lc, dict):
        for k in WIRING:
            lc.pop(k, None)
        if not lc:
            out.pop("linuxcnc")
    for s in out.get("slaves") or []:
        for _, st in config.setting_params(s):
            st.pop("hal-value", None)
    return out


def _read(path):
    from . import integrate
    try:
        return integrate.read_text(path) if path else ""
    except OSError:
        return ""


def _number(text):
    """A setp value as the configuration holds it: a number when it is one."""
    if text in ("TRUE", "true"):
        return True
    if text in ("FALSE", "false"):
        return False
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            pass
    return text


def _sets(text):
    """[(pin, value)] of the setp lines."""
    from . import integrate
    return [(t[1], t[2]) for _, _, t in integrate.statements(text) if t[0] == "setp" and len(t) == 3]


def _nets(text):
    """[(signal, [pins])] of the net lines, in order."""
    from . import integrate
    return [integrate.net_pins(t) for _, _, t in integrate.statements(text)
            if t[0] == "net" and len(t) > 2]


def read(ini_path, cfg, base=True):
    """The configuration (changed in place, and returned) with its wiring
    from ecat's HAL files as they are now. base: leave out the lines Write
    makes of other things than the wiring (device files' HAL lines, pins of
    lines commented out in the machine's files), found by planning the
    configuration without nets."""
    from . import integrate
    own = integrate.own_files(ini_path)
    load, main = _read(own["load"]), _read(own["main"])
    if not load and not main:
        return cfg      # not written into LinuxCNC yet: what [ETHERCAT] says, if anything
    lc = cfg.setdefault("linuxcnc", {})
    for k in WIRING:
        lc.pop(k, None)
    settings = {}
    for s in cfg.get("slaves") or []:
        for name, st in config.setting_params(s):
            st.pop("hal-value", None)
            settings["%s.%s" % (s.get("name"), name)] = st

    from . import integrate as ig
    # ecatsetup-load.hal: the HAL check at start, the parameters, the settings' hal-value
    if any(t[:4] == ["loadusr", "-w", "ecatsetup", "--check-hal"]
           for _, _, t in ig.statements(load)):
        lc["check-hal-at-start"] = True
    scale_pins = {"%s.%s" % (d, x) for d in ig.drives(cfg) for x in ("pos-scale", "velo-scale")}
    params = []
    for pin, value in _sets(load):
        if pin in scale_pins:
            continue                    # the joints' scales: [JOINT_n]SCALE
        if pin in settings:
            settings[pin]["hal-value"] = _number(value)
        elif ig.is_own(cfg, pin):
            params.append({"pin": pin, "value": _number(value)})
        # another component's: not the configuration's (lost_lines names it)

    # ecatsetup.hal: ecat.0.ready to motion.enable left out, the joints, then the inputs' and outputs' nets
    if any(line.strip() == ig.READY_OFF for line in main.splitlines()):
        lc["ready-to-motion"] = False
    nets = _nets(main)
    homecomp = {int(m.group(1)) for pin, v in _sets(main)
                for m in [re.fullmatch(r"joint\.(\d+)\.request-custom-homing", pin)] if m and v == "1"}
    # a joint: a drive's pos-cmd on the signal of joint.N.motor-pos-cmd, in the
    # same line or the joint's half in a HAL file of the machine's own (net
    # x-pos-cmd <= joint.0.motor-pos-cmd there, net x-pos-cmd X.pos-cmd here)
    of_joint = {}
    user = []
    for path in ig.user_hal_files(ini_path):
        try:
            user += _nets(ig.read_hal(path, ini_path))
        except (OSError, ValueError):
            pass
    for sig, pins in nets + user:
        for p in pins:
            m = re.fullmatch(r"joint\.(\d+)\.motor-pos-cmd", p)
            if m:
                of_joint.setdefault(sig, int(m.group(1)))
    # the drive's pos-cmd in ecat's file, or in the machine's own (a joint taken
    # over: the user's lines stay where they are, the HAL principle of 2026-12-07)
    found = {}
    for sig, pins in nets + user:
        if sig not in of_joint:
            continue
        for d in ig.drives(cfg):
            if "%s.pos-cmd" % d in pins:
                found.setdefault(of_joint[sig], d)
    joints = []
    for n in sorted(found):
        j = {"joint": n, "slave": found[n]}
        if n in homecomp:
            j["homing"] = "homecomp"
        joints.append(j)
    if joints:
        lc["joints"] = joints
    if params:
        lc["params"] = params
    taken = set(ig.joint_pins(cfg))
    skip = set()
    if base:
        skip = {(sig, tuple(pins)) for sig, pins in _nets(_base_main(ini_path, cfg))}
    by_sig = {}
    for sig, pins in nets:
        if (sig, tuple(pins)) in skip:
            continue
        if not any(ig.is_own(cfg, p) for p in pins) or set(pins) <= taken:
            continue
        by_sig.setdefault(sig, [])
        for p in pins:
            if p not in by_sig[sig]:
                by_sig[sig].append(p)
    # the slaves' pins first, as the window puts them (integrate.set_net)
    out = [{"signal": sig, "pins": sorted(pins, key=lambda x: not ig.is_own(cfg, x))}
           for sig, pins in by_sig.items() if len(pins) >= 2]
    if out:
        lc["nets"] = out
    if not lc:
        cfg.pop("linuxcnc")
    return cfg


def _base_main(ini_path, cfg):
    """ecatsetup.hal as Write would make it for the configuration without its
    nets: the lines that are not the nets'."""
    from . import integrate
    import os
    c = copy.deepcopy(cfg)
    (c.get("linuxcnc") or {}).pop("nets", None)
    p = integrate.plan(ini_path, c, os.path.basename(ini_path), lost=False)
    names = integrate.target_names(ini_path)
    main = os.path.join(os.path.dirname(os.path.abspath(ini_path)), names["main"])
    for ch in p.changes:
        if os.path.abspath(ch.path) == os.path.abspath(main):
            return ch.new
    return _read(main)


def unknown_lines(ini_path):
    """{"load"/"main": [lines]} of ecat's HAL files as they are that the
    program does not make again from what it reads in them: lines changed by
    hand that are not the configuration's (another component's, a comment
    turned into a line ...), which Write would take out."""
    from . import integrate
    import os
    if not integrate.ini_holds_config(ini_path):
        return {}
    try:
        cfg = config.load(ini_path)
    except (OSError, ValueError):
        return {}
    p = integrate.plan(ini_path, cfg, os.path.basename(ini_path), lost=False)
    own = integrate.own_files(ini_path)
    out = {}
    for role, path in own.items():
        if not path:
            continue
        old = _read(path)
        new = next((c.new for c in p.changes if os.path.abspath(c.path) == os.path.abspath(path)), old)
        gone = lost_lines(old, new)
        if gone:
            out[role] = gone
    return out


def lost_lines(old, new):
    """The statements of a HAL file as it is (old) that Write's text (new)
    does not have: lines changed by hand that the program cannot make again."""
    from . import halcheck, integrate
    if halcheck.edited(old) is False:
        return []       # written by the program (with ethercat.yaml) and not changed since
    have = {tuple(t) for _, _, t in integrate.statements(new)}
    # a net is kept when its signal has its pins, in whatever order or line
    sig = {}
    for _, _, t in integrate.statements(new):
        if t[0] == "net" and len(t) > 2:
            name, pins = integrate.net_pins(t)
            sig.setdefault(name, set()).update(pins)

    def kept(t):
        if tuple(t) in have or t[:2] == ["loadrt", "ecat"]:
            return True
        if t[0] == "net" and len(t) > 2:
            name, pins = integrate.net_pins(t)
            if len(pins) == 1 and name == pins[0].replace(".", "-"):
                return True     # an open net the program makes (net y-pp-target y.pp-target)
            return set(pins) <= sig.get(name, set())
        return False
    lines = old.splitlines()
    return [" ".join(lines[a:b + 1]).strip() for a, b, t in integrate.statements(old) if not kept(t)]
