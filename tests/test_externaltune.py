import json
import os
# the user's own settings.yaml (theme, language) must not count
os.environ["ECATSETUP_SETTINGS"] = os.path.join(os.path.dirname(__file__), "no-such-dir", "settings.yaml")
import socket
import stat
import sys
import tempfile
import textwrap
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ecatsetup import externaltune, testmode  # noqa: E402

A6 = {"position": 4, "name": "drive-4", "profile": "cia402", "cia402": {"mode": "csp"},
      "identity": {"vendor": "0x00400000", "product": "0x00000715"},
      "settings": [{"object": "0x6060:00", "type": "SINT", "value": 8},
                   {"object": "0x2001:02", "type": "UINT", "value": 400},
                   {"object": "0x2000:06", "type": "UINT", "param": "a6-level"},
                   {"object": "0x2000:02", "type": "UINT", "value": 1}]}
ECT60 = {"position": 0, "name": "drive-0", "profile": "cia402",
         "identity": {"vendor": "0x00000A88", "product": "0x0A880002"}}
CFG = {"ecat": 1, "master": {"interface": "enp2s0"}, "slaves": [ECT60, A6]}
SETTINGS = {"scale": 838860.8, "max-velocity": 100.0, "max-acceleration": 3000.0,
            "travel": 30.0, "following-error": 5.0}
TUNER = externaltune.TUNERS[0]


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class FakeProc:
    def __init__(self):
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.returncode = -9


class FakeResponse:
    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestWhich(unittest.TestCase):
    def test_the_a6_has_a_tuner_and_the_ect60_none(self):
        self.assertIs(externaltune.tuner_for(A6), TUNER)
        self.assertIsNone(externaltune.tuner_for(ECT60))
        self.assertIsNone(externaltune.tuner_for({}))

    def test_the_program_on_the_path_or_in_its_venv(self):
        self.assertEqual(externaltune.find_program(TUNER, which=lambda c: "/usr/bin/" + c),
                         "/usr/bin/djr_a6_autotune")
        with tempfile.TemporaryDirectory() as d:
            t = externaltune.Tuner("T", "tuner", "u", [], [], venvs=(d,))
            self.assertIsNone(externaltune.find_program(t, which=lambda c: None))
            p = os.path.join(d, "tuner")
            with open(p, "w") as f:
                f.write("#!/bin/sh\n")
            os.chmod(p, 0o755)
            self.assertEqual(externaltune.find_program(t, which=lambda c: None), p)

    def test_what_it_tunes(self):
        self.assertTrue(TUNER.tunes(0x2001, 0x02))
        self.assertTrue(TUNER.tunes(0x2000, 6))
        self.assertFalse(TUNER.tunes(0x2000, 2))
        self.assertFalse(TUNER.tunes(0x6060, 0))


class TestSetup(unittest.TestCase):
    def test_from_the_drive_test(self):
        s = externaltune.setup(CFG, A6, SETTINGS)
        self.assertEqual(s["interface"], "enp2s0")
        self.assertEqual(s["cycle_us"], 1000)
        a, = s["axes"]
        self.assertEqual((a["name"], a["slave"], a["unit"], a["direction"]), ("drive-4", 4, "mm", 1))
        self.assertAlmostEqual(a["counts_per_unit"], 838860.8)
        self.assertEqual((a["travel_neg"], a["travel_pos"]), (30.0, 30.0))
        self.assertEqual((a["max_vel"], a["max_accel"], a["ferr_trip"]), (100.0, 3000.0, 5.0))
        self.assertEqual(a["max_jerk"], 120000.0)

    def test_the_ini_wins_and_names_the_joint(self):
        ini = {"joint": 2, "MAX_VELOCITY": 40.0, "MAX_ACCELERATION": 500.0, "FERROR": 1.0}
        s = externaltune.setup(CFG, A6, dict(SETTINGS, scale=-1000.0), ini, period=500000)
        a, = s["axes"]
        self.assertEqual(s["cycle_us"], 500)
        self.assertEqual((a["name"], a["max_vel"], a["max_accel"], a["ferr_trip"]),
                         ("J2", 40.0, 500.0, 1.0))
        self.assertEqual((a["counts_per_unit"], a["direction"]), (1000.0, -1))
        self.assertEqual(a["max_jerk"], 50000.0)

    def test_settings_ecat_would_write_over_the_tuning(self):
        self.assertEqual(externaltune.conflicts(A6, TUNER),
                         ["0x2001:02 = 400", "0x2000:06 = a HAL parameter"])
        self.assertEqual(externaltune.conflicts(ECT60, TUNER), [])


class TestHandover(unittest.TestCase):
    def handover(self, answers, proc=None, hal=False, master=False):
        self.proc = proc or FakeProc()
        self.calls = []
        self.clock = Clock()

        def urlopen(req, timeout=None):
            body = json.loads(req.data.decode()) if req.data else None
            self.calls.append((req.get_method(), req.full_url, body))
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return FakeResponse(a)

        self.argv = []

        def popen(argv, **kw):
            self.argv.append(argv)
            return self.proc
        return externaltune.Handover(TUNER, "/x/djr_a6_autotune", {"axes": [1]}, clock=self.clock,
                                     popen=popen, urlopen=urlopen, hal_running=lambda: hal,
                                     master_running=lambda: master)

    def test_started_given_the_drive_and_closed(self):
        h = self.handover([urllib.error.URLError("refused"), {"state": "idle"},
                           {"setup": {}, "warnings": ["w1"]}])
        h.start()
        self.assertEqual(self.argv, [["/x/djr_a6_autotune", "serve", "--host", "127.0.0.1",
                                      "--port", "8765"]])
        self.assertEqual(h.step(), "starting")      # not listening yet
        self.assertEqual(h.step(), "running")
        self.assertEqual(self.calls[1][:2], ("GET", "http://127.0.0.1:8765/api/status"))
        self.assertEqual(self.calls[2], ("PUT", "http://127.0.0.1:8765/api/setup", {"axes": [1]}))
        self.assertEqual(h.warnings, ["w1"])
        self.assertEqual(h.step(), "running")
        self.proc.returncode = 0                    # the user closed it
        self.assertEqual(h.step(), "ended")

    def test_not_while_hal_or_the_master_holds_the_card(self):
        for hal, master in ((True, False), (False, True)):
            h = self.handover([], hal=hal, master=master)
            with self.assertRaises(testmode.TestError):
                h.start()
            self.assertEqual(self.argv, [])

    def test_no_answer_ends_it(self):
        h = self.handover([urllib.error.URLError("refused")] * 3)
        h.start()
        self.assertEqual(h.step(), "starting")
        self.clock.t += externaltune.START_TIMEOUT + 1
        self.assertEqual(h.step(), "failed")
        self.assertTrue(self.proc.terminated)
        self.assertIn("did not answer", h.error)

    def test_it_ended_before_it_was_ready(self):
        h = self.handover([])
        h.start()
        self.proc.returncode = 1
        self.assertEqual(h.step(), "failed")
        self.assertIn("exit 1", h.error)

    def test_a_refused_setup(self):
        import io
        err = urllib.error.HTTPError("u", 400, "Bad Request", {},
                                     io.BytesIO(b'{"error": "axis J0: travel must be >= 0"}'))
        h = self.handover([{"state": "idle"}, err])
        h.start()
        self.assertEqual(h.step(), "failed")
        self.assertIn("travel must be >= 0", h.error)
        self.assertTrue(self.proc.terminated)


FAKE_PROGRAM = textwrap.dedent('''\
    #!%s
    # a stand-in for the tuning program: its serve command, /api/status and PUT /api/setup
    import http.server, json, sys
    port = int(sys.argv[sys.argv.index("--port") + 1])
    out = sys.argv[0] + ".setup"

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, body):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply({"state": "idle"})

        def do_PUT(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with open(out, "w") as f:
                json.dump(body, f)
            self.reply({"setup": body, "warnings": []})
            raise SystemExit(0)     # "the user closed it"

    http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
    ''' % sys.executable)


class TestWithAProgram(unittest.TestCase):
    def test_a_program_takes_the_setup(self):
        with tempfile.TemporaryDirectory() as d:
            prog = os.path.join(d, "djr_a6_autotune")
            with open(prog, "w") as f:
                f.write(FAKE_PROGRAM)
            os.chmod(prog, os.stat(prog).st_mode | stat.S_IXUSR)
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            machine = externaltune.setup(CFG, A6, SETTINGS)
            with mock.patch.object(externaltune, "PORT", port):
                h = externaltune.Handover(TUNER, prog, machine, hal_running=lambda: False,
                                          master_running=lambda: False)
                h.start()
                self.addCleanup(h.stop)
                import time
                end = time.monotonic() + 15
                while h.step() == "starting" and time.monotonic() < end:
                    time.sleep(0.05)
                while h.step() == "running" and time.monotonic() < end:
                    time.sleep(0.05)
                self.assertEqual(h.state, "ended", h.error)
            with open(prog + ".setup") as f:
                self.assertEqual(json.load(f), machine)


try:
    from PyQt5.QtWidgets import QApplication
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ecatsetup import gui, session
except ImportError:
    gui = None


@unittest.skipIf(gui is None, "PyQt5 is not installed")
class TestWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self):
        s = session.Session()
        s.cfg = json.loads(json.dumps(CFG))
        s.saved = json.loads(json.dumps(CFG))
        w = gui.MainWindow(s)
        self.addCleanup(w.close)
        return w

    def test_the_button_for_a_drive_it_knows(self):
        w = self.window()
        card = w.test_page.response
        with mock.patch.object(externaltune, "find_program", lambda t: "/x/djr_a6_autotune"):
            card.show_external(A6)
        self.assertFalse(card.external.isHidden())
        self.assertTrue(card.external.isEnabled())
        self.assertEqual(card.external.text(), "Tune with DJR A6 Autotune...")
        with mock.patch.object(externaltune, "find_program", lambda t: None):
            card.show_external(A6)
        self.assertTrue(card.external.isHidden())  # not installed: no button
        with mock.patch.object(externaltune, "find_program", lambda t: "/x/djr_a6_autotune"):
            card.show_external(A6)
        self.assertFalse(card.external.isHidden())
        card.show_external(ECT60)
        self.assertTrue(card.external.isHidden())

    def test_workbench_stopped_program_run_master_back(self):
        w = self.window()
        card = w.test_page.response

        class DT:
            name = "drive-4"
            slave = A6
            settings = SETTINGS
            axis = 0
        card.drive = lambda: DT
        asked = []

        def question(parent, title, text, buttons):
            asked.append(text)
            return gui.QMessageBox.Yes
        made = []

        class FakeHandover:
            def __init__(self, tuner, program, machine):
                self.tuner, self.program, self.machine = tuner, program, machine
                self.states = ["running", "running", "ended"]
                self.state, self.warnings, self.error = "idle", ["a warning"], None
                made.append(self)

            def start(self):
                self.state = "starting"

            def step(self):
                self.state = self.states.pop(0)
                return self.state

            def busy(self):
                return None
        stopped, back = [], []

        def stop_test(then=None):
            stopped.append(True)
            then()
        for target, name, value in ((gui.QMessageBox, "question", question),
                                    (externaltune, "find_program", lambda t: "/x/prog"),
                                    (externaltune, "Handover", FakeHandover),
                                    (w, "stop_test", stop_test),
                                    (w, "master_back", lambda: back.append(True))):
            p = mock.patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        card.external_tune()
        # the user was told what happens and which settings ecat would write over the tuning
        self.assertIn("The workbench stops first", asked[0])
        self.assertIn("0x2001:02 = 400", asked[0])
        h, = made
        self.assertEqual(h.program, "/x/prog")
        self.assertEqual(h.machine["axes"][0]["slave"], 4)
        self.assertEqual(stopped, [True])
        self.assertIs(w.external, h)
        self.assertTrue(w.external_timer.isActive())
        # the workbench cannot start while the program runs the bus (and this test never
        # starts one: a real workbench would take the bus)
        def no_work(*a, **k):
            raise AssertionError("the workbench was started")
        with mock.patch.object(gui.QMessageBox, "warning", no_work), \
                mock.patch.object(w, "run", no_work), \
                mock.patch.object(gui.testmode, "TestRun", no_work), \
                mock.patch.object(w, "end_external", lambda: False):
            w.start_test()
        self.assertIsNone(w.test)
        w.step_external()
        w.step_external()
        self.assertEqual(back, [])
        w.step_external()                   # closed: the free master comes back
        self.assertEqual(back, [True])
        self.assertIsNone(w.external)
        self.assertFalse(w.external_timer.isActive())

    def test_stop_test_runs_then_in_place_of_the_master(self):
        w = self.window()
        calls = []

        class Run:
            watching = False

            def disable_drives(self):
                calls.append("disable")

            def stop(self):
                calls.append("stop")
        w.test = Run()
        w.run = lambda text, work, done: done(work(lambda t: None))
        with mock.patch.object(w, "master_back", lambda: calls.append("master")), \
                mock.patch.object(gui.tool, "master_mac", side_effect=gui.tool.ToolError("none")):
            w.stop_test(then=lambda: calls.append("then"))
            self.assertEqual(calls, ["disable", "stop", "then"])
            self.assertIsNone(w.test)
            calls.clear()
            w.test = Run()
            w.stop_test()
            self.assertEqual(calls, ["disable", "stop", "master"])
            # the STOP button: clicked passes checked = False (the window died on it, 2026-12-10)
            calls.clear()
            w.test = Run()
            w.stop_test(False)
            self.assertEqual(calls, ["disable", "stop", "master"])

    def test_ending_a_program_whose_page_was_closed(self):
        # its page in the browser closed, its server still holds the bus (2026-12-10)
        w = self.window()
        closed = []

        class H:
            tuner = TUNER
            why = None

            def busy(self):
                return self.why

            def close(self):
                closed.append(True)
        h = H()
        w.external = h
        w.external_timer.start(250)
        answers = []
        with mock.patch.object(gui.QMessageBox, "information") as info, \
                mock.patch.object(gui.QMessageBox, "question",
                                  lambda *a: answers.pop(0)), \
                mock.patch.object(w, "master_back", lambda: closed.append("master")):
            h.why = "DJR A6 Autotune is tuning"
            self.assertFalse(w.end_external())
            self.assertIn("is tuning", info.call_args[0][2])
            h.why = None
            answers[:] = [gui.QMessageBox.Cancel, gui.QMessageBox.Yes]
            self.assertFalse(w.end_external())
            self.assertEqual(closed, [])
            self.assertIs(w.external, h)
            self.assertTrue(w.end_external())
        # ended, and the workbench takes the bus: no free master in between
        self.assertEqual(closed, [True])
        self.assertIsNone(w.external)
        self.assertFalse(w.external_timer.isActive())


class TestClose(unittest.TestCase):
    def test_busy_and_close(self):
        answers = []
        calls = []

        def urlopen(req, timeout=None):
            calls.append((req.get_method(), req.full_url.rsplit("/", 1)[-1]))
            a = answers.pop(0)
            if isinstance(a, Exception):
                raise a
            return FakeResponse(a)
        proc = FakeProc()
        h = externaltune.Handover(TUNER, "/x/p", {}, popen=lambda *a, **k: proc, urlopen=urlopen,
                                  hal_running=lambda: False, master_running=lambda: False)
        h.start()
        answers[:] = [{"tune": {"running": True}, "axes": []},
                      {"tune": {"running": False}, "axes": [{"name": "X", "armed": True}]},
                      {"tune": {"running": False}, "axes": [{"name": "X", "armed": False}]},
                      urllib.error.URLError("gone")]
        self.assertIn("is tuning", h.busy())
        self.assertIn("X armed", h.busy())
        self.assertIsNone(h.busy())
        self.assertIsNone(h.busy())             # not answering
        answers[:] = [{"connected": False}]
        h.close()
        self.assertEqual(calls[-1], ("POST", "disconnect"))
        self.assertTrue(proc.terminated)


if __name__ == "__main__":
    unittest.main()
