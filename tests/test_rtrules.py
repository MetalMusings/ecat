"""Tests of the real-time check's rule catalogue (rtrules.py and
ecatsetup/rtrules/*.yaml).

Every rule has evidence that makes it apply and evidence that does not, in
its own `tests:`; they are applied here to "a good computer" built the way a
real run is (a fake /proc and /sys tree, a measured run). The names a rule
uses must be names the evidence has, so that a typo cannot make a rule
silently never apply.

Run with: python3 -m unittest discover -s tests
"""

import ast
import copy
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
os.environ.setdefault("ECATSETUP_LINUXCNC_SERIES", "2.10")
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
if "ECATSETUP_TEST_STATE" not in os.environ:
    os.environ["ECATSETUP_TEST_STATE"] = os.environ["XDG_STATE_HOME"] = os.environ["TMPDIR"] = \
        __import__("tempfile").tempdir = __import__("tempfile").mkdtemp(prefix="ecatsetup-test-state-")
    __import__("atexit").register(__import__("shutil").rmtree, os.environ["ECATSETUP_TEST_STATE"], True)

from ecatsetup import rtcheck, rtrules  # noqa: E402
from test_rtcheck import fake_tree, write  # noqa: E402

SHIPPED = [rtrules.HERE]


def good_run(inv, late_us=8, poll=None, gpe_rates=None, correlations=None):
    """A measured 1 ms servo thread, late at most late_us."""
    run = rtcheck.Run("threads", "stress", 60, inv)
    s = rtcheck.CycleStats("servo-thread", 1000000)
    s.feed("1000000\n" * 200 + "%d\n%d\n" % (1000000 + late_us * 1000, 1000000 - late_us * 1000) +
           "1000000\n" * 200)
    run.stats = [s]
    run.rt_cpus = [3]
    run.times = {"servo-thread": {"period": 1000000, "tmax_us": 20.0,
                                  "funcs": {"ecat.read-all": 9.0, "motion-command-handler": 4.0}}}
    run.poll = poll or {"counters": {}, "values": {}}
    run.gpe_rates = gpe_rates or {}
    run.correlations = correlations or {}
    return run


class Base:
    """The evidence of a good computer: no rule applies."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.tmp.name
        roots = fake_tree(root)
        os.remove(os.path.join(roots.proc, "100", "comm"))           # no irqbalance
        for c in range(4):
            write(roots.sys, "devices/system/cpu/cpu%d/cpufreq/scaling_governor" % c, "performance\n")
        write(roots.sys, "module/pcie_aspm/parameters/policy", "default [performance] powersave\n")
        cls.roots = roots
        cls.inv = rtcheck.inventory(roots)
        cls.rules = rtrules.load(SHIPPED)
        cls.base = rtrules.evidence(cls.inv, good_run(cls.inv))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class TestCatalogue(Base, unittest.TestCase):
    def test_a_good_computer_gives_nothing(self):
        found = rtrules.analyse(self.base, self.rules)
        self.assertEqual([f.id for f in found], [])
        self.assertIn("No rule applies", rtrules.report(found, self.base))

    def test_every_rule_has_its_own_tests(self):
        self.assertGreaterEqual(len(self.rules), 30)
        for r in self.rules.values():
            t = r["tests"] or {}
            self.assertIn("present", t, r.id)
            self.assertIn("absent", t, r.id)
            self.assertTrue(r["source"], r.id)
            self.assertIn("seen-here", r.d, r.id)

    def ctx(self, overrides):
        c = copy.deepcopy(self.base)
        c.update(copy.deepcopy(overrides))
        return c

    def test_each_rule_applies_on_its_evidence_and_not_without(self):
        for r in self.rules.values():
            with self.subTest(rule=r.id):
                present = rtrules.analyse(self.ctx(r["tests"]["present"]), {r.id: r})
                self.assertEqual([f.id for f in present], [r.id], "present")
                absent = rtrules.analyse(self.ctx(r["tests"]["absent"]), {r.id: r})
                self.assertEqual([f.id for f in absent if f.id == r.id], [], "absent")

    def test_an_ipi_is_explained_and_not_moved(self):
        """RES, CAL, TLB, IWI are signals between CPUs: no "move that interrupt"."""
        item = {"key": "irq:RES", "label": "RES: Rescheduling interrupts", "with": 19, "of": 23,
                "expected": 0.4, "lift": 2.0}
        found = rtrules.analyse(self.ctx({"measured": True, "suspects": ["irq:RES"], "suspect_items": [item]}),
                                self.rules)
        ids = [f.id for f in found]
        self.assertIn("ipi-with-spikes", ids)
        self.assertNotIn("unexplained", ids)
        f = found[ids.index("ipi-with-spikes")]
        self.assertIn("not a device's interrupt that can be moved", " ".join(f.cause.split()))
        self.assertIn("19 of 23 spikes", f.evidence)

    def test_threads_without_stress_are_measured_again_under_load(self):
        r = {"measure-under-load": self.rules["measure-under-load"]}
        for load, way, want in (("as-used", "threads", True), ("rest", "threads", True),
                                ("stress", "threads", False), ("as-used", "attach", False)):
            found = rtrules.analyse(self.ctx({"measured": True, "load": load, "way": way}), r)
            self.assertEqual(bool(found), want, (load, way))

    def test_texts_have_every_name_filled(self):
        for r in self.rules.values():
            with self.subTest(rule=r.id):
                f, = [x for x in rtrules.analyse(self.ctx(r["tests"]["present"]), {r.id: r})]
                texts = [f.title, f.evidence, f.cause, f.action, f.effect, f.check, f.undo, f.kernel_param]
                texts += f.commands + f.undo_commands
                for t in texts:
                    if t:
                        self.assertNotIn("?", t.replace("?)", ""), t)
                if f.kind == "runtime" and f.commands:
                    self.assertTrue(f.undo_commands)

    def test_names_are_the_evidence_names(self):
        """A rule's names, and its item fields, exist in real evidence."""
        known = set(self.base) | {"item", "True", "False", "None"}
        # the item lists from a tree that has items in each
        items = {k: v for k, v in self.base.items() if isinstance(v, list) and v and isinstance(v[0], dict)}
        items.setdefault("funcs", self.base["funcs"])
        items.setdefault("suspect_items", [{"key": "irq:RES", "label": "RES", "with": 3, "of": 4, "expected": 0.1,
                                            "lift": 7.5}])
        for r in self.rules.values():
            tree = ast.parse(str(r["when"]), mode="eval")
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and node.id not in rtrules.FUNCTIONS:
                    self.assertIn(node.id, known, "%s: %s" % (r.id, node.id))
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                        and node.value.id == "item":
                    self.assertTrue(items.get(r.each), "%s: no items of %s to check" % (r.id, r.each))
                    self.assertIn(node.attr, items[r.each][0], "%s: item.%s" % (r.id, node.attr))
            for t in [r["title"], r["evidence"]] + list((r["action"] or {}).get("commands") or []):
                for m in rtrules._FIELD.finditer(str(t or "")):
                    head = m.group(1).split(".")[0]
                    self.assertIn(head, known, "%s: {%s}" % (r.id, m.group(1)))
                    if head == "item" and "." in m.group(1):
                        self.assertIn(m.group(1).split(".")[1], items[r.each][0], "%s: {%s}" % (r.id, m.group(1)))


class TestExpressions(unittest.TestCase):
    def ev(self, text, **ctx):
        return rtrules.evaluate(rtrules.compile_expr(text), ctx)

    def test_values(self):
        self.assertTrue(self.ev("a and b > 2", a=True, b=3))
        self.assertTrue(self.ev("'x' in l", l=["x"]))
        self.assertTrue(self.ev("'x' not in l", l=None))
        self.assertFalse(self.ev("missing > 2"))                # None compared: false
        self.assertEqual(self.ev("item.rate * 2", item={"rate": 3}), 6)
        self.assertIsNone(self.ev("item.nope", item={}))
        self.assertEqual(self.ev("cmd['i915.enable_dc']", cmd={"i915.enable_dc": "0"}), "0")
        self.assertTrue(self.ev("re(n, 'xhci|ehci')", n="xhci_hcd"))
        self.assertEqual(self.ev("set(a) & set(b)", a=[1, 2], b=[2]), {2})
        self.assertEqual(self.ev("len(x)", x=None), 0)
        self.assertIsNone(self.ev("a / b", a=1, b=0))

    def test_refused(self):
        for text in ("item.__class__", "open('x')", "(lambda: 1)()", "[x for x in y]",
                     "a.b()", "__import__('os')"):
            with self.subTest(text=text):
                with self.assertRaises(rtrules.RuleError):
                    rtrules.compile_expr(text)

    def test_fill(self):
        c = {"a": 3.14159, "item": {"irq": "40", "aff": [0, 1, 2]}, "l": ["x", "y"]}
        self.assertEqual(rtrules.fill("{a:.1f} {item.irq} {item.aff} {l}", c), "3.1 40 0-2 x, y")
        self.assertEqual(rtrules.fill("{nope} {item.__class__}", c), "? ?")


RULE = """
- id: %(id)s
  title: T
  when: "%(when)s"
  gain: low
  cause: c
  action: {kind: %(kind)s, text: t%(cmds)s}
  source: [{text: s}]
  seen-here: null
  tests: {present: {}, absent: {}}
"""


class TestLoading(unittest.TestCase):
    def write(self, d, name, **kw):
        kw.setdefault("cmds", "")
        kw.setdefault("kind", "advice")
        with open(os.path.join(d, name), "w") as f:
            f.write(RULE % kw)

    def test_user_rule_replaces_shipped(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.write(a, "x.yaml", id="r1", when="vm")
            self.write(b, "y.yaml", id="r1", when="battery")
            with mock.patch.dict(os.environ, {"ECATSETUP_RTRULES": a + os.pathsep + b}):
                r = rtrules.load()
            self.assertEqual(r["r1"]["when"], "battery")

    def test_a_changed_file_is_read_again(self):
        """Files are parsed once while unchanged; a change (or a caller that
        changes its rules) is never hidden by that."""
        with tempfile.TemporaryDirectory() as a:
            self.write(a, "x.yaml", id="r1", when="vm")
            r = rtrules.load([a])
            self.assertEqual(r["r1"]["when"], "vm")
            for _ in range(2):      # the first load's result and a cached one
                r["r1"].d["when"] = "changed by a caller"
                r = rtrules.load([a])
                self.assertEqual(r["r1"]["when"], "vm")
            self.write(a, "x.yaml", id="r1", when="battery")
            self.assertEqual(rtrules.load([a])["r1"]["when"], "battery")

    def test_bad_rules_are_refused(self):
        with tempfile.TemporaryDirectory() as a:
            self.write(a, "x.yaml", id="r1", when="vm", kind="runtime", cmds=", commands: [x]")
            with self.assertRaisesRegex(rtrules.RuleError, "undo commands"):
                rtrules.load([a])
        with tempfile.TemporaryDirectory() as a:
            self.write(a, "x.yaml", id="r1", when="item.__dict__")
            with self.assertRaises(rtrules.RuleError):
                rtrules.load([a])
        with tempfile.TemporaryDirectory() as a:
            self.write(a, "x.yaml", id="r1", when="vm", kind="soon")
            with self.assertRaisesRegex(rtrules.RuleError, "kind"):
                rtrules.load([a])


class TestAnalysis(Base, unittest.TestCase):
    def test_fallback_only_for_items_nobody_explains(self):
        c = copy.deepcopy(self.base)
        c["irqs"] = [{"irq": "125", "name": "xhci_hcd", "on_rt": True, "managed": False, "rate_rt": 50,
                      "affinity_text": "3", "io_nic": False},
                     {"irq": "40", "name": "foo", "on_rt": True, "managed": False, "rate_rt": 50,
                      "affinity_text": "3", "io_nic": False}]
        found = rtrules.analyse(c, self.rules)
        ids = sorted((f.id, f.item["irq"]) for f in found)
        self.assertEqual(ids, [("irq-on-rt-cpu", "40"), ("usb-irq-on-rt-cpu", "125")])
        usb = [f for f in found if f.id == "usb-irq-on-rt-cpu"][0]
        self.assertEqual(usb.commands, ["echo 0-2 > /proc/irq/125/smp_affinity_list"])
        self.assertEqual(usb.undo_commands, ["echo 3 > /proc/irq/125/smp_affinity_list"])

    def test_unexplained_suspects(self):
        c = copy.deepcopy(self.base)
        sus = [{"key": "irq:MCP", "label": "MCP: Machine check polls", "with": 15, "of": 23,
                "expected": 0.2, "lift": 3.3},
               {"key": "idle:3:C6", "label": "CPU 3 enters idle state C6", "with": 9, "of": 10,
                "expected": 0.1, "lift": 9}]
        c.update(suspect_items=sus, suspects=[x["key"] for x in sus], idle_suspect=True,
                 deep_states=[{"cpu": 3, "state": "state2", "name": "C6", "latency_us": 170, "path": "/p"}],
                 deepest_idle_us=170, deep_states_text="C6 (170 us)", disable_deep_cmds="echo 1 > /p",
                 enable_deep_cmds="echo 0 > /p")
        found = rtrules.analyse(c, self.rules)
        ids = [f.id for f in found]
        self.assertIn("deep-idle-states", ids)          # explains idle:3:C6 (its key "idle:")
        un = [f for f in found if f.id == "unexplained"]
        self.assertEqual([f.keys for f in un], [["irq:MCP"]])
        self.assertIn("15 of 23", un[0].text())
        # runtime and permanent changes first, advice last
        self.assertLess(ids.index("deep-idle-states"), ids.index("unexplained"))


class TestOneCycle(Base, unittest.TestCase):
    """Two frames a cycle (master.dc.turnaround-cycles: 1) in the Real-time check."""

    def test_one_cycle_from_the_bus(self):
        """Two frames a cycle: one cycle's room, input frames late, a fall-back to two."""
        run = good_run(self.inv)                     # 1 ms
        run.bus = {"seconds": 60.0, "chosen": 2, "turnaround": {"2": 60}, "input_late": 0,
                   "timing": {"send-offset-max": 60000, "read-offset-min": 400, "auto-shift-margin": 50000,
                              "auto-shift-input-margin": 50000}}
        ctx = rtrules.evidence(self.inv, run)
        # 1000 + 0.4 - 60 - 50 - 50 µs, less 40 µs for the input frame (no round trip measured)
        self.assertEqual(ctx["one_room_us"], 800.4)
        self.assertEqual(ctx["one_wait_us"], 40.0)
        self.assertIn("40 µs", ctx["one_wait_text"])
        ctx["ethercat"] = True
        ids = lambda c: [f.id for f in rtrules.analyse(c, self.rules) if f.id.startswith("ethercat-")]
        self.assertIn("ethercat-one-cycle-fits", ids(ctx))
        # little room: nothing
        run.bus["timing"]["send-offset-max"] = 880000
        ctx = dict(rtrules.evidence(self.inv, run), ethercat=True)
        self.assertEqual(ctx["one_room_us"], -19.6)
        self.assertNotIn("ethercat-one-cycle-fits", ids(ctx))
        # chosen, but two measured
        run.bus.update(chosen=1, turnaround={"2": 30, "1": 30})
        ctx = dict(rtrules.evidence(self.inv, run), ethercat=True)
        self.assertEqual(ctx["one_wait_us"], 0.0)
        self.assertEqual(ctx["turn_seen_text"], "1, 2")
        self.assertIn("ethercat-one-cycle-fell-back", ids(ctx))
        self.assertNotIn("ethercat-one-cycle-fits", ids(ctx))
        # one cycle, input frames late: 120 of 60 000 cycles
        run.bus.update(turnaround={"1": 60}, input_late=120)
        ctx = dict(rtrules.evidence(self.inv, run), ethercat=True)
        self.assertEqual(ctx["input_late_pct"], "0.20 %")
        self.assertEqual(ids(ctx), ["ethercat-input-frames-late"])
        run.bus.update(input_late=30)                # 0.05 %: nothing
        self.assertEqual(ids(dict(rtrules.evidence(self.inv, run), ethercat=True)), [])
        # no timing parameters (an older component): no room
        run.bus["timing"] = {}
        self.assertIsNone(rtrules.evidence(self.inv, run)["one_room_us"])

    def test_slaves_times_around_sync0(self):
        """The slaves' own times around SYNC0: more than half the cycle is a finding."""
        run = good_run(self.inv)                     # 1 ms
        run.bus = {"seconds": 60.0, "chosen": 2, "turnaround": {"2": 60}, "input_late": 0, "timing": {},
                   "slaves": {"X-drive": {"in": 39000, "out": 40900}, "Y-drive": {"in": 39200}}}
        ids = lambda c: [f.id for f in rtrules.analyse(c, self.rules) if f.id == "ethercat-slaves-slow"]
        ctx = dict(rtrules.evidence(self.inv, run), ethercat=True)
        self.assertEqual((ctx["slave_out_name"], ctx["slave_out_us"]), ("X-drive", 40.9))
        self.assertEqual((ctx["slave_in_name"], ctx["slave_in_us"]), ("Y-drive", 39.2))
        self.assertEqual(ctx["slave_need_us"], 80.1)
        self.assertEqual(ids(ctx), [])
        run.bus["slaves"]["X-drive"]["out"] = 470900
        ctx = dict(rtrules.evidence(self.inv, run), ethercat=True)
        self.assertEqual(ctx["slave_period_us"], 1021)
        self.assertEqual(ids(ctx), ["ethercat-slaves-slow"])
        # not measured: nothing
        run.bus["slaves"] = {}
        ctx = dict(rtrules.evidence(self.inv, run), ethercat=True)
        self.assertIsNone(ctx["slave_need_us"])
        self.assertEqual(ids(ctx), [])


class TestEndToEnd(unittest.TestCase):
    """From a fake tree and a fake run to the finding, as a user's run goes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.rules = rtrules.load(SHIPPED)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_gpe_storm(self):
        roots = fake_tree(self.root)
        write(roots.sys, "firmware/acpi/interrupts/gpe6F", "  450123  EN  enabled  unmasked\n")
        write(roots.sys, "firmware/acpi/interrupts/gpe6D", "      36  EN  enabled  unmasked\n")
        inv = rtcheck.inventory(roots)
        self.assertEqual(inv.data["gpes"], {"gpe6F": 450123, "gpe6D": 36})
        corr = {"servo-thread": {"threshold_us": 40, "spikes": 12, "window_ms": 11, "counters": [
            {"key": "gpe:all", "label": "ACPI GPEs (all)", "with": 11, "of": 12, "expected": 0.05, "lift": 18}]}}
        run = good_run(inv, late_us=310, gpe_rates={"gpe6F": 41.5}, correlations=corr,
                       poll={"counters": {"gpe:all": {"label": "ACPI GPEs (all)", "total": 2490, "per_s": 41.5}},
                             "values": {}})
        found = rtrules.analyse(rtrules.evidence(inv, run), self.rules)
        gpe = [f for f in found if f.id == "acpi-gpe-storm"]
        self.assertEqual(len(gpe), 1)
        self.assertEqual(gpe[0].commands, ["echo disable > /sys/firmware/acpi/interrupts/gpe6F"])
        self.assertEqual(gpe[0].kernel_param, "acpi_mask_gpe=0x6F")
        self.assertNotIn("unexplained", [f.id for f in found])     # the GPE rule explains gpe:all

    def test_ethercat_without_irq_cpu(self):
        """The training case here: irq-cpu taken away, the card's interrupts on CPUs 0-2."""
        roots = fake_tree(self.root)
        for irq in ("125", "126"):
            write(roots.proc, "irq/%s/effective_affinity_list" % irq, "0-2\n")
        cfg = os.path.join(self.root, "cfg")
        write(cfg, "m.ini", "[EMCMOT]\nSERVO_PERIOD = 250000\n[HAL]\nHALFILE = m.hal\n")
        write(cfg, "m.hal", "loadrt ecat config=ethercat.yaml\n")
        write(cfg, "ethercat.yaml", "master:\n  interface: enp2s0\nslaves: []\n")
        inv = rtcheck.inventory(roots, ini=os.path.join(cfg, "m.ini"))
        self.assertEqual(inv.data["io_nics"], ["enp2s0"])
        ctx = rtrules.evidence(inv, None)
        found = [f for f in rtrules.analyse(ctx, self.rules) if f.id == "ethercat-nic-irq-cpu"]
        # one finding for the card, every interrupt in its evidence
        self.assertEqual(len(found), 1)
        self.assertEqual(sorted(i["irq"] for i in found[0].items), ["125", "126"])
        self.assertIn("IRQ 125", found[0].evidence)
        self.assertIn("IRQ 126", found[0].evidence)
        self.assertEqual(sorted(found[0].keys), ["irq:125", "irq:126"])
        self.assertIn("irq-cpu: 3", found[0].action)
        # IgH's kernel master has no irq-cpu: the rule is for the userspace master
        with mock.patch.dict(os.environ, {"ECAT_MASTER": "kernel"}):
            ctx = rtrules.evidence(inv, None)
        self.assertTrue(ctx["kernel_master"])
        self.assertNotIn("ethercat-nic-irq-cpu", [f.id for f in rtrules.analyse(ctx, self.rules)])
        # with irq-cpu set (on the real-time CPU), nothing to say, and the
        # general "move it off" rule leaves EtherCAT's card alone
        for irq in ("125", "126"):
            write(roots.proc, "irq/%s/effective_affinity_list" % irq, "3\n")
        inv = rtcheck.inventory(roots, ini=os.path.join(cfg, "m.ini"))
        ids = [f.id for f in rtrules.analyse(rtrules.evidence(inv, good_run(inv, poll={"counters": {
            "irq:125": {"label": "IRQ 125 (enp2s0)", "total": 1000, "per_s": 500}}, "values": {}})), self.rules)]
        self.assertNotIn("ethercat-nic-irq-cpu", ids)
        self.assertNotIn("irq-on-rt-cpu", ids)

    def test_a_realtek_card_on_ethercat(self):
        """The 2026-11-29 case: an r8169 card (its interrupt without a thread) as
        EtherCAT's, at 1 ms. Without an isolated CPU: ethercat-nic-softirq; with one
        and the interrupt elsewhere: ethercat-nic-irq-cpu, at any period; with
        irq-cpu on the isolated CPU, or threaded NAPI: neither."""
        from test_rtcheck import add_realtek
        roots = fake_tree(self.root, isolated="")
        add_realtek(roots, napi=0)
        cfg = os.path.join(self.root, "cfg")
        write(cfg, "m.ini", "[EMCMOT]\nSERVO_PERIOD = 1000000\n[HAL]\nHALFILE = m.hal\n")
        write(cfg, "m.hal", "loadrt ecat config=ethercat.yaml\n")
        write(cfg, "ethercat.yaml", "master:\n  interface: enp1s0\nslaves: []\n")
        ini = os.path.join(cfg, "m.ini")

        def ids():
            inv = rtcheck.inventory(roots, ini=ini)
            return [f.id for f in rtrules.analyse(rtrules.evidence(inv, None), self.rules)]
        found = ids()
        self.assertIn("ethercat-nic-softirq", found)
        self.assertNotIn("ethercat-nic-irq-cpu", found)
        write(roots.sys, "devices/system/cpu/isolated", "3\n")
        found = ids()
        self.assertNotIn("ethercat-nic-softirq", found)
        self.assertIn("ethercat-nic-irq-cpu", found)
        write(roots.proc, "irq/138/effective_affinity_list", "3\n")
        found = ids()
        self.assertNotIn("ethercat-nic-irq-cpu", found)
        self.assertNotIn("ethercat-nic-softirq", found)
        # threaded NAPI, no isolated CPU: the softirq rule is quiet
        write(roots.sys, "devices/system/cpu/isolated", "\n")
        write(roots.sys, "class/net/enp1s0/threaded", "1\n")
        self.assertNotIn("ethercat-nic-softirq", ids())
        # an Intel card with interrupt threads at 1 ms: neither rule
        write(cfg, "ethercat.yaml", "master:\n  interface: enp2s0\nslaves: []\n")
        found = ids()
        self.assertNotIn("ethercat-nic-softirq", found)
        self.assertNotIn("ethercat-nic-irq-cpu", found)

    def test_eee_enabled_but_inactive(self):
        """ethtool's "enabled - inactive": the link partner does not do EEE, so no
        power saving happens (seen on a Realtek card against the plasma bus)."""
        roots = fake_tree(self.root)
        inv = rtcheck.inventory(roots)
        self.assertTrue(rtrules.evidence(inv, None)["nics"][0]["eee_on"])     # "enabled - active"
        inv.data["nics"][0]["eee"] = "enabled - inactive"
        self.assertFalse(rtrules.evidence(inv, None)["nics"][0]["eee_on"])
        inv.data["nics"][0]["eee"] = "disabled"
        self.assertFalse(rtrules.evidence(inv, None)["nics"][0]["eee_on"])

    def test_ini_references_in_loadrt(self):
        """As EtherCAT Setup writes it: config=[ETHERCAT]CONFIG (and hm2_eth's
        board_ip from the INI): halcmd -i substitutes them, so must the check."""
        roots = fake_tree(self.root)
        cfg = os.path.join(self.root, "cfg")
        write(cfg, "m.ini", "[EMCMOT]\nSERVO_PERIOD = 500000\n[ETHERCAT]\nCONFIG = bus.yaml\n"
              "[HAL]\nHALFILE = ethercat-load.hal\nHALFILE = m.hal\n")
        write(cfg, "ethercat-load.hal", "loadrt ecat config=[ETHERCAT]CONFIG\n")
        write(cfg, "m.hal", "loadrt [EMCMOT]EMCMOT servo_period_nsec=[EMCMOT]SERVO_PERIOD\n")
        write(cfg, "bus.yaml", "master:\n  interface: enp2s0\nslaves: []\n")
        inv = rtcheck.inventory(roots, ini=os.path.join(cfg, "m.ini"))
        self.assertEqual(inv.data["io_nics"], ["enp2s0"])
        loads, _ = rtcheck.hal_loads(os.path.join(cfg, "m.ini"))
        # a reference the INI does not have stays as it is
        self.assertIn(["loadrt", "[EMCMOT]EMCMOT", "servo_period_nsec=500000"], loads)

    def test_mesa_card_found_by_its_address(self):
        roots = fake_tree(self.root)
        # 10.10.10.0/24 on enp2s0 (little-endian hex, as the kernel writes it)
        write(roots.proc, "net/route", "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
              "wlan0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
              "enp2s0\t000A0A0A\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n")
        cfg = os.path.join(self.root, "cfg")
        write(cfg, "m.ini", "[EMCMOT]\nSERVO_PERIOD = 1000000\n[HAL]\nHALFILE = m.hal\n")
        write(cfg, "m.hal", 'loadrt hostmot2\nloadrt hm2_eth board_ip="10.10.10.10"\n')
        inv = rtcheck.inventory(roots, ini=os.path.join(cfg, "m.ini"))
        self.assertEqual(inv.data["io_nics"], ["enp2s0"])
        self.assertEqual(inv.data["default_route"], "wlan0")
        ids = {f.id: f for f in rtrules.analyse(rtrules.evidence(inv, None), self.rules)}
        self.assertEqual(ids["mesa-nic-coalescing"].commands, ["ethtool -C enp2s0 rx-usecs 0"])
        self.assertEqual(ids["mesa-nic-coalescing"].undo_commands, ["ethtool -C enp2s0 rx-usecs 3"])
        self.assertIn("io-nic-eee", ids)
        self.assertNotIn("io-nic-carries-lan", ids)

    def test_isolated_cpu_no_thread_uses(self):
        """zx45 (blind test): an i3 with siblings 0+2 and 1+3, isolcpus=1,2,3,
        the threads on 3: CPU 2 is isolated for nothing; 1 is 3's sibling."""
        for isolated, flags, want in (("1-3", "", "isolcpus=1,3"),
                                      ("1-3", "managed_irq,domain,", "isolcpus=managed_irq,domain,1,3"),
                                      ("1,3", "", None)):
            with self.subTest(isolated=isolated, flags=flags):
                roots = fake_tree(os.path.join(self.root, isolated + flags), isolated=isolated, smt=True)
                write(roots.proc, "cmdline", "ro quiet isolcpus=%s%s\n" % (flags, isolated.replace("-", ",2,")
                                                                             if "-" in isolated else isolated))
                inv = rtcheck.inventory(roots)
                found = {f.id: f for f in rtrules.analyse(rtrules.evidence(inv, good_run(inv)), self.rules)}
                self.assertNotIn("smt-sibling", found)
                if want is None:
                    self.assertNotIn("isolated-cpu-unused", found)
                else:
                    self.assertEqual(found["isolated-cpu-unused"].kernel_param, want)
                    self.assertIn("CPU 2 isolated", found["isolated-cpu-unused"].title)
        # before a run the threads' CPU is only a guess: nothing said yet
        inv = rtcheck.inventory(fake_tree(os.path.join(self.root, "guess"), isolated="1-3", smt=True))
        inv.data.pop("rt_cpu", None)            # no HAL running, no run
        self.assertNotIn("isolated-cpu-unused", [f.id for f in rtrules.analyse(rtrules.evidence(inv, None),
                                                                                  self.rules)])

    def test_mesa_card_interrupt_to_the_real_time_cpu(self):
        roots = fake_tree(self.root)
        write(roots.proc, "net/route", "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
              "enp2s0\t000A0A0A\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n")
        write(roots.proc, "irq/125/effective_affinity_list", "0-2\n")
        cfg = os.path.join(self.root, "cfg")
        write(cfg, "m.ini", "[EMCMOT]\nSERVO_PERIOD = 1000000\n[HAL]\nHALFILE = m.hal\n")
        write(cfg, "m.hal", 'loadrt hostmot2\nloadrt hm2_eth board_ip="10.10.10.10"\n')
        inv = rtcheck.inventory(roots, ini=os.path.join(cfg, "m.ini"))
        found = {f.id: f for f in rtrules.analyse(rtrules.evidence(inv, None), self.rules)}
        f = found["mesa-nic-irq-cpu"]
        self.assertEqual(f.commands, ["echo 3 > /proc/irq/125/smp_affinity_list"])
        self.assertEqual(f.undo_commands, ["echo 0-2 > /proc/irq/125/smp_affinity_list"])
        self.assertEqual(f.item["irq"], "125")         # not the managed queue 126
        # once there, neither this rule nor the general "move it off" says anything
        write(roots.proc, "irq/125/effective_affinity_list", "3\n")
        inv = rtcheck.inventory(roots, ini=os.path.join(cfg, "m.ini"))
        ids = [f.id for f in rtrules.analyse(rtrules.evidence(inv, good_run(inv, late_us=40, poll={"counters": {
            "irq:125": {"label": "IRQ 125 (enp2s0)", "total": 1000, "per_s": 1000}}, "values": {}})), self.rules)]
        self.assertNotIn("mesa-nic-irq-cpu", ids)
        self.assertNotIn("irq-on-rt-cpu", ids)

    def test_ethtool_missing(self):
        """Without ethtool the coalescing and EEE rules are quiet for want of
        data, and the list must say so (zx45's question)."""
        roots = fake_tree(self.root)
        write(roots.proc, "net/route", "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
              "enp2s0\t000A0A0A\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n")
        cfg = os.path.join(self.root, "cfg")
        write(cfg, "m.ini", "[EMCMOT]\nSERVO_PERIOD = 1000000\n[HAL]\nHALFILE = m.hal\n")
        write(cfg, "m.hal", 'loadrt hostmot2\nloadrt hm2_eth board_ip="10.10.10.10"\n')
        ini = os.path.join(cfg, "m.ini")
        ids = [f.id for f in rtrules.analyse(rtrules.evidence(rtcheck.inventory(roots, ini=ini), None), self.rules)]
        self.assertNotIn("ethtool-missing", ids)
        self.assertIn("mesa-nic-coalescing", ids)
        roots._run = lambda argv: None                 # no ethtool
        inv = rtcheck.inventory(roots, ini=ini)
        self.assertIn("sudo apt install ethtool", inv.fact("ethtool").value)
        found = {f.id: f for f in rtrules.analyse(rtrules.evidence(inv, None), self.rules)}
        self.assertIn("ethtool-missing", found)
        self.assertIn("enp2s0", found["ethtool-missing"].evidence)
        self.assertNotIn("mesa-nic-coalescing", found)

    def test_run_from_json(self):
        """A saved run gives the same findings (a user's file becomes a test)."""
        roots = fake_tree(self.root)
        inv = rtcheck.inventory(roots)
        run = good_run(inv, late_us=60)
        run.stats[0].anchor = (0, 0)
        back = rtcheck.Run.from_json(json.loads(json.dumps(run.to_json())))
        a = [f.to_json() for f in rtrules.analyse(rtrules.evidence(inv, run), self.rules)]
        b = [f.to_json() for f in rtrules.analyse(rtrules.evidence(back.inventory, back), self.rules)]
        self.assertEqual(a, b)
        self.assertTrue(a)


class TestRecordedRun(unittest.TestCase):
    """A real run (here, 2026-11-17: threads only, 30 s under stress-ng, as root):
    its findings come out the same from the file."""

    def test_findings(self):
        path = os.path.join(os.path.dirname(__file__), "data", "rt", "run-n100-stress-root.json")
        run = rtcheck.Run.load_file(path)
        self.assertTrue(run.root and run.smi_measured)
        self.assertEqual(run.rt_cpus, [3])
        ctx = rtrules.evidence(run.inventory, run)
        self.assertGreater(ctx["late_max_us"], 20)
        self.assertEqual(ctx["smi_count"], 0)
        found = rtrules.analyse(ctx, rtrules.load(SHIPPED))
        ids = [f.id for f in found]
        for rule in ("governor-not-performance", "turbo-on", "i915-display-power"):
            self.assertIn(rule, ids)
        # EtherCAT's card on the real-time CPU is right: no rule moves it
        self.assertNotIn("irq-on-rt-cpu", ids)
        self.assertNotIn("isolcpus-without-managed-irq", ids)
        # RES came with the spikes: a signal between CPUs, explained as such (it was
        # "no rule knows it" with the advice to move it, which cannot be done)
        self.assertIn("ipi-with-spikes", ids)
        self.assertEqual([f for f in found if f.id == "unexplained"], [])


if __name__ == "__main__":
    unittest.main()
