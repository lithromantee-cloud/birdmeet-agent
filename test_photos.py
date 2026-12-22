"""Integration boundaries with synthetic, non-identifying images."""
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest

from birdmeet.album import process
from birdmeet.vision import examine, model

try:
    from PIL import Image, TiffImagePlugin
except ImportError:
    Image = None


@unittest.skipUnless(Image, "optional Pillow dependency")
class Photos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.photos = self.root / "photos"
        self.photos.mkdir()
        exif = Image.Exif()
        exif[34665] = {36867: "2025:03:18 09:00:00"}
        pos = tuple(TiffImagePlugin.IFDRational(x) for x in (1, 30, 0))
        exif[34853] = {1:"N", 2:pos, 3:"W", 4:pos}
        self.file = self.photos / "one.jpg"
        Image.new("RGB", (480, 320), "green").save(self.file, exif=exif)
        self.raw = self.file.read_bytes()

    def test_explicit_coordinates_only(self):
        import base64
        photo, point = examine(self.raw)
        self.assertIsNone(point)
        self.assertEqual(photo["date"], "2025-03-18")
        self.assertEqual(photo["candidates"], [])
        self.assertEqual(examine(self.raw, gps=True)[1], (1.5, -1.5))
        with Image.open(io.BytesIO(base64.b64decode(photo["thumbnail"]))) as image:
            self.assertFalse(image.getexif())

    def test_copy_and_errors(self):
        (self.photos / "bad.jpg").write_bytes(b"bad")
        (self.photos / "nested").mkdir()
        Image.new("RGB", (24,24), "red").save(self.photos / "nested/one.jpg")
        review = self.root / "review.json"
        review.write_text(json.dumps({"version":1,"photos":[
            {"id":hashlib.sha256(self.raw).hexdigest(),"confirmed":"../测试","date":"2025-03-18"}
        ]}))
        dest, done, failed = process(self.photos, self.root / "out", review=review)
        self.assertEqual((done, failed), (2,1))
        rows = json.loads((dest/"review.json").read_text())["photos"]
        for r in rows:
            self.assertTrue((dest/r["copy"]).resolve().is_relative_to(dest))
            self.assertEqual((dest/r["copy"]).read_bytes(), (self.photos/r["file"]).read_bytes())
        self.assertTrue(any("待核对" in r["copy"] for r in rows))
        self.assertEqual(self.file.read_bytes(), self.raw)
        with self.assertRaises(ValueError):
            process(self.photos, self.photos / "out", review=review)

    @unittest.skipUnless(os.environ.get("BIRDMEET_TEST_MODEL"), "optional model bundle")
    def test_model(self):
        root = Path(os.environ["BIRDMEET_TEST_MODEL"])
        self.assertEqual(len(model(root)[1]), 10868)
        photo, _ = examine(self.raw, root)
        self.assertEqual(len(photo["candidates"]), 5)
