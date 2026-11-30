"""Workflow assembly for ComfyUI generation.

Field bug: "right after a very good prompt" the generate call died with
"Unexpected token 'I', "Internal S"... is not valid JSON" — the
%positive% substitution hand-escaped only backslashes and quotes, so a
caption containing a LINE BREAK (long captions wrap) produced invalid
JSON, json.loads raised, and the exception escaped to Uvicorn's plain-
text 500 which the frontend tried to parse."""
import unittest

import imagegen


TEXT_NODE = {"6": {"class_type": "CLIPTextEncode",
                   "inputs": {"text": "%positive%", "clip": ["5", 1]}}}


class TestBuildWorkflow(unittest.TestCase):
    def build(self, template, prompt="hello", neg="bad", **kw):
        real = imagegen.db.IMAGEGEN_WORKFLOW
        imagegen.db.IMAGEGEN_WORKFLOW = template
        try:
            return imagegen.build_workflow(prompt, neg, **kw)
        finally:
            imagegen.db.IMAGEGEN_WORKFLOW = real

    def test_prompt_with_newline_survives_substitution(self):
        prompt = "The room is quiet.\nShe looks up at the camera."
        wf = self.build(dict(TEXT_NODE), prompt=prompt)
        self.assertEqual(wf["6"]["inputs"]["text"], prompt)

    def test_quotes_and_backslashes_survive(self):
        prompt = 'a sign reading "OPEN" \\ path'
        wf = self.build(dict(TEXT_NODE), prompt=prompt)
        self.assertEqual(wf["6"]["inputs"]["text"], prompt)

    def test_control_characters_survive(self):
        prompt = "tab\there\r\nline"
        wf = self.build(dict(TEXT_NODE), prompt=prompt)
        self.assertEqual(wf["6"]["inputs"]["text"], prompt)

    def test_numeric_placeholders_are_raw_numbers(self):
        template = {"5": {"class_type": "EmptyLatentImage",
                          "inputs": {"width": "%width%", "height": "%height%",
                                     "seed": "%seed%", "batch_size": 1}}}
        wf = self.build(template, seed=42, width=768, height=512)
        ins = wf["5"]["inputs"]
        self.assertEqual(ins["width"], 768)
        self.assertEqual(ins["height"], 512)
        self.assertEqual(ins["seed"], 42)
        self.assertIsInstance(ins["seed"], int)

    def test_bare_placeholder_inside_longer_string(self):
        template = {"6": {"inputs": {"text": "cinematic, %positive%!"}}}
        wf = self.build(template, prompt="a fox")
        self.assertEqual(wf["6"]["inputs"]["text"], "cinematic, a fox!")

    def test_negative_placeholder(self):
        template = {"7": {"inputs": {"text": "%negative%"}}}
        wf = self.build(template, neg="blurry")
        self.assertEqual(wf["7"]["inputs"]["text"], "blurry")


class TestBuildWorkflowPreset(unittest.TestCase):
    """The Generate Scene window can pick a saved workflow preset
    (config imagegen.workflows) instead of only the settings' active one."""

    TEMPLATE = {"6": {"class_type": "CLIPTextEncode",
                      "inputs": {"text": "%positive%", "clip": ["5", 1]}}}

    def build(self, presets, default, **kw):
        real_load, real_wf = imagegen.db.load_config, imagegen.db.IMAGEGEN_WORKFLOW
        imagegen.db.load_config = lambda: {"workflows": presets}
        imagegen.db.IMAGEGEN_WORKFLOW = default
        try:
            return imagegen.build_workflow("hello", "", **kw)
        finally:
            imagegen.db.load_config, imagegen.db.IMAGEGEN_WORKFLOW = real_load, real_wf

    def test_named_preset_is_used(self):
        preset = {"6": {"class_type": "CLIPTextEncode",
                        "inputs": {"text": "preset: %positive%", "clip": ["5", 1]}}}
        wf = self.build({"anime": preset}, dict(self.TEMPLATE), workflow_name="anime")
        self.assertEqual(wf["6"]["inputs"]["text"], "preset: hello")

    def test_no_name_uses_the_active_workflow(self):
        wf = self.build({"anime": {}}, dict(self.TEMPLATE))
        self.assertEqual(wf["6"]["inputs"]["text"], "hello")

    def test_null_preset_falls_back_to_default(self):
        wf = self.build({"empty": None}, dict(self.TEMPLATE), workflow_name="empty")
        self.assertEqual(wf["6"]["inputs"]["text"], "hello")

    def test_unknown_name_falls_back_to_default(self):
        wf = self.build({}, dict(self.TEMPLATE), workflow_name="ghost")
        self.assertEqual(wf["6"]["inputs"]["text"], "hello")


class TestComboValues(unittest.TestCase):
    """A ComfyUI combobox is a one-item array inside the input spec
    (GET /object_info) — pull its values out."""

    INFO = {"ReActorLoadFaceModel": {"input": {
        "required": {"face_model": [["none", "A.safetensors", "B.safetensors"]],
                     "seed": ["INT", {"default": 0}]},
        "optional": {"extra": [["x", "y"]]},
    }}}

    def test_combo_from_required(self):
        self.assertEqual(
            imagegen.combo_values(self.INFO, "ReActorLoadFaceModel", "face_model"),
            ["none", "A.safetensors", "B.safetensors"])

    def test_combo_from_optional(self):
        self.assertEqual(
            imagegen.combo_values(self.INFO, "ReActorLoadFaceModel", "extra"), ["x", "y"])

    def test_typed_field_is_not_a_combo(self):
        self.assertEqual(imagegen.combo_values(self.INFO, "ReActorLoadFaceModel", "seed"), [])

    def test_missing_field_or_class_is_empty(self):
        self.assertEqual(imagegen.combo_values(self.INFO, "ReActorLoadFaceModel", "ghost"), [])
        self.assertEqual(imagegen.combo_values(self.INFO, "Ghost", "face_model"), [])


    def test_combo_from_new_style_spec(self):
        # newer ComfyUI reports combos as ["COMBO", {..., "options": [...]}]
        # instead of [[...options], {...}] — the core Resolution Selector
        # (comfy_extras.nodes_resolution) uses this shape
        oi = {"R": {"input": {"required": {"aspect_ratio": ["COMBO", {
            "tooltip": "x", "default": "1:1 (Square)",
            "options": ["1:1 (Square)", "16:9 (Widescreen)"]}]}}}}
        self.assertEqual(imagegen.combo_values(oi, "R", "aspect_ratio"),
                         ["1:1 (Square)", "16:9 (Widescreen)"])

    def test_new_style_without_options_is_empty(self):
        oi = {"R": {"input": {"required": {"megapixels": ["FLOAT", {"default": 1.0}]}}}}
        self.assertEqual(imagegen.combo_values(oi, "R", "megapixels"), [])


class TestFaceModelInjection(unittest.TestCase):
    """The picker's face model drives the ReActor face loader in the
    workflow (node class ReActorLoadFaceModel) — no preset editing."""

    LOADER = {"9": {"class_type": "ReActorLoadFaceModel",
                    "inputs": {"face_model": "SyaAI06.safetensors"}},
              "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "%positive%"}}}

    def build(self, template, face_model=None):
        real = imagegen.db.IMAGEGEN_WORKFLOW
        imagegen.db.IMAGEGEN_WORKFLOW = template
        try:
            return imagegen.build_workflow("hello", "", face_model=face_model)
        finally:
            imagegen.db.IMAGEGEN_WORKFLOW = real

    def test_picker_value_overrides_the_loader_node(self):
        wf = self.build(dict(self.LOADER), face_model="B.safetensors")
        self.assertEqual(wf["9"]["inputs"]["face_model"], "B.safetensors")

    def test_default_leaves_the_loader_alone(self):
        wf = self.build(dict(self.LOADER))
        self.assertEqual(wf["9"]["inputs"]["face_model"], "SyaAI06.safetensors")

    def test_other_classes_with_face_model_are_untouched(self):
        tpl = {"8": {"class_type": "SomethingElse", "inputs": {"face_model": "keep.me"}}}
        wf = self.build(tpl, face_model="B.safetensors")
        self.assertEqual(wf["8"]["inputs"]["face_model"], "keep.me")

    def test_face_model_placeholder_substitutes(self):
        tpl = {"9": {"inputs": {"face_model": "%face_model%"}}}
        wf = self.build(tpl, face_model="B.safetensors")
        self.assertEqual(wf["9"]["inputs"]["face_model"], "B.safetensors")

    def test_placeholder_without_pick_becomes_none(self):
        tpl = {"9": {"inputs": {"face_model": "%face_model%"}}}
        wf = self.build(tpl)
        self.assertEqual(wf["9"]["inputs"]["face_model"], "none")


class TestResolutionSelectorInjection(unittest.TestCase):
    """The Generate Scene size controls drive the Resolution Selector node
    (node class ResolutionSelector: aspect_ratio combo + megapixels float) —
    same class-targeted semantics as the face-model picker. When the active
    workflow has no such node, the picks fall back to computed width/height
    through the existing placeholder path (ratio x megapixels, nearest
    multiple of 8)."""

    SELECTOR = {"3": {"class_type": "ResolutionSelector",
                      "inputs": {"aspect_ratio": "1:1 (Square)", "megapixels": 1.0,
                                 "multiple": 8}},
                "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "%positive%"}}}

    LATENT = {"5": {"class_type": "EmptyLatentImage",
                    "inputs": {"width": "%width%", "height": "%height%", "batch_size": 1}}}

    def build(self, template, aspect_ratio=None, megapixels=None, **kw):
        real = imagegen.db.IMAGEGEN_WORKFLOW
        imagegen.db.IMAGEGEN_WORKFLOW = template
        try:
            return imagegen.build_workflow("hello", "", aspect_ratio=aspect_ratio,
                                           megapixels=megapixels, **kw)
        finally:
            imagegen.db.IMAGEGEN_WORKFLOW = real

    def test_picked_values_override_the_selector_node(self):
        wf = self.build(dict(self.SELECTOR), aspect_ratio="16:9 (Widescreen)", megapixels=2.5)
        self.assertEqual(wf["3"]["inputs"]["aspect_ratio"], "16:9 (Widescreen)")
        self.assertEqual(wf["3"]["inputs"]["megapixels"], 2.5)

    def test_aspect_only_leaves_megapixels_alone(self):
        wf = self.build(dict(self.SELECTOR), aspect_ratio="3:4 (Portrait Standard)")
        self.assertEqual(wf["3"]["inputs"]["aspect_ratio"], "3:4 (Portrait Standard)")
        self.assertEqual(wf["3"]["inputs"]["megapixels"], 1.0)

    def test_megapixels_only_leaves_aspect_alone(self):
        wf = self.build(dict(self.SELECTOR), megapixels=0.5)
        self.assertEqual(wf["3"]["inputs"]["aspect_ratio"], "1:1 (Square)")
        self.assertEqual(wf["3"]["inputs"]["megapixels"], 0.5)

    def test_no_picks_leave_the_selector_alone(self):
        wf = self.build(dict(self.SELECTOR))
        self.assertEqual(wf["3"]["inputs"]["aspect_ratio"], "1:1 (Square)")
        self.assertEqual(wf["3"]["inputs"]["megapixels"], 1.0)

    def test_other_classes_with_the_inputs_are_untouched(self):
        tpl = {"8": {"class_type": "SomeOtherNode",
                     "inputs": {"aspect_ratio": "keep.me", "megapixels": 9.0}}}
        wf = self.build(tpl, aspect_ratio="16:9 (Widescreen)", megapixels=2.5)
        self.assertEqual(wf["8"]["inputs"]["aspect_ratio"], "keep.me")
        self.assertEqual(wf["8"]["inputs"]["megapixels"], 9.0)

    def test_no_selector_node_computes_width_height(self):
        # 16:9 at 1.0 MP -> sqrt(1e6 * 16/9) = 1333.3 -> nearest 8 = 1336
        #                  sqrt(1e6 * 9/16) = 750.0 -> nearest 8 = 752
        wf = self.build(dict(self.LATENT), aspect_ratio="16:9 (Widescreen)", megapixels=1.0)
        self.assertEqual(wf["5"]["inputs"]["width"], 1336)
        self.assertEqual(wf["5"]["inputs"]["height"], 752)

    def test_square_one_megapixel_is_1000(self):
        wf = self.build(dict(self.LATENT), aspect_ratio="1:1 (Square)", megapixels=1.0)
        self.assertEqual(wf["5"]["inputs"]["width"], 1000)
        self.assertEqual(wf["5"]["inputs"]["height"], 1000)

    def test_unparsable_aspect_falls_back_to_square(self):
        wf = self.build(dict(self.LATENT), aspect_ratio="banana", megapixels=1.0)
        self.assertEqual(wf["5"]["inputs"]["width"], 1000)
        self.assertEqual(wf["5"]["inputs"]["height"], 1000)

    def test_explicit_width_height_win_when_no_picks(self):
        wf = self.build(dict(self.LATENT), width=768, height=512)
        self.assertEqual(wf["5"]["inputs"]["width"], 768)
        self.assertEqual(wf["5"]["inputs"]["height"], 512)

    def test_picks_beat_explicit_width_height(self):
        wf = self.build(dict(self.LATENT), aspect_ratio="1:1 (Square)", megapixels=1.0,
                        width=768, height=512)
        self.assertEqual(wf["5"]["inputs"]["width"], 1000)
        self.assertEqual(wf["5"]["inputs"]["height"], 1000)


if __name__ == "__main__":
    unittest.main()
