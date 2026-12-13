import os
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from PIL import Image

from src.services import animation
from src.services.animation import collect_photos, create_growth_animation


class TestGrowthAnimation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.photos_dir = Path(self.tmp.name)
        for day in range(10, 20):
            Image.new("RGB", (800, 600), (0, day * 10, 0)).save(
                self.photos_dir / f"09-{day}-2026.jpg"
            )
        (self.photos_dir / "demo.jpg").write_bytes(b"not an image")

    def tearDown(self):
        self.tmp.cleanup()

    def test_collect_photos_returns_all_dated_photos_in_order(self):
        photos = collect_photos(self.photos_dir)

        self.assertEqual([d for d, _ in photos], [date(2026, 9, d) for d in range(10, 20)])

    def test_create_growth_animation_writes_looping_gif(self):
        photos = collect_photos(self.photos_dir)
        output = create_growth_animation(photos, self.photos_dir / "out" / "growth.gif")

        with Image.open(output) as gif:
            self.assertEqual(gif.format, "GIF")
            self.assertEqual(gif.n_frames, 10)
            self.assertEqual(gif.width, 640)

    def test_create_growth_animation_skips_unreadable_photos(self):
        photos = [(date(2026, 9, 1), self.photos_dir / "demo.jpg")]

        self.assertIsNone(create_growth_animation(photos, self.photos_dir / "bad.gif"))


class TestGrowthAnimationSizeCap(unittest.TestCase):
    """Regression: the weekly GIF outgrew Discord's webhook upload limit (413)."""

    def test_large_history_stays_under_cap_and_keeps_ends(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            start = date(2026, 9, 13)
            photos = []
            for i in range(120):
                d = start + timedelta(days=i)
                # Noisy frames compress poorly, like real photos of a plant
                img = Image.frombytes("RGB", (800, 600), os.urandom(800 * 600 * 3))
                path = tmp / f"{d.strftime(animation.PHOTO_DATE_FORMAT)}.jpg"
                img.save(path, quality=85)
                photos.append((d, path))

            output = create_growth_animation(photos, tmp / "out" / "growth.gif")

            self.assertLessEqual(output.stat().st_size, animation.MAX_GIF_BYTES)
            with Image.open(output) as gif:
                self.assertGreater(gif.n_frames, 2)
                self.assertLess(gif.n_frames, 120)
                gif.seek(gif.n_frames - 1)
                self.assertEqual(gif.info["duration"], 2000)  # last frame kept, with its hold

    def test_small_history_is_not_thinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            photos = []
            for i in range(5):
                d = date(2026, 9, 13) + timedelta(days=i)
                path = tmp / f"{d.strftime(animation.PHOTO_DATE_FORMAT)}.jpg"
                Image.new("RGB", (800, 600), (0, 80, 0)).save(path)
                photos.append((d, path))

            output = create_growth_animation(photos, tmp / "growth.gif")

            with Image.open(output) as gif:
                self.assertEqual(gif.n_frames, 5)


if __name__ == "__main__":
    unittest.main()
