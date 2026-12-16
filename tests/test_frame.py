import os
import tempfile
import unittest

from handglide.frame import Frame, blank, change_blocks, change_ratio, clamp_rect, write_png


class FrameTests(unittest.TestCase):
    def test_size_is_enforced(self):
        with self.assertRaises(ValueError):
            Frame(2, 2, b"\x00" * 8)
        with self.assertRaises(ValueError):
            Frame(0, 2, b"")

    def test_identical_frames_do_not_change(self):
        a = blank(32, 32)
        self.assertEqual(change_ratio(a, a), 0.0)

    def test_change_is_scoped_to_the_region(self):
        a = blank(64, 64)
        pixels = bytearray(a.bgra)
        off = (10 * 64 + 10) * 4
        pixels[off:off + 4] = b"\xff\xff\xff\xff"
        b = Frame(64, 64, bytes(pixels))
        self.assertEqual(change_ratio(a, b, (0, 0, 20, 20)), 1 / 400)
        self.assertEqual(change_ratio(a, b, (40, 40, 20, 20)), 0.0)
        self.assertAlmostEqual(change_ratio(a, b), 1 / 4096)

    def test_change_blocks_locates_the_change(self):
        a = blank(64, 64)
        pixels = bytearray(a.bgra)
        off = (60 * 64 + 60) * 4
        pixels[off:off + 4] = b"\xff\xff\xff\xff"
        blocks = change_blocks(a, Frame(64, 64, bytes(pixels)), 4)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0][:2], (3, 3))

    def test_clamp_rect(self):
        self.assertEqual(clamp_rect((90, 90, 40, 40), 100, 100), (90, 90, 10, 10))
        self.assertEqual(clamp_rect((-5, -5, 20, 20), 100, 100), (0, 0, 15, 15))

    def test_png_writer_produces_a_png(self):
        frame = blank(8, 8, b"\x10\x20\x30\xff")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.png")
            write_png(frame, path)
            with open(path, "rb") as fh:
                data = fh.read()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(data), 50)


if __name__ == "__main__":
    unittest.main()
