#!/usr/bin/env python3
"""Tests for schema version 2 and a board's Arduino ids (ADR-0011).

    python -m unittest discover scripts

`boards/placeholder-board` describes no real board and `acme:chip` is no real
core. They live here, with the tests, and never under data/.

As in test_module_record.py, each rule is measured against its absence: the
fixture passes, one change makes it fail, and the failure names the rule. The
flag on each case says whether the JSON Schema states the rule too.
"""
import json, re, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit_rust  # noqa: E402
import emit_ts  # noqa: E402
import validate  # noqa: E402
from test_module_record import OTHER, VAULT, check, module, mutated, run_main, schema_refuses  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def one():
    """A version 2 board with a single Arduino id."""
    return {
        "schema_version": 2,
        "id": "boards/placeholder-board",
        "namespace": "boards",
        "name": "Placeholder board (describes no real board)",
        "source": {"citation": VAULT},
        "arduino": {
            "source": {"citation": OTHER, "note": "synthetic test fixture"},
            "core_version": "1.2.3",
            "boards": [{"id": "acme:chip:board", "name": "Placeholder"}],
        },
    }


def two():
    """The same board, sold in two variants the record does not tell apart."""
    e = one()
    e["arduino"]["boards"] = [
        {"id": "acme:chip:board_a", "name": "Placeholder A", "told_apart_by": "4 MB flash"},
        {"id": "acme:chip:board_b", "name": "Placeholder B", "told_apart_by": "8 MB flash"},
    ]
    return e


def _set(key, value):
    return lambda e: e["arduino"].update({key: value})


def _item(i, **changes):
    return lambda e: e["arduino"]["boards"][i].update(changes)


# (label, base, change, the message it must cause, does the schema state it)
CASES = [
    ("not an object", one, lambda e: e.update(arduino=[]), "arduino must be an object", True),
    ("null", one, lambda e: e.update(arduino=None), "arduino must be an object", True),
    ("no source", one, lambda e: e["arduino"].pop("source"), "arduino.source is missing", True),
    ("no core version", one, lambda e: e["arduino"].pop("core_version"), "arduino.core_version is missing", True),
    ("no boards", one, lambda e: e["arduino"].pop("boards"), "arduino.boards is missing", True),
    ("unknown key", one, _set("default", "acme:chip:board"), "arduino has unknown keys", True),
    ("source is a string", one, _set("source", OTHER), "arduino.source must be an object", True),
    ("source without a citation", one, lambda e: e["arduino"]["source"].pop("citation"),
     "arduino has no citation of its own", True),
    ("source with a blank citation", one, lambda e: e["arduino"]["source"].update(citation=" "),
     "arduino has no citation of its own", True),
    ("source with an unknown key", one, lambda e: e["arduino"]["source"].update(author="x"),
     "arduino.source has unknown keys", True),
    ("source note is not a string", one, lambda e: e["arduino"]["source"].update(note=3),
     "arduino.source.note must be a string", True),
    ("core version is a number", one, _set("core_version", 4), "arduino.core_version must be", True),
    ("core version is a range", one, _set("core_version", ">=1.2.3"), "arduino.core_version must be", True),
    ("core version is one number", one, _set("core_version", "4"), "arduino.core_version must be", True),
    ("no ids", one, _set("boards", []), "leave the arduino block out", True),
    ("boards is not a list", one, _set("boards", "acme:chip:board"), "arduino.boards must be a list", True),
    ("too many ids", one, _set("boards", [{"id": f"acme:chip:b{i}", "name": "P", "told_apart_by": str(i)}
                                          for i in range(17)]), "arduino.boards must be a list of 1 to 16", True),
    ("an id on its own", one, _set("boards", ["acme:chip:board"]), "arduino.boards[0] must be an object", True),
    ("item with an unknown key", two, _item(1, default=True), "arduino.boards[1] has unknown keys", True),
    ("item without an id", one, lambda e: e["arduino"]["boards"][0].pop("id"), "arduino.boards[0].id must be", True),
    ("id without a core", one, _item(0, id="board"), "arduino.boards[0].id must be", True),
    ("id with board options", one, _item(0, id="acme:chip:board:PSRAM=opi"), "arduino.boards[0].id must be", True),
    ("id that is an option", one, _item(0, id="acme:chip:-board"), "arduino.boards[0].id must be", True),
    ("id with a space", one, _item(0, id="acme:chip:my board"), "arduino.boards[0].id must be", True),
    ("item without a name", one, lambda e: e["arduino"]["boards"][0].pop("name"), "arduino.boards[0].name must be", True),
    ("name of two lines", one, _item(0, name="Place\nholder"), "arduino.boards[0].name must be", True),
    ("name with space around it", one, _item(0, name=" Placeholder"), "arduino.boards[0].name must be", True),
    ("name too long", one, _item(0, name="p" * 201), "arduino.boards[0].name must be", True),
    ("two ids, one not told apart", two, lambda e: e["arduino"]["boards"][1].pop("told_apart_by"),
     "arduino.boards[1].told_apart_by is missing", True),
    ("one id, told apart from nothing", one, _item(0, told_apart_by="4 MB flash"), "nothing to tell apart", True),
    ("told apart by a blank", two, _item(0, told_apart_by=" "), "arduino.boards[0].told_apart_by must be one line", True),
    ("two ids told apart alike", two, _item(1, told_apart_by="4 MB flash"), "the same told_apart_by", False),
    ("an id twice", two, _item(1, id="acme:chip:board_a"), "lists an id twice", False),
    ("ids of two cores", two, _item(1, id="acme:other:board_b"), "more than one core", False),
]


class ArduinoRules(unittest.TestCase):
    def test_the_fixtures_are_valid(self):
        for make in (one, two):
            self.assertEqual(check(make(), strict=True), [])
            self.assertFalse(schema_refuses(make()))

    def test_each_rule_fires_alone_and_names_itself(self):
        for label, base, change, message, in_schema in CASES:
            with self.subTest(label):
                e = mutated(change, base)
                errs = check(e)
                self.assertEqual(len(errs), 1, errs)
                self.assertIn(message, errs[0])
                self.assertEqual(schema_refuses(e), in_schema)

    def test_the_longest_name_and_the_fullest_list_are_accepted(self):
        e = one()
        e["arduino"]["boards"] = [{"id": f"acme:chip:b{i}", "name": "p" * 200, "told_apart_by": str(i)}
                                  for i in range(16)]
        self.assertEqual(check(e), [])
        self.assertFalse(schema_refuses(e))

    def test_the_source_is_swept_by_the_strict_citation_gate(self):
        e = one()
        e["arduino"]["source"]["citation"] = "the board list"
        self.assertEqual(check(e), [])
        self.assertTrue(any("$.arduino.source" in x and "free text" in x for x in check(e, strict=True)))


class VersionTwo(unittest.TestCase):
    def test_an_older_entry_may_not_carry_the_block(self):
        for version in (0, 1):
            with self.subTest(version=version):
                e = dict(one(), schema_version=version)
                self.assertEqual(check(e), [f"['arduino'] need schema_version 2 (ADR-0011); this entry says {version}"])
                self.assertTrue(schema_refuses(e))

    def test_the_block_is_for_boards(self):
        e = dict(one(), namespace="electronic", id="electronic/placeholder-board")
        self.assertEqual(check(e), ["arduino is defined for the boards namespace only (ADR-0011)"])
        self.assertTrue(schema_refuses(e))

    def test_version_2_keeps_every_version_1_rule(self):
        plain = one()
        del plain["arduino"]
        self.assertEqual(check(plain), [], "version 2 does not require the block")
        self.assertFalse(schema_refuses(plain))
        raised = dict(module(), schema_version=2)
        self.assertEqual(check(raised), [])
        self.assertFalse(schema_refuses(raised))
        for e in (mutated(lambda e: e.pop("module"), lambda: dict(module(), schema_version=2)),
                  dict(plain, id="boards/" + "a" * 200)):
            self.assertNotEqual(check(e), [])
            self.assertTrue(schema_refuses(e))


class OneBoardOneId(unittest.TestCase):
    def test_two_records_may_not_list_the_same_id(self):
        other = dict(one(), id="boards/placeholder-sibling")
        code, out = run_main(one(), other)
        self.assertEqual(code, 1)
        self.assertEqual(out.count("Arduino id 'acme:chip:board' is listed by 2 records "
                                   "(boards/placeholder-board, boards/placeholder-sibling)"), 2, out)

    def test_different_ids_pass(self):
        other = dict(two(), id="boards/placeholder-sibling")
        code, out = run_main(one(), other)
        self.assertEqual(code, 0, out)

    def test_a_malformed_block_is_reported_not_raised(self):
        for bad in (None, [], {"boards": 3}, {"boards": [3, {"id": 4}, {"id": ["x"]}]}):
            with self.subTest(bad=bad):
                code, out = run_main(dict(one(), arduino=bad))
                self.assertEqual(code, 1)
                self.assertIn("0/1 entries valid", out)


class Agreement(unittest.TestCase):
    def setUp(self):
        self.schema = json.loads((ROOT / "schema" / "part.schema.json").read_text("utf-8"))["$defs"]["arduino"]

    def test_the_schema_states_the_same_patterns_and_bounds(self):
        props = self.schema["properties"]
        boards = props["boards"]
        item = boards["items"]["properties"]
        for pattern, stated in ((validate.CORE_VERSION_RE, props["core_version"]), (validate.ARDUINO_ID_RE, item["id"]),
                                (validate.LINE_RE, item["name"]), (validate.LINE_RE, item["told_apart_by"])):
            self.assertEqual(stated["pattern"], f"^{pattern.pattern}$")
        self.assertEqual((boards["minItems"], boards["maxItems"]), (1, validate.MAX_ARDUINO_BOARDS))

    def test_rust_carries_the_block_as_canonical_json(self):
        rendered = emit_rust.render_part(two())
        canonical = json.dumps(two()["arduino"], sort_keys=True, separators=(",", ":"))
        self.assertIn(f"arduino_json: Some({emit_rust.rust_str(canonical)}),", rendered)
        self.assertIn("arduino_json: None,", emit_rust.render_part(module()))
        self.assertIn("pub arduino_json: Option<&'static str>,", emit_rust.PART_STRUCT)

    def test_typescript_names_every_field(self):
        header = emit_ts.HEADER.replace("{{", "{").replace("}}", "}")
        self.assertIn("arduino?: PartArduino;", header)
        for name, stated in (("PartArduino", self.schema), ("ArduinoBoard", self.schema["properties"]["boards"]["items"])):
            body = re.search(r"interface %s \{\n(.*?)\n\}" % name, header, re.S).group(1)
            fields = re.findall(r"^  (\w+)(\??):", body, re.M)
            self.assertEqual({f for f, _ in fields}, set(stated["properties"]))
            self.assertEqual({f for f, optional in fields if not optional}, set(stated["required"]))


if __name__ == "__main__":
    unittest.main()
