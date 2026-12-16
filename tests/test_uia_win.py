import os
import sys
import tempfile
import textwrap
import time
import unittest

from handglide.uia import Element, ElementNotFound, PatternUnavailable, ProviderTimeout, UiaError
from handglide.uia_win import PowerShellUiaProvider

FAKE_WORKER = textwrap.dedent(
    """
    import json, sys, time

    NODES = [
        {"path": "0", "name": "Untitled - Notepad", "control_type": "Window",
         "automation_id": "", "rect": [0, 0, 900, 600], "enabled": True,
         "offscreen": False, "depth": 0},
        {"path": "0/0", "name": "", "control_type": "Edit", "automation_id": "15",
         "rect": [10, 60, 880, 500], "enabled": True, "offscreen": False, "depth": 1},
        {"path": "0/1", "name": "Save", "control_type": "Button", "automation_id": "",
         "rect": [700, 10, 80, 30], "enabled": True, "offscreen": False, "depth": 1},
    ]

    SNAPSHOTS = [0]

    def respond(payload):
        sys.stdout.write(json.dumps(payload) + "\\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        request = json.loads(line)
        op = request.get("op")
        if op == "ping":
            respond({"ok": True, "pid": 1})
        elif op == "hang":
            time.sleep(30)
        elif op == "snapshot":
            SNAPSHOTS[0] += 1
            respond({"ok": True, "nodes": NODES})
        elif op == "count":
            respond({"ok": True, "snapshots": SNAPSHOTS[0]})
        elif op == "invoke":
            if request.get("path") == "0/1":
                respond({"ok": True})
            elif request.get("path") == "0/2":
                respond({"ok": False, "kind": "pattern_unavailable",
                         "error": "element does not support Invoke"})
            else:
                SNAPSHOTS[0] += 1  # the real worker walks once for an unknown path
                respond({"ok": False, "kind": "not_found", "error": "no control at that path"})
        elif op == "focus":
            respond({"ok": True})
        elif op == "set_value":
            respond({"ok": True})
        else:
            respond({"ok": False, "kind": "error", "error": "unknown op"})
    """
)


class ReuseTests(unittest.TestCase):
    """An action after a snapshot must not walk the tree again."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.worker = os.path.join(self.tmp.name, "fake_worker.py")
        with open(self.worker, "w", encoding="utf-8") as fh:
            fh.write(FAKE_WORKER)
        self.provider = PowerShellUiaProvider(command=[sys.executable, self.worker], timeout_s=2.0)

    def tearDown(self):
        self.provider.close()
        self.tmp.cleanup()

    def walks(self):
        return self.provider._call({"op": "count"})["snapshots"]

    def test_invoke_reuses_the_last_snapshot(self):
        elements = self.provider.snapshot()
        self.provider.invoke(elements[2])
        self.assertEqual(self.walks(), 1)

    def test_set_value_and_focus_also_reuse_it(self):
        elements = self.provider.snapshot()
        self.provider.set_value(elements[1], "hello")
        self.provider.focus(elements[1])
        self.assertEqual(self.walks(), 1)

    def test_an_unknown_path_falls_back_to_a_walk(self):
        elements = self.provider.snapshot()
        with self.assertRaises(ElementNotFound):
            self.provider.invoke(Element(name="x", path="0/99"))
        self.assertEqual(self.walks(), 2)


class ScriptTests(unittest.TestCase):
    def test_the_walk_asks_for_cached_properties_once(self):
        from handglide.uia_win import POWERSHELL_SCRIPT

        self.assertIn("$walker.GetFirstChild($el, $script:cache)", POWERSHELL_SCRIPT)
        self.assertIn("$walker.GetNextSibling($child, $script:cache)", POWERSHELL_SCRIPT)
        self.assertIn("$cached = $el.Cached", POWERSHELL_SCRIPT)
        self.assertNotIn("$current = $el.Current", POWERSHELL_SCRIPT)

    def test_the_script_never_re_walks_for_an_action(self):
        from handglide.uia_win import POWERSHELL_SCRIPT

        self.assertIn("$script:map.ContainsKey($path)", POWERSHELL_SCRIPT)


class StartupTests(unittest.TestCase):
    def test_windows_starts_the_worker_with_no_console(self):
        from unittest import mock

        import handglide.uia_win as uia_win

        with mock.patch.object(uia_win.sys, "platform", "win32"):
            kwargs = uia_win._startup_kwargs()
        self.assertIn("creationflags", kwargs)
        self.assertTrue(kwargs["creationflags"])

    def test_other_platforms_add_nothing(self):
        from unittest import mock

        import handglide.uia_win as uia_win

        with mock.patch.object(uia_win.sys, "platform", "linux"):
            self.assertEqual(uia_win._startup_kwargs(), {})


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.worker = os.path.join(self.tmp.name, "fake_worker.py")
        with open(self.worker, "w", encoding="utf-8") as fh:
            fh.write(FAKE_WORKER)
        self.provider = PowerShellUiaProvider(command=[sys.executable, self.worker], timeout_s=2.0)

    def tearDown(self):
        self.provider.close()
        self.tmp.cleanup()

    def test_snapshot_parses_the_worker_reply(self):
        elements = self.provider.snapshot()
        self.assertEqual(len(elements), 3)
        save = elements[2]
        self.assertEqual(save.name, "Save")
        self.assertEqual(save.control_type, "Button")
        self.assertEqual(save.rect, (700, 10, 80, 30))
        self.assertEqual(save.path, "0/1")
        self.assertEqual(save.depth, 1)
        self.assertEqual(save.centre(), (740, 25))
        self.assertTrue(save.enabled)

    def test_invoke_reaches_the_worker(self):
        elements = self.provider.snapshot()
        self.provider.invoke(elements[2])

    def test_a_missing_pattern_is_reported_as_one(self):
        with self.assertRaises(PatternUnavailable):
            self.provider.invoke(Element(name="x", path="0/2"))

    def test_unknown_path_is_element_not_found(self):
        with self.assertRaises(ElementNotFound):
            self.provider.invoke(Element(name="x", path="0/9"))

    def test_set_value_and_ping(self):
        self.provider.set_value(Element(name="edit", path="0/0"), "eggs")
        self.assertTrue(self.provider.ping())

    def test_a_hung_worker_times_out_and_a_new_one_takes_the_next_call(self):
        started = time.perf_counter()
        with self.assertRaises(ProviderTimeout):
            self.provider._request({"op": "hang"}, timeout_s=0.2)
        self.assertLess(time.perf_counter() - started, 2.0)
        self.assertEqual(len(self.provider.snapshot()), 3)

    def test_a_dead_worker_is_restarted(self):
        self.provider.snapshot()
        self.provider._process.kill()
        time.sleep(0.05)
        self.assertEqual(len(self.provider.snapshot()), 3)

    def test_junk_from_the_worker_is_an_error_not_a_crash(self):
        self.provider._lines.put("not json\n")
        with self.assertRaises(UiaError):
            self.provider._request({"op": "ping"})


if __name__ == "__main__":
    unittest.main()
