import unittest

from handglide.coords import origin_of, screen_point, to_absolute


class FakeCapture:
    """A capture that reports where its monitor actually sits."""

    def __init__(self, origin):
        self._origin = origin

    def describe(self):
        return {"backend": "fake", "width": 1920, "height": 1080, "monitor": 1, "origin": list(self._origin)}

    def grab(self):
        raise NotImplementedError


class CoordinateTests(unittest.TestCase):
    def test_executor_takes_the_origin_the_capture_reports(self):
        capture = FakeCapture((1920, 0))
        self.assertEqual(origin_of(capture), (1920, 0))
        self.assertEqual(origin_of(None), (0, 0))
        self.assertEqual(origin_of(FakeCapture((0, 0))), (0, 0))

    def test_a_frame_click_maps_to_origin_plus_coordinate(self):
        origin = origin_of(FakeCapture((1920, 0)))
        self.assertEqual(screen_point(100, 50, origin), (2020, 50))

    def test_absolute_units_follow_the_origin(self):
        origin = origin_of(FakeCapture((1920, 0)))
        virtual = (0, 0, 3840, 1080)  # two 1920-wide monitors side by side
        x, y = to_absolute(100, 50, origin, virtual)
        self.assertAlmostEqual(x / 65535 * 3839, 2020, delta=1)
        self.assertAlmostEqual(y / 65535 * 1079, 50, delta=1)

    def test_primary_monitor_is_unchanged(self):
        origin = origin_of(FakeCapture((0, 0)))
        virtual = (0, 0, 1920, 1080)
        self.assertEqual(to_absolute(0, 0, origin, virtual), (0, 0))
        self.assertEqual(to_absolute(1919, 1079, origin, virtual), (65535, 65535))

    def test_a_monitor_left_of_the_primary_maps_correctly(self):
        origin = origin_of(FakeCapture((-1920, 0)))
        virtual = (-1920, 0, 3840, 1080)
        x, _ = to_absolute(100, 10, origin, virtual)
        self.assertAlmostEqual(x / 65535 * 3839, -1820 - (-1920), delta=1)

    def test_out_of_range_points_clamp(self):
        origin = (0, 0)
        virtual = (0, 0, 1920, 1080)
        self.assertEqual(to_absolute(-500, -500, origin, virtual), (0, 0))
        self.assertEqual(to_absolute(99999, 99999, origin, virtual), (65535, 65535))


if __name__ == "__main__":
    unittest.main()


class ExecutorWiringTests(unittest.TestCase):
    """The bug this guards: the executor defaulted to origin (0, 0), so a click
    on a second monitor landed one screen-width away from where it was aimed."""

    def test_live_run_builds_the_executor_with_the_capture_origin(self):
        from handglide.cli import build_executor

        seen = {}

        def factory(backend, **kwargs):
            seen["backend"] = backend
            seen.update(kwargs)
            return object()

        build_executor(FakeCapture((1920, 0)), live=True, factory=factory)
        self.assertEqual(seen["backend"], "sendinput")
        self.assertEqual(seen["origin"], (1920, 0))

    def test_dry_run_does_not_need_an_origin(self):
        from handglide.cli import build_executor

        seen = {}

        def factory(backend, **kwargs):
            seen["backend"] = backend
            seen.update(kwargs)
            return object()

        build_executor(FakeCapture((1920, 0)), live=False, factory=factory, out_dir="/tmp")
        self.assertEqual(seen["backend"], "dryrun")
        self.assertNotIn("origin", seen)
        self.assertEqual(seen["out_dir"], "/tmp")
