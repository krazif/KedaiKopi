"""Gallery image starring.

Razif: "can you make the images in the gallery can be starred? then we
have another button for show starred only in the session."

Star state lives in the image's sidecar JSON next to prompt/seed — no
schema migration, per-image, and it survives alongside the metadata the
gallery already reads."""
import json
import pathlib
import tempfile
import time
import unittest

import imagegen


class StarBase(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self._real = imagegen.db.UPLOAD_DIR
        imagegen.db.UPLOAD_DIR = self.dir

    def tearDown(self):
        imagegen.db.UPLOAD_DIR = self._real

    def add_image(self, name, session_id="omit", **meta):
        (self.dir / name).write_bytes(b"\x89PNG\r\n\x1a\n")
        m = {"prompt": "p", "seed": 1, "negative_prompt": "", "width": 2, "height": 2,
             "timestamp": time.time()}
        if session_id != "omit":
            m["session_id"] = session_id
        m.update(meta)
        (self.dir / (name + ".json")).write_text(json.dumps(m))
        return name


class TestSetImageStarred(StarBase):
    def test_star_is_recorded(self):
        self.add_image("a.png")
        self.assertTrue(imagegen.set_image_starred("a.png", True))
        meta = json.loads((self.dir / "a.png.json").read_text())
        self.assertIs(meta["starred"], True)

    def test_unstar_clears_the_flag(self):
        self.add_image("a.png", starred=True)
        self.assertTrue(imagegen.set_image_starred("a.png", False))
        meta = json.loads((self.dir / "a.png.json").read_text())
        self.assertFalse(meta["starred"])

    def test_other_metadata_survives(self):
        self.add_image("a.png", prompt="keep me", seed=42)
        imagegen.set_image_starred("a.png", True)
        meta = json.loads((self.dir / "a.png.json").read_text())
        self.assertEqual(meta["prompt"], "keep me")
        self.assertEqual(meta["seed"], 42)

    def test_unknown_image_is_false(self):
        self.assertFalse(imagegen.set_image_starred("ghost.png", True))

    def test_missing_sidecar_is_created(self):
        (self.dir / "bare.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        self.assertTrue(imagegen.set_image_starred("bare.png", True))
        meta = json.loads((self.dir / "bare.png.json").read_text())
        self.assertIs(meta["starred"], True)


class TestListStarred(StarBase):
    def test_starred_filter(self):
        self.add_image("a.png", starred=True)
        self.add_image("b.png", starred=False)
        self.add_image("c.png")                       # never starred
        got = [i["filename"] for i in imagegen.list_gallery_images(starred=True)]
        self.assertEqual(got, ["a.png"])

    def test_no_filter_returns_all(self):
        self.add_image("a.png", starred=True)
        self.add_image("b.png")
        self.assertEqual(len(imagegen.list_gallery_images()), 2)

    def test_starred_composes_with_session(self):
        self.add_image("a.png", session_id=1, starred=True)
        self.add_image("b.png", session_id=1, starred=False)
        self.add_image("c.png", session_id=2, starred=True)
        got = [i["filename"] for i in
               imagegen.list_gallery_images(session_id=1, starred=True)]
        self.assertEqual(got, ["a.png"])

    def test_result_carries_the_star(self):
        self.add_image("a.png", starred=True)
        self.add_image("b.png")
        by_name = {i["filename"]: i for i in imagegen.list_gallery_images()}
        self.assertTrue(by_name["a.png"]["starred"])
        self.assertFalse(by_name["b.png"]["starred"])


if __name__ == "__main__":
    unittest.main()
