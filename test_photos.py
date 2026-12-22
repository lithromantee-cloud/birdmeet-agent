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


class RegionTests(unittest.TestCase):
    def test_user_regions(self):
        from birdmeet.regions import load, select
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"user.csv"
            path.write_text("country,subregion,scientific_name\n甲,北,A\n甲,北,X\n甲,南,B\n乙,西,Z\n", encoding="utf-8")
            groups = load(path, ["A","B"])
            self.assertEqual(select(groups,"甲","")[0], [0,1])
            self.assertEqual(select(groups,"甲","北")[1]["total"], 2)
            self.assertIsNone(select(groups,"",""))
            for key in [("甲","西"), ("乙","西"), ("","北")]:
                with self.assertRaises(ValueError):
                    select(groups,*key)
            atlas = path.with_suffix(".json")
            fmt = '{"species":["A","B"],"continents":[{"countries":[{"en":"C","subs":[{"en":"S","sp":[%d]}]}]}]}'
            atlas.write_text(fmt % 1)
            self.assertEqual(load(atlas,["B"])[("C","S")], ([0],1))
            atlas.write_text(fmt % -1)
            with self.assertRaises(ValueError):
                load(atlas,["B"])

    def test_rank_and_primary(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional numpy")
        from birdmeet.vision import rank
        from birdmeet.detection import primary
        self.assertEqual(rank(np.arange(7),list("abcdefg"),([0,1],{})),
                         (list("ba"),list("gfedc")))
        raw = np.zeros((1,84,4))
        raw[0,:4] = [[10,20,30,40],[5]*4,[4]*4,[2]*4]
        raw[0,4,0] = .9
        raw[0,18] = [.8,.25,.25,.25]
        self.assertIsNone(primary(raw))
        raw[0,18,1:] = [.5,.7,.7]
        self.assertEqual(primary(raw)[0].tolist(),[28,4,32,6])

    @unittest.skipUnless(os.environ.get("BIRDMEET_TEST_YOLO") and os.environ.get("BIRDMEET_TEST_MODEL"), "optional local models")
    def test_empty_and_small(self):
        for size, mode, n in [(641,"no_bird",0),(640,"small",5)]:
            buf = io.BytesIO()
            Image.new("RGB",(size,390),"white").save(buf,"PNG")
            row,_ = examine(buf.getvalue(),Path(os.environ["BIRDMEET_TEST_MODEL"]),
                            yolo=Path(os.environ["BIRDMEET_TEST_YOLO"]))
            self.assertEqual(row["detection"]["mode"], mode)
            self.assertEqual(len(row["candidates"]), n)
