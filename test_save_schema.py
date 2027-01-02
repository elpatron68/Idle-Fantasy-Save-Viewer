"""Guards the viewer against save-format drift in the Idle Fantasy app.

game_data/save_schema.json lists every field of PlayerExport and PlayerFlags; it is
regenerated from upstream PlayerModels.kt by scripts/sync_game_data.py. When the game adds a
field these tests fail until the viewer parses it (parser.py + HANDLED_FLAG_KEYS) or marks it
as deliberately ignored (IGNORED_FLAG_KEYS).

Set IF_SAVE_PATH=/path/to/fantasyidler_save.json to also check a real export.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path

from endgame_data import save_schema
from parser import parse_save_file
from validation import (
    HANDLED_FEATURE_CLASS_FIELDS,
    HANDLED_FLAG_KEYS,
    IGNORED_FEATURE_CLASS_FIELDS,
    known_feature_class_fields,
    KNOWN_FEATURE_FIELDS,
    IGNORED_FLAG_KEYS,
    KNOWN_FLAG_KEYS,
    KNOWN_TOP_LEVEL_KEYS,
)

ROOT = Path(__file__).parent
PARSER_SOURCES = ("parser.py", "prestige_data.py")
FIXTURE = ROOT / "fixtures" / "save_v2_3.json"
FIXTURE_V24 = ROOT / "fixtures" / "save_v2_4.json"
FIXTURE_V25 = ROOT / "fixtures" / "save_v2_5.json"


class SaveSchemaTests(unittest.TestCase):
    def test_schema_is_vendored(self) -> None:
        schema = save_schema()
        self.assertTrue(schema.get("flags"), "game_data/save_schema.json missing – run scripts/sync_game_data.py")
        self.assertTrue(schema.get("top_level"))

    def test_every_upstream_flag_is_handled_or_ignored(self) -> None:
        missing = sorted(set(save_schema().get("flags", [])) - KNOWN_FLAG_KEYS)
        self.assertEqual(
            missing, [],
            "New PlayerFlags fields upstream – parse them in parser.py and add to "
            "HANDLED_FLAG_KEYS, or add to IGNORED_FLAG_KEYS in validation.py",
        )

    def test_every_upstream_top_level_field_is_known(self) -> None:
        missing = sorted(set(save_schema().get("top_level", [])) - KNOWN_TOP_LEVEL_KEYS)
        self.assertEqual(missing, [], "New PlayerExport fields upstream – extend KNOWN_TOP_LEVEL_KEYS")

    def test_every_upstream_feature_state_field_is_known(self) -> None:
        features = save_schema().get("features")
        self.assertIsInstance(features, dict, "save_schema.json has no feature_state schema – re-run sync")
        missing = []
        for key, fields in sorted(features.items()):
            known = KNOWN_FEATURE_FIELDS.get(key)
            if known is None:
                missing.append(key)
                continue
            missing.extend(f"{key}.{f}" for f in sorted(set(fields) - known))
        self.assertEqual(
            missing, [],
            "New feature_state data upstream – parse it in parser.py and extend "
            "KNOWN_FEATURE_FIELDS in validation.py",
        )

    def test_known_feature_fields_are_read_by_the_parser(self) -> None:
        source = (ROOT / "parser.py").read_text(encoding="utf-8")
        unread = sorted(
            f"{key}.{field}"
            for key, fields in KNOWN_FEATURE_FIELDS.items()
            for field in fields
            if f'"{field}"' not in source
        )
        self.assertEqual(unread, [])

    def test_every_upstream_nested_feature_field_is_known(self) -> None:
        classes = save_schema().get("feature_classes")
        self.assertIsInstance(classes, dict, "save_schema.json has no feature_classes – re-run sync")
        missing = sorted(
            f"{feature}.{class_name}.{field}"
            for feature, by_class in classes.items()
            for class_name, fields in by_class.items()
            for field in fields
            if field not in known_feature_class_fields(feature, class_name)
        )
        self.assertEqual(
            missing, [],
            "New fields inside feature_state classes upstream – parse them in parser.py and add to "
            "HANDLED_FEATURE_CLASS_FIELDS, or add to IGNORED_FEATURE_CLASS_FIELDS in validation.py",
        )

    def test_handled_nested_feature_fields_are_read_by_the_parser(self) -> None:
        source = (ROOT / "parser.py").read_text(encoding="utf-8")
        unread = sorted(
            f"{feature}.{class_name}.{field}"
            for feature, by_class in HANDLED_FEATURE_CLASS_FIELDS.items()
            for class_name, fields in by_class.items()
            for field in fields
            if f'"{field}"' not in source
        )
        self.assertEqual(unread, [])
        overlap = sorted(
            f"{feature}.{class_name}.{field}"
            for feature, by_class in IGNORED_FEATURE_CLASS_FIELDS.items()
            for class_name, fields in by_class.items()
            for field in fields & HANDLED_FEATURE_CLASS_FIELDS.get(feature, {}).get(class_name, frozenset())
        )
        self.assertEqual(overlap, [])

    def test_handled_and_ignored_do_not_overlap(self) -> None:
        self.assertEqual(sorted(HANDLED_FLAG_KEYS & IGNORED_FLAG_KEYS), [])

    def test_handled_flags_are_really_read_by_the_parser(self) -> None:
        source = "".join((ROOT / name).read_text(encoding="utf-8") for name in PARSER_SOURCES)
        unread = sorted(k for k in HANDLED_FLAG_KEYS if f'"{k}"' not in source)
        self.assertEqual(unread, [], "HANDLED_FLAG_KEYS lists keys the parser never reads")

    def _assert_no_unknown_fields(self, path: Path) -> None:
        _, issues = parse_save_file(path)
        self.assertFalse([i for i in issues if i["level"] == "error"])
        unknown = sorted(
            i["field"] for i in issues if i["code"] in {"unknown_flag", "unknown_top_level", "unknown_feature"}
        )
        self.assertEqual(unknown, [], f"{path.name} has fields the viewer does not know")

    def test_current_format_fixture_has_no_unknown_fields(self) -> None:
        self._assert_no_unknown_fields(FIXTURE)

    def test_v2_4_fixture_has_no_unknown_fields(self) -> None:
        self._assert_no_unknown_fields(FIXTURE_V24)

    def test_v2_5_fixture_has_no_unknown_fields(self) -> None:
        self._assert_no_unknown_fields(FIXTURE_V25)

    def test_real_export_has_no_unknown_fields(self) -> None:
        env_path = os.environ.get("IF_SAVE_PATH", "").strip()
        if not env_path:
            self.skipTest("set IF_SAVE_PATH to check a real export")
        self._assert_no_unknown_fields(Path(env_path))


if __name__ == "__main__":
    unittest.main()
