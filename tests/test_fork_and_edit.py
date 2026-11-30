"""Message-level branching and user-message editing.

Razif: "do you know the 'fork from here' thing on the chat? also editing
user's chat? it is not in kedaikopi" -> "both".

KedaiKopi had whole-session fork (copy everything) and character-reply
swipes, but no way to branch at an arbitrary message or to rewrite your
own message and continue from there."""
import pathlib
import tempfile
import unittest

import database as db


class DbCase(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp())
        self._real = db.DB_PATH
        db.DB_PATH = self.dir / "test.db"
        db.init_db()

    def tearDown(self):
        db.DB_PATH = self._real

    def make_session(self, title="t", chars=(), msgs=()):
        sid = db.db_rp_create_session(list(chars), None, "auto", "moderate", None)
        for _seq, role, content in msgs:      # seq is auto-assigned in order
            db.db_rp_add_message(sid, role, content)
        return sid


class TestForkFromHere(DbCase):
    def test_fork_keeps_messages_up_to_the_point(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two"),
                                      (3, "user", "three"), (4, "character", "four")])
        out = db.db_rp_fork_session(sid, up_to_seq=2)
        self.assertIsNotNone(out)
        msgs = db.db_rp_get_messages(out["new_session_id"])
        self.assertEqual([m["content"] for m in msgs], ["one", "two"])

    def test_fork_without_a_point_keeps_everything(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two")])
        out = db.db_rp_fork_session(sid)
        msgs = db.db_rp_get_messages(out["new_session_id"])
        self.assertEqual(len(msgs), 2)

    def test_fork_at_the_last_message_keeps_all(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two")])
        out = db.db_rp_fork_session(sid, up_to_seq=2)
        self.assertEqual(len(db.db_rp_get_messages(out["new_session_id"])), 2)

    def test_fork_point_itself_is_kept(self):
        """Forking "from here" includes the message you picked."""
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two"),
                                      (3, "user", "three")])
        out = db.db_rp_fork_session(sid, up_to_seq=2)
        self.assertEqual(db.db_rp_get_messages(out["new_session_id"])[-1]["content"], "two")

    def test_original_session_is_untouched(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two"),
                                      (3, "user", "three")])
        db.db_rp_fork_session(sid, up_to_seq=1)
        self.assertEqual(len(db.db_rp_get_messages(sid)), 3)

    def test_fork_carries_characters(self):
        sid = self.make_session(chars=[{"filename": "a.json", "name": "A"}])
        out = db.db_rp_fork_session(sid, up_to_seq=1)
        chars = db.db_rp_get_session(out["new_session_id"]).get("characters")
        self.assertTrue(chars)

    def test_fork_title_is_marked(self):
        sid = self.make_session(title="My story")
        out = db.db_rp_fork_session(sid, up_to_seq=1)
        self.assertIn("fork", out["title"])

    def test_fork_unknown_session_is_none(self):
        self.assertIsNone(db.db_rp_fork_session(99999))

    def test_fork_point_beyond_end_keeps_all(self):
        sid = self.make_session(msgs=[(1, "user", "one")])
        out = db.db_rp_fork_session(sid, up_to_seq=50)
        self.assertEqual(len(db.db_rp_get_messages(out["new_session_id"])), 1)


class TestEditMessage(DbCase):
    def test_edit_updates_content(self):
        sid = self.make_session(msgs=[(1, "user", "hello"), (2, "character", "hi")])
        msgs = db.db_rp_get_messages(sid)
        target = next(m for m in msgs if m["role"] == "user")
        self.assertTrue(db.db_rp_edit_message(sid, target["id"], "hello there"))
        msgs = db.db_rp_get_messages(sid)
        self.assertEqual(next(m for m in msgs if m["role"] == "user")["content"], "hello there")

    def test_edit_leaves_other_messages_alone(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two")])
        msgs = db.db_rp_get_messages(sid)
        db.db_rp_edit_message(sid, msgs[0]["id"], "ONE")
        out = [m["content"] for m in db.db_rp_get_messages(sid)]
        self.assertEqual(out, ["ONE", "two"])

    def test_edit_missing_message_is_false(self):
        sid = self.make_session(msgs=[(1, "user", "one")])
        self.assertFalse(db.db_rp_edit_message(sid, 99999, "x"))

    def test_edit_other_session_is_false(self):
        a = self.make_session(msgs=[(1, "user", "one")])
        b = self.make_session(msgs=[(1, "user", "other")])
        target = db.db_rp_get_messages(b)[0]
        self.assertFalse(db.db_rp_edit_message(a, target["id"], "hijack"))

    def test_truncate_after_keeps_the_target(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two"),
                                      (3, "user", "three")])
        msgs = db.db_rp_get_messages(sid)
        target = next(m for m in msgs if m["content"] == "one")
        self.assertTrue(db.db_rp_truncate_after(sid, target["id"]))
        self.assertEqual([m["content"] for m in db.db_rp_get_messages(sid)], ["one"])

    def test_truncate_after_removes_following(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two"),
                                      (3, "user", "three"), (4, "character", "four")])
        msgs = db.db_rp_get_messages(sid)
        target = next(m for m in msgs if m["content"] == "two")
        db.db_rp_truncate_after(sid, target["id"])
        self.assertEqual([m["content"] for m in db.db_rp_get_messages(sid)],
                         ["one", "two"])

    def test_truncate_after_last_message_is_noop(self):
        sid = self.make_session(msgs=[(1, "user", "one"), (2, "character", "two")])
        msgs = db.db_rp_get_messages(sid)
        self.assertTrue(db.db_rp_truncate_after(sid, msgs[-1]["id"]))
        self.assertEqual(len(db.db_rp_get_messages(sid)), 2)


if __name__ == "__main__":
    unittest.main()
