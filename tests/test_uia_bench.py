import os
import sys
import tempfile
import unittest

from handglide.uia_bench import bench, report
from handglide.uia_win import PowerShellUiaProvider

try:  # works under `discover -s tests -t .` and under `discover -s tests`
    from tests.test_uia_win import FAKE_WORKER
except ImportError:  # pragma: no cover - depends on how the suite was started
    from test_uia_win import FAKE_WORKER


class BenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.worker = os.path.join(self.tmp.name, "fake_worker.py")
        with open(self.worker, "w", encoding="utf-8") as fh:
            fh.write(FAKE_WORKER)
        self.provider = PowerShellUiaProvider(command=[sys.executable, self.worker], timeout_s=2.0)

    def tearDown(self):
        self.provider.close()
        self.tmp.cleanup()

    def test_bench_names_every_phase_in_order(self):
        phases = bench(self.provider, rounds=3)
        names = [phase.name for phase in phases]
        self.assertEqual(names[0], "worker start")
        self.assertEqual(names[1], "ping round trip")
        self.assertIn("snapshot 1", names)
        self.assertIn("snapshot median", names)
        self.assertEqual(names[-1], "snapshot shallow")
        self.assertTrue(all(phase.ms >= 0.0 for phase in phases))

    def test_bench_counts_the_controls_it_saw(self):
        phases = bench(self.provider, rounds=2)
        first = next(phase for phase in phases if phase.name == "snapshot 1")
        self.assertIn("3 controls", first.note)

    def test_report_puts_startup_beside_the_warm_walk(self):
        text = report(bench(self.provider, rounds=2), window="Untitled - Notepad")
        self.assertIn("worker start", text)
        self.assertIn("Untitled - Notepad", text)
        self.assertIn("per walk", text)

    def test_report_survives_a_single_round(self):
        text = report(bench(self.provider, rounds=1))
        self.assertIn("snapshot 1", text)
        self.assertIn("snapshot shallow", text)
        self.assertNotIn("startup is", text)  # no warm walk means nothing to compare


if __name__ == "__main__":
    unittest.main()
