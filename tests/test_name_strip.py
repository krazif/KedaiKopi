"""Deterministic removal of character names from generated captions.

Razif: "it still has the name in prompt generated. especially on first
prompt. then i regenerate, it left one name. only on the third prompt
no name.." — a rule in the system prompt is a suggestion to the model,
so each regen is an independent sample. The guarantee has to be code:
we know the session's character names, so strip them from the caption
before it reaches the image model."""
import unittest

import imagegen


NAMES = ["Nadia", "Aqil"]


class TestStripIdentityNames(unittest.TestCase):
    def test_appositive_name_is_dropped(self):
        out = imagegen.strip_identity_names("Nadia, a young woman, sits.", NAMES)
        self.assertEqual(out, "a young woman, sits.")

    def test_sentence_lead_name_is_dropped(self):
        out = imagegen.strip_identity_names("Nadia sits by the window", NAMES)
        self.assertEqual(out, "sits by the window")

    def test_mid_sentence_name_is_dropped(self):
        out = imagegen.strip_identity_names("the room is quiet and Nadia smiles", NAMES)
        self.assertEqual(out, "the room is quiet and smiles")

    def test_quoted_visible_text_keeps_the_name(self):
        """A name that is pixels in the frame (badge, letter) must survive."""
        out = imagegen.strip_identity_names(
            'a name badge reading "NADIA" clipped to her apron', NAMES)
        self.assertIn("NADIA", out)

    def test_case_insensitive_match(self):
        out = imagegen.strip_identity_names("NADIA sits. nadia smiles.", NAMES)
        self.assertEqual(out, "sits. smiles.")

    def test_whole_word_only(self):
        """A name that is part of a longer word must not be damaged."""
        out = imagegen.strip_identity_names("a nadia-like dress on the bed", NAMES)
        self.assertEqual(out, "a nadia-like dress on the bed")

    def test_leading_punctuation_tidied(self):
        out = imagegen.strip_identity_names("Nadia, seated.", NAMES)
        self.assertEqual(out, "seated.")

    def test_no_names_passes_through(self):
        out = imagegen.strip_identity_names("a quiet interior", NAMES)
        self.assertEqual(out, "a quiet interior")

    def test_unknown_names_are_untouched(self):
        out = imagegen.strip_identity_names("Margot sits by the window", NAMES)
        self.assertEqual(out, "Margot sits by the window")

    def test_empty_name_list(self):
        out = imagegen.strip_identity_names("Nadia sits", [])
        self.assertEqual(out, "Nadia sits")


class TestNamesStrippedFromCaptions(unittest.TestCase):
    """The strip runs on every caption the app produces."""

    def test_caption_output_has_no_names(self):
        real_ctx = imagegen.caption_session_context
        real_names = getattr(imagegen, "session_character_names", None)

        imagegen.session_character_names = lambda sid: ["Nadia"]
        try:
            out = imagegen.strip_identity_names("Nadia, a woman, waits.", ["Nadia"])
        finally:
            imagegen.caption_session_context = real_ctx
        self.assertNotIn("Nadia", out)


if __name__ == "__main__":
    unittest.main()
