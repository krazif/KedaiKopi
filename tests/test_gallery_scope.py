"""Gallery scoping: images generated in a session vs all images.

Razif: "if the user is on this session, the gallery will only show
images in the gallery that generated on this session... but if no
session selected, the gallery will show all images generated."""
import json
import pathlib
import tempfile
import time
import unittest

import imagegen


class GalleryBase(unittest.TestCase):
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

    def add_plain(self, name):
        (self.dir / name).write_bytes(b"\x89PNG\r\n\x1a\n")
        return name


class TestSaveGeneratedImage(GalleryBase):
    def test_sidecar_records_session_id(self):
        name = imagegen.save_generated_image(b"data", ".png", "a prompt", "neg",
                                            42, 768, 512, session_id=7)
        meta = json.loads((self.dir / (name + ".json")).read_text())
        self.assertEqual(meta["session_id"], 7)
        self.assertEqual(meta["prompt"], "a prompt")
        self.assertEqual(meta["seed"], 42)

    def test_session_id_null_when_unknown(self):
        name = imagegen.save_generated_image(b"data", ".png", "p", "", 1, None, None)
        meta = json.loads((self.dir / (name + ".json")).read_text())
        self.assertIn("session_id", meta)
        self.assertIsNone(meta["session_id"])

    def test_returns_file_that_exists(self):
        name = imagegen.save_generated_image(b"xyz", ".png", "p", "", 1, None, None)
        self.assertTrue((self.dir / name).exists())


class TestListGalleryImages(GalleryBase):
    def test_filter_returns_only_that_session(self):
        self.add_image("a.png", session_id=7)
        self.add_image("b.png", session_id=9)
        self.add_image("c.png", session_id=7)
        got = {i["filename"] for i in imagegen.list_gallery_images(session_id=7)}
        self.assertEqual(got, {"a.png", "c.png"})

    def test_no_filter_returns_everything(self):
        self.add_image("a.png", session_id=7)
        self.add_image("b.png", session_id=9)
        self.add_plain("legacy.png")
        got = {i["filename"] for i in imagegen.list_gallery_images()}
        self.assertEqual(got, {"a.png", "b.png", "legacy.png"})

    def test_unattributed_images_excluded_from_session_view(self):
        self.add_image("a.png", session_id=7)
        self.add_image("b.png")           # sidecar without session_id
        self.add_plain("legacy.png")      # no sidecar at all
        got = {i["filename"] for i in imagegen.list_gallery_images(session_id=7)}
        self.assertEqual(got, {"a.png"})

    def test_bg_images_and_sidecars_are_not_listed(self):
        self.add_image("x.png", session_id=7)
        self.add_image("bg_wall.png", session_id=7)
        names = [i["filename"] for i in imagegen.list_gallery_images()]
        self.assertEqual(names, ["x.png"])

    def test_result_carries_session_id(self):
        self.add_image("a.png", session_id=7)
        got = imagegen.list_gallery_images(session_id=7)
        self.assertEqual(got[0]["session_id"], 7)


if __name__ == "__main__":
    unittest.main()
