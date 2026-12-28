#!/usr/bin/env python3
"""Tests for schema version 1 and the module record (ADR-0010).

    python -m unittest discover scripts

EVERY PART IN THIS FILE IS A PLACEHOLDER. `electronic/placeholder-module` and
`electronic/placeholder-chip` describe no real board and no real chip: the pin
names, voltages and addresses below were chosen to exercise the rules, not read
from any datasheet. They live here, with the tests, and never under data/.

Each rule is measured against its absence: the fixture passes, one change makes
it fail, and the failure names the rule. A rule whose test still passes with
the rule deleted is not tested, so every case asserts on the message.

The JSON Schema and validate.py are two statements of one contract, kept by
hand. SchemaAndValidatorAgree holds them together: the same lists, the same
bounds, and for every case the schema can express, the same verdict.
"""
import contextlib, copy, io, json, sys, tempfile, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit_rust  # noqa: E402
import emit_ts  # noqa: E402
import validate  # noqa: E402
from test_validate import GOOD as FEATURES  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
VAULT = "vault:sha256:" + "ab" * 32
OTHER = "vault:sha256:" + "cd" * 32


def chip():
    """A bare part the placeholder module carries. Version 0, like every record today."""
    return {"schema_version": 0, "id": "electronic/placeholder-chip", "namespace": "electronic",
            "name": "Placeholder chip (describes no real part)", "source": {"citation": VAULT}}


def module():
    """A version 1 module record using every field. Describes no real part."""
    return {
        "schema_version": 1,
        "id": "electronic/placeholder-module",
        "namespace": "electronic",
        "name": "Placeholder module (describes no real part)",
        "source": {"citation": VAULT},
        "part_kind": "module",
        "module": {
            "source": {"citation": OTHER, "note": "synthetic test fixture"},
            "datasheet": OTHER + "#page=1",
            "chips": ["electronic/placeholder-chip"],
            "domains": [{"name": "vin", "min_v": 3.0, "max_v": 5.5},
                        {"name": "logic", "min_v": 3.3, "max_v": 3.3}],
            "pins": [
                {"name": "VIN", "functions": ["power_in"], "domain": "vin"},
                {"name": "3V3", "functions": ["power_out"], "domain": "logic"},
                {"name": "GND", "functions": ["ground"]},
                {"name": "SDA", "functions": ["i2c_sda", "spi_mosi"], "domain": "logic"},
                {"name": "SCL", "functions": ["i2c_scl", "spi_sck"], "domain": "logic"},
                {"name": "NC", "functions": ["no_connect"]},
            ],
            "i2c": {"addresses_7bit": [16, 17], "default_7bit": 16},
        },
    }


def write(directory: Path, e, name="t.json") -> Path:
    """Write an entry (or raw text) where validate expects it: <dir>/<namespace>/<name>."""
    namespace = e["namespace"] if isinstance(e, dict) and isinstance(e.get("namespace"), str) else "electronic"
    p = directory / namespace / name
    p.parent.mkdir(exist_ok=True)
    if isinstance(e, bytes):
        p.write_bytes(e)
    else:
        p.write_text(e if isinstance(e, str) else json.dumps(e), encoding="utf-8")
    return p


def check(e, strict=False):
    with tempfile.TemporaryDirectory() as d:
        return validate.check(write(Path(d), e), strict=strict)


def run_main(*entries, strict=True):
    """validate.main over a temporary data directory. Returns (exit code, printed text)."""
    with tempfile.TemporaryDirectory() as d:
        for i, e in enumerate(entries):
            write(Path(d), e, f"e{i}.json")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = validate.main((["--strict"] if strict else []) + ["--data", d])
        return code, out.getvalue()


_SCHEMA = None


def schema_refuses(e) -> bool:
    global _SCHEMA
    import jsonschema
    if _SCHEMA is None:
        _SCHEMA = jsonschema.Draft202012Validator(json.loads((ROOT / "schema" / "part.schema.json").read_text("utf-8")))
    return next(_SCHEMA.iter_errors(e), None) is not None


def mutated(fn, base=module):
    e = base()
    fn(e)
    return e


class GoodFixtures(unittest.TestCase):
    def test_the_placeholder_module_is_valid_in_both_modes_and_by_the_schema(self):
        self.assertEqual(check(module()), [])
        self.assertEqual(check(module(), strict=True), [])
        self.assertFalse(schema_refuses(module()))
        self.assertFalse(schema_refuses(chip()))

    def test_module_and_chip_together_pass_the_whole_run(self):
        code, out = run_main(module(), chip())
        self.assertEqual(code, 0, out)
        self.assertIn("2/2 entries valid", out)
        self.assertNotIn("note:", out)

    def test_a_version_1_record_need_not_be_a_module(self):
        e = chip()
        e["schema_version"] = 1
        self.assertEqual(check(e, strict=True), [])
        self.assertFalse(schema_refuses(e))

    def test_no_placeholder_is_a_committed_record(self):
        for p in (ROOT / "data").rglob("*.json"):
            self.assertNotIn("placeholder", p.read_text(encoding="utf-8").lower(), p.name)


class ExistingRecords(unittest.TestCase):
    """Version 0 files keep loading. The count guards against a glob that matches nothing."""

    def test_every_committed_entry_passes_the_validator_and_the_schema(self):
        files = sorted((ROOT / "data").glob("*/*.json"))
        self.assertGreaterEqual(len(files), 114)
        for p in files:
            self.assertEqual(validate.check(p, strict=True), [], p.name)
            self.assertFalse(schema_refuses(json.loads(p.read_text(encoding="utf-8"))), p.name)

    def test_the_whole_run_passes_and_counts_every_file(self):
        n = len(list((ROOT / "data").rglob("*.json")))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(validate.main(["--strict"]), 0)
        self.assertIn(f"{n}/{n} entries valid", out.getvalue())


class VersionSwitch(unittest.TestCase):
    def refused(self, e, needle, by_schema=True):
        errs = check(e)
        self.assertTrue(any(needle in x for x in errs), errs)
        if by_schema is not None:
            self.assertEqual(schema_refuses(e), by_schema)

    def test_a_version_0_entry_may_not_carry_a_version_1_field(self):
        e = module()
        e["schema_version"] = 0
        self.refused(e, "need schema_version 1")
        e = chip()
        e["part_kind"] = "module"
        self.refused(e, "['part_kind'] need schema_version 1")
        e = chip()
        e["module"] = module()["module"]
        self.refused(e, "['module'] need schema_version 1")

    def test_a_mounting_hole_is_version_1_only_and_a_cylinder(self):
        hole = {"id": "H1", "kind": "mounting_hole", "source": "synthetic",
                "cylinder_mm": {"axis": "+z", "base_mm": [2, 2, 0], "length_mm": 1, "diameter_mm": 3}}
        feats = copy.deepcopy(FEATURES)
        feats["items"].append(hole)
        e = module()
        e["features"] = feats
        self.assertEqual(check(e), [])
        self.assertFalse(schema_refuses(e))
        v0 = chip()
        v0["features"] = copy.deepcopy(feats)
        self.refused(v0, "kind 'mounting_hole' needs schema_version 1")
        e["features"]["items"][-1] = {"id": "H1", "kind": "mounting_hole", "source": "synthetic",
                                      "box_mm": {"min_mm": [0, 0, 0], "max_mm": [1, 1, 1]}}
        self.refused(e, "a mounting_hole is a cylinder_mm")

    def test_a_version_nobody_knows_is_refused_not_guessed(self):
        for bad in (4, -1, 99):
            e = module()
            e["schema_version"] = bad
            errs = check(e)
            self.assertEqual(len(errs), 1, errs)
            self.assertIn("not a version this validator knows", errs[0])
            self.assertTrue(schema_refuses(e))

    def test_a_version_of_the_wrong_type_is_refused(self):
        """False == 0 and True == 1 in Python. Before ADR-0010, false passed as version 0."""
        for bad in (False, True, "0", "1", None, [0], {"v": 1}):
            e = module()
            e["schema_version"] = bad
            self.refused(e, "not a version this validator knows")
        # 1.0 is an integer to JSON Schema and a float to the validator: the gate is stricter.
        e = module()
        e["schema_version"] = 1.0
        self.refused(e, "not a version this validator knows", by_schema=False)

    def test_a_version_1_id_is_bounded_and_a_version_0_id_is_not(self):
        long_id = "electronic/" + "a" * 65
        v0 = chip()
        v0["id"] = long_id
        self.assertEqual(check(v0), [])
        self.assertFalse(schema_refuses(v0))
        v1 = dict(v0, schema_version=1)
        self.refused(v1, "longer than 64 characters")
        v1["id"] = "electronic/" + "a" * 64
        self.assertEqual(check(v1), [])

    def test_part_kind_and_the_module_block_come_together(self):
        self.refused(mutated(lambda e: e.pop("module")), "needs the module block")
        self.refused(mutated(lambda e: e.pop("part_kind")), "needs part_kind 'module'")

    def test_part_kind_has_one_value(self):
        for bad in ("chip", "Module", "", None, ["module"], 1):
            e = module()
            e["part_kind"] = bad
            self.refused(e, "part_kind must be one of")

    def test_part_kind_is_for_the_electronic_namespace(self):
        for namespace in ("boards", "mechanical"):
            e = module()
            e["namespace"] = namespace
            e["id"] = f"{namespace}/placeholder-module"
            self.refused(e, "electronic namespace only")


def _pin(e, name):
    return next(p for p in e["module"]["pins"] if p["name"] == name)


# (what changes, the message it must produce, whether the JSON Schema can state the rule too)
MODULE_CASES = [
    ("module is not an object", lambda e: e.update(module=[]), "module must be an object", True),
    ("no source", lambda e: e["module"].pop("source"), "module.source is missing", True),
    ("no datasheet", lambda e: e["module"].pop("datasheet"), "module.datasheet is missing", True),
    ("no chips", lambda e: e["module"].pop("chips"), "module.chips is missing", True),
    ("no domains", lambda e: e["module"].pop("domains"), "module.domains is missing", True),
    ("no pins", lambda e: e["module"].pop("pins"), "module.pins is missing", True),
    ("an unknown key", lambda e: e["module"].update(mass_g=3), "module has unknown keys ['mass_g']", True),
    ("a domain is a string", lambda e: e["module"]["domains"].__setitem__(0, "vin"),
     "module.domains[0] must be an object", True),
    ("a pin is a string", lambda e: e["module"]["pins"].__setitem__(0, "VIN"),
     "module.pins[0] must be an object", True),

    ("source is a string", lambda e: e["module"].update(source=OTHER), "module.source must be an object", True),
    ("source has no citation", lambda e: e["module"]["source"].pop("citation"), "no citation of its own", True),
    ("source citation is blank", lambda e: e["module"]["source"].update(citation="  "), "no citation of its own", False),
    ("source has an unknown key", lambda e: e["module"]["source"].update(model_sha256="0" * 64),
     "module.source has unknown keys", True),
    ("source note is not a string", lambda e: e["module"]["source"].update(note=3), "module.source.note must be a string", True),

    ("datasheet is free text", lambda e: e["module"].update(datasheet="Placeholder datasheet rev 2"),
     "module.datasheet must be a citation", False),
    ("datasheet is a URL", lambda e: e["module"].update(datasheet="https://example.invalid/ds.pdf"),
     "module.datasheet must be a citation", False),
    ("datasheet marker with an empty reason", lambda e: e["module"].update(datasheet="TODO(source): "),
     "module.datasheet must be a citation", False),
    ("datasheet marker run into other text", lambda e: e["module"].update(datasheet="TODO(source) later"),
     "module.datasheet must be a citation", False),
    ("datasheet marker over two lines", lambda e: e["module"].update(datasheet="TODO(source): a\nvault:sha256:" + "ab" * 32),
     "module.datasheet must be a citation", False),
    ("datasheet citation with a trailing line break", lambda e: e["module"].update(datasheet=OTHER + "\n"),
     "module.datasheet must be a citation", False),
    ("datasheet is a number", lambda e: e["module"].update(datasheet=7), "module.datasheet must be a citation", True),

    ("chips is empty", lambda e: e["module"].update(chips=[]), "module.chips must list 1 to 8", True),
    ("chips is a string", lambda e: e["module"].update(chips="electronic/placeholder-chip"), "module.chips must list 1 to 8", True),
    ("nine chips", lambda e: e["module"].update(chips=[f"electronic/c{i}" for i in range(9)]), "module.chips must list 1 to 8", True),
    ("a chip twice", lambda e: e["module"].update(chips=["electronic/placeholder-chip"] * 2), "lists a chip twice", True),
    ("a chip outside electronic", lambda e: e["module"].update(chips=["boards/placeholder-chip"]),
     "module.chips[0] must be an 'electronic/<slug>' id", True),
    ("a chip id in upper case", lambda e: e["module"].update(chips=["electronic/Placeholder"]),
     "module.chips[0] must be an 'electronic/<slug>' id", True),
    ("a chip id with a path in it", lambda e: e["module"].update(chips=["electronic/../boards/x"]),
     "module.chips[0] must be an 'electronic/<slug>' id", True),
    ("a chip id that is a number", lambda e: e["module"].update(chips=[5]), "module.chips[0] must be", True),

    ("domains is empty", lambda e: e["module"].update(domains=[]), "module.domains must list 1 to 8", True),
    ("a domain declared twice", lambda e: e["module"]["domains"].append({"name": "vin", "min_v": 1, "max_v": 2}),
     "domain 'vin' is declared twice", False),
    ("a domain name in upper case", lambda e: e["module"]["domains"][0].update(name="VIN"), "name must be a lower-case name", True),
    ("a domain with min above max", lambda e: e["module"]["domains"][0].update(min_v=6.0),
     "needs 0 < min_v <= max_v <= 1000", False),
    ("a domain at zero volts", lambda e: e["module"]["domains"][0].update(min_v=0), "needs 0 < min_v <= max_v <= 1000", True),
    ("a negative rail", lambda e: e["module"]["domains"][0].update(min_v=-5, max_v=-3), "needs 0 < min_v <= max_v <= 1000", True),
    ("a domain in millivolts", lambda e: e["module"]["domains"][0].update(max_v=5500), "needs 0 < min_v <= max_v <= 1000", True),
    ("a domain voltage as text", lambda e: e["module"]["domains"][0].update(max_v="5.5"), "needs min_v and max_v, numbers in volts", True),
    ("a domain voltage as a boolean", lambda e: e["module"]["domains"][0].update(min_v=True), "needs min_v and max_v, numbers in volts", True),
    ("a domain with no max", lambda e: e["module"]["domains"][0].pop("max_v"), "needs min_v and max_v, numbers in volts", True),
    ("a domain with an unknown key", lambda e: e["module"]["domains"][0].update(nominal_v=5), "module.domains[0] has unknown keys", True),
    ("a domain no pin uses", lambda e: e["module"]["domains"].append({"name": "spare", "min_v": 1, "max_v": 2}),
     "'spare' is declared and no pin uses it", False),

    ("pins is empty", lambda e: e["module"].update(pins=[]), "module.pins must list 1 to 256", True),
    ("a pin name twice", lambda e: e["module"]["pins"].append({"name": "SDA", "functions": ["no_connect"]}),
     "pin name is used twice", False),
    ("pin names differing only by case", lambda e: e["module"]["pins"].append({"name": "sda", "functions": ["no_connect"]}),
     "pin name is used twice", False),
    ("a pin name with a dot", lambda e: _pin(e, "SDA").update(name="U1.SDA"), "must be a pin name a project can wire to", True),
    ("a pin name with a space", lambda e: _pin(e, "SDA").update(name="SD A"), "must be a pin name a project can wire to", True),
    ("a pin name of 25 characters", lambda e: _pin(e, "SDA").update(name="A" * 25), "must be a pin name a project can wire to", True),
    ("a pin with no name", lambda e: _pin(e, "NC").pop("name"), "must be a pin name a project can wire to", True),
    ("a pin with no functions", lambda e: _pin(e, "SDA").update(functions=[]), "functions must list 1 to 4 of", True),
    ("a pin with a function nobody defined", lambda e: _pin(e, "SDA").update(functions=["can_h"]), "functions must list 1 to 4 of", True),
    ("a pin with five functions",
     lambda e: _pin(e, "SDA").update(functions=["i2c_sda", "spi_mosi", "uart_tx", "digital_io", "analog_in"]),
     "functions must list 1 to 4 of", True),
    ("a pin function twice", lambda e: _pin(e, "SDA").update(functions=["i2c_sda", "i2c_sda"]), "lists a function twice", True),
    ("ground sharing a pin", lambda e: _pin(e, "GND").update(functions=["ground", "digital_io"]), "ground stands alone on a pin", True),
    ("a ground pin with a domain", lambda e: _pin(e, "GND").update(domain="logic"), "a ground pin carries no voltage domain", True),
    ("an unconnected pin with a domain", lambda e: _pin(e, "NC").update(domain="logic"),
     "a no_connect pin carries no voltage domain", True),
    ("a working pin with no domain", lambda e: _pin(e, "SDA").pop("domain"), "domain must name one of module.domains", True),
    ("a pin in an undeclared domain", lambda e: _pin(e, "SDA").update(domain="v5"), "domain must name one of module.domains", False),
    ("no power input", lambda e: _pin(e, "VIN").update(functions=["enable"]), "module.pins has no power_in pin", True),
    ("no ground", lambda e: e["module"]["pins"].remove(_pin(e, "GND")), "module.pins has no ground pin", True),
    ("a pin with an unknown key", lambda e: _pin(e, "SDA").update(pull_up_ohm=4700), "has unknown keys ['pull_up_ohm']", True),

    ("i2c is a list", lambda e: e["module"].update(i2c=[16]), "module.i2c must be an object", True),
    ("no i2c addresses", lambda e: e["module"]["i2c"].update(addresses_7bit=[]), "addresses_7bit must list 1 to 16", True),
    ("an 8-bit address", lambda e: e["module"]["i2c"].update(addresses_7bit=[16, 128]), "addresses_7bit must list 1 to 16", True),
    ("a negative address", lambda e: e["module"]["i2c"].update(addresses_7bit=[16, -1]), "addresses_7bit must list 1 to 16", True),
    ("an address twice", lambda e: e["module"]["i2c"].update(addresses_7bit=[16, 16]), "addresses_7bit must list 1 to 16", True),
    ("an address as hex text", lambda e: e["module"]["i2c"].update(addresses_7bit=["0x10"]), "addresses_7bit must list 1 to 16", True),
    ("an address as a boolean", lambda e: e["module"]["i2c"].update(addresses_7bit=[True], default_7bit=True),
     "addresses_7bit must list 1 to 16", True),
    ("an address as a float", lambda e: e["module"]["i2c"].update(addresses_7bit=[16.0, 17]), "addresses_7bit must list 1 to 16", False),
    ("a default that is not an address", lambda e: e["module"]["i2c"].update(default_7bit=18),
     "default_7bit must be one of addresses_7bit", False),
    ("i2c with an unknown key", lambda e: e["module"]["i2c"].update(addresses_10bit=[600]), "module.i2c has unknown keys", True),
    ("addresses with no i2c pins",
     lambda e: (_pin(e, "SDA").update(functions=["spi_mosi"]), _pin(e, "SCL").update(functions=["spi_sck"])),
     "the pins have no i2c_sda and i2c_scl", False),
    ("addresses with an SDA pin and no SCL pin", lambda e: _pin(e, "SCL").update(functions=["spi_sck"]),
     "the pins have no i2c_sda and i2c_scl", False),
    ("addresses with an SCL pin and no SDA pin", lambda e: _pin(e, "SDA").update(functions=["spi_mosi"]),
     "the pins have no i2c_sda and i2c_scl", False),
    ("a default that is a boolean", lambda e: e["module"]["i2c"].update(addresses_7bit=[1, 16], default_7bit=True),
     "default_7bit must be one of addresses_7bit", True),
]


class ModuleRules(unittest.TestCase):
    def test_each_rule_fires_alone_and_names_itself(self):
        self.assertEqual(check(module()), [])
        for label, change, needle, _ in MODULE_CASES:
            with self.subTest(label):
                errs = check(mutated(change))
                self.assertTrue(any(needle in x for x in errs), errs)

    def test_datasheet_accepts_a_citation_or_the_marker(self):
        for ok in (VAULT, "doi:10.1000/placeholder", "TODO(source)", "TODO(source): datasheet not yet held in the vault"):
            self.assertEqual(check(mutated(lambda e: e["module"].update(datasheet=ok)), strict=True), [], ok)

    def test_i2c_is_optional_and_so_is_its_default(self):
        self.assertEqual(check(mutated(lambda e: e["module"].pop("i2c"))), [])
        self.assertEqual(check(mutated(lambda e: e["module"]["i2c"].pop("default_7bit"))), [])

    def test_the_module_source_is_swept_by_the_strict_citation_gate(self):
        e = mutated(lambda e: e["module"]["source"].update(citation="read off the silkscreen"))
        self.assertEqual(check(e), [])
        self.assertTrue(any("$.module.source" in x and "free text" in x for x in check(e, strict=True)))

    def test_a_siyuan_reference_inside_the_module_block_is_refused(self):
        e = mutated(lambda e: e["module"]["source"].update(note="siyuan://blocks/20260106123456-abcdefg"))
        self.assertTrue(any("SiYuan" in x and "module" in x for x in check(e)))


def full():
    """The placeholder module with an envelope and a feature set, so every block has something to break."""
    e = module()
    e["attributes"] = {}
    e["envelope_mm"] = {"x": 10, "y": 20, "z": 4, "tolerance_mm": 0.1, "source": {"citation": VAULT}}
    e["features"] = copy.deepcopy(FEATURES)
    return e


def _item(e, i):
    return e["features"]["items"][i]


# Rules older than version 1 that no test measured against their absence. A
# mutation run on 2026-12-12 deleted each error in validate.py in turn and the
# suite still passed for these, so each gets a case: (label, change, message).
STANDING_CASES = [
    ("no id", lambda e: e.pop("id"), "missing required field 'id'"),
    ("an empty name", lambda e: e.update(name=""), "'name' is empty"),
    ("an unknown namespace", lambda e: e.update(namespace="widgets"), "bad namespace 'widgets'"),
    ("an id from another namespace", lambda e: e.update(id="boards/placeholder-module"),
     "id prefix does not match namespace"),
    ("an unknown top-level key", lambda e: e.update(mass_g=3), "unknown top-level keys ['mass_g']"),
    ("a length with no unit", lambda e: e["attributes"].update(board_width=3),
     "length-like numeric field 'attributes.board_width' must end in _mm"),
    ("envelope is a list", lambda e: e.update(envelope_mm=[1, 2, 3]), "envelope_mm must be an object"),
    ("envelope has no x", lambda e: e["envelope_mm"].pop("x"), "envelope_mm.x missing or not a number"),
    ("envelope y is zero", lambda e: e["envelope_mm"].update(y=0), "envelope_mm.y must be positive"),
    ("envelope tolerance is zero", lambda e: e["envelope_mm"].update(tolerance_mm=0),
     "envelope_mm.tolerance_mm must be a positive number"),
    ("envelope has no source", lambda e: e["envelope_mm"].pop("source"), "envelope_mm has no citation of its own"),
    ("envelope source is a string", lambda e: e["envelope_mm"].update(source=VAULT),
     "envelope_mm has no citation of its own"),
    ("envelope citation is a number", lambda e: e["envelope_mm"]["source"].update(citation=3),
     "envelope_mm has no citation of its own"),
    ("envelope citation is blank", lambda e: e["envelope_mm"]["source"].update(citation="  "),
     "envelope_mm has no citation of its own"),
    ("envelope has an unknown key", lambda e: e["envelope_mm"].update(mass_g=3),
     "envelope_mm has unknown keys ['mass_g']"),
    ("features is a list", lambda e: e.update(features=[]), "features must be an object"),
    ("features has an unknown key", lambda e: e["features"].update(mass_g=3), "features has unknown keys ['mass_g']"),
    ("features has no source", lambda e: e["features"].pop("source"), "features.source missing"),
    ("features source has no citation", lambda e: e["features"]["source"].update(citation=""),
     "features.source has no citation"),
    ("features source has an unknown key", lambda e: e["features"]["source"].update(mass_g=3),
     "features.source has unknown keys ['mass_g']"),
    ("features has no frame", lambda e: e["features"].update(frame=" "), "features.frame missing"),
    ("features has no items", lambda e: e["features"].update(items=[]), "features.items must be a non-empty list"),
    ("an item is a string", lambda e: e["features"]["items"].__setitem__(0, "Board"),
     "features.items[0] must be an object"),
    ("an item has no id", lambda e: _item(e, 0).pop("id"), "features.items[0]: id missing"),
    ("an item has an unknown kind", lambda e: _item(e, 0).update(kind="widget"), "'Board': kind must be one of"),
    ("an item has no source", lambda e: _item(e, 0).pop("source"), "'Board': no source"),
    ("an item has an unknown key", lambda e: _item(e, 0).update(mass_g=3), "'Board': unknown keys ['mass_g']"),
    ("a box corner has two numbers", lambda e: _item(e, 0)["box_mm"].update(min_mm=[0, 0]),
     "'Board': box_mm needs min_mm and max_mm"),
    ("a box has an unknown key", lambda e: _item(e, 0)["box_mm"].update(mass_g=3), "'Board': box_mm has unknown keys"),
    ("access is a list", lambda e: _item(e, 1).update(access=[]), "'USB1': access must be an object"),
    ("access points nowhere", lambda e: _item(e, 1)["access"].update(direction="up"),
     "'USB1': access.direction must be"),
    ("access section has one number", lambda e: _item(e, 1)["access"].update(section_mm=[4]),
     "'USB1': access.section_mm must be two positive numbers"),
    ("access has no source", lambda e: _item(e, 1)["access"].pop("source"), "'USB1': access has no source"),
    ("access has an unknown key", lambda e: _item(e, 1)["access"].update(mass_g=3), "'USB1': access has unknown keys"),
]


class StandingRules(unittest.TestCase):
    """What every version answers to. None of it is new; all of it now has a test that fails without it."""

    def test_the_full_fixture_is_valid(self):
        self.assertEqual(check(full()), [])

    def test_each_rule_names_itself(self):
        for label, change, needle in STANDING_CASES:
            with self.subTest(label):
                errs = check(mutated(change, base=full))
                self.assertTrue(any(needle in x for x in errs), errs)

    def test_a_file_in_the_wrong_folder_is_refused(self):
        errs = validate.check_entry(full(), "boards")
        self.assertIn("file is in data/boards/ but namespace is 'electronic'", errs)

    def test_an_envelope_is_checked_inside_an_entry(self):
        """check_entry calls the envelope rules; deleting that call left the suite green."""
        e = chip()
        e["envelope_mm"] = {"x": 1, "y": 1, "source": {"citation": VAULT}}
        self.assertTrue(any("envelope_mm.z missing" in x for x in check(e)))


class Reader(unittest.TestCase):
    """What validate.load refuses at every schema version, and that it refuses rather than crashes."""

    def refused(self, text, needle):
        errs = check(text)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn(needle, errs[0])

    def test_a_key_may_not_appear_twice(self):
        body = json.dumps(chip())[1:]
        self.refused('{"schema_version": 1, ' + body, "key 'schema_version' appears twice")
        self.refused(json.dumps(chip()).replace('"citation": "', '"citation": "x", "citation": "'), "key 'citation' appears twice")

    def test_numbers_are_finite_and_exact(self):
        base = json.dumps(dict(chip(), attributes={"n": 12345}))
        self.assertEqual(check(base), [])
        for literal, needle in (("NaN", "NaN is not a number"), ("Infinity", "Infinity is not a number"),
                                ("-Infinity", "-Infinity is not a number"), ("1e999", "overflows"),
                                ("-1e999", "overflows"), (str(2 ** 53 + 1), "beyond 2^53"),
                                ("9" * 5000, "invalid JSON")):
            with self.subTest(literal[:12]):
                self.refused(base.replace("12345", literal), needle)
        self.assertEqual(check(base.replace("12345", str(2 ** 53))), [])

    def test_an_entry_is_one_object_in_utf8(self):
        self.refused("[]", "an entry is a JSON object")
        self.refused('"electronic/x"', "an entry is a JSON object")
        self.refused("null", "an entry is a JSON object")
        self.refused("", "invalid JSON")
        self.refused(json.dumps(chip()) + "{}", "invalid JSON")
        self.refused(b"\xff\xfe" + json.dumps(chip()).encode("utf-16-le"), "invalid JSON")
        self.refused("[" * 100_000, "nested too deeply")

    def test_fields_of_the_wrong_type_are_errors_not_tracebacks(self):
        for field, bad in (("id", 5), ("id", None), ("id", ["electronic/x"]), ("namespace", {}), ("namespace", []),
                           ("name", 1), ("source", "a citation"), ("source", None), ("source", []),
                           ("description", 3), ("attributes", []), ("links", "x")):
            with self.subTest(field=field, bad=bad):
                e = chip()
                e[field] = bad
                errs = check(e)
                self.assertTrue(any(f"'{field}' must be" in x for x in errs), errs)
                self.assertTrue(schema_refuses(e))

    def test_patterns_match_the_whole_string(self):
        """`$` also matches before a final line break; fullmatch does not."""
        for field, value in (("id", "electronic/placeholder-chip\n"),):
            e = chip()
            e[field] = value
            self.assertTrue(any("bad id" in x for x in check(e)), field)
        e = module()
        e["features"] = copy.deepcopy(FEATURES)
        e["features"]["source"]["model_sha256"] = "0" * 64 + "\n"
        self.assertTrue(any("model_sha256" in x for x in check(e)))

    def test_no_shape_of_input_raises(self):
        """Replace every node of a full record with every kind of JSON value, and delete it.

        The validator may say anything about the result except by exception.
        """
        base = module()
        base["features"] = copy.deepcopy(FEATURES)
        base["envelope_mm"] = {"x": 1, "y": 2, "z": 3, "tolerance_mm": 0.1, "source": {"citation": VAULT}}
        base["attributes"] = {"bus": "i2c"}
        base["links"] = {"a": "b"}
        junk = [None, True, False, 0, -1, 1.5, "", "x", "module", [], {}, [1], ["x"], [[]], [{}], {"a": 1},
                {"citation": 1}, {"name": []}, {"functions": "ground"}]

        def paths(node, here=()):
            yield here
            if isinstance(node, dict):
                for k in node:
                    yield from paths(node[k], here + (k,))
            elif isinstance(node, list):
                for i in range(len(node)):
                    yield from paths(node[i], here + (i,))

        runs = 0
        for path in list(paths(base)):
            if not path:
                continue
            for value in junk + ["<delete>"]:
                e = copy.deepcopy(base)
                parent = e
                for step in path[:-1]:
                    parent = parent[step]
                if value == "<delete>":
                    del parent[path[-1]]
                else:
                    parent[path[-1]] = value
                for version in (1, 0):
                    if path != ("schema_version",):
                        e["schema_version"] = version
                    with self.subTest(path=path, value=value, version=version):
                        self.assertIsInstance(validate.check_entry(e, "electronic", strict=True), list)
                        validate.check_references([(Path("a.json"), e), (Path("b.json"), copy.deepcopy(e))])
                        validate.unsourced_datasheets([(Path("a.json"), e)])
                        emit_rust.render_part(e) if validate.check_entry(e, "electronic") == [] else None
                    runs += 1
        self.assertGreater(runs, 4000)  # guards against a walk that visits nothing


class ReaderShape(unittest.TestCase):
    """What a parser reads and a later step cannot hold. Each of these was a crash,
    or a silent change to the data, found by review."""

    def refused(self, text, needle):
        errs = check(text)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn(needle, errs[0])

    def nested(self, lists):
        # attributes is level 2 and the first list level 3, so the last is level lists + 2.
        return json.dumps(chip())[:-1] + ', "attributes": {"x": ' + "[" * lists + "]" * lists + "}}"

    def test_nesting_has_a_stated_limit(self):
        self.assertEqual(check(self.nested(validate.MAX_DEPTH - 2)), [])
        self.refused(self.nested(validate.MAX_DEPTH - 1), f"more than {validate.MAX_DEPTH} levels")
        for lists in (990, 1000, 1100, 5000):
            with self.subTest(lists):
                self.refused(self.nested(lists), "nested too deeply")

    def test_half_a_surrogate_pair_is_refused(self):
        base = json.dumps(dict(chip(), name="PLACEHOLDER"))
        self.refused(base.replace("PLACEHOLDER", "a\\ud800b"), "cannot be written as UTF-8")
        self.refused(base.replace('"name"', '"na\\udfffme"'), "cannot be written as UTF-8")
        self.assertEqual(check(base.replace("PLACEHOLDER", "a\\ud83d\\ude00b")), [])

    def test_a_refused_file_is_reported_and_the_run_goes_on(self):
        text = json.dumps(chip()).replace(chip()["id"], "electronic/\\ud800")
        self.assertIn("\\ud800", text)
        code, out = run_main(text, chip())
        self.assertEqual(code, 1, out)
        self.assertIn("cannot be written as UTF-8", out)
        self.assertIn("1/2 entries valid", out)
        out.encode("utf-8")

    def test_a_proto_key_is_refused_at_any_depth(self):
        self.refused(json.dumps(dict(chip(), attributes={"__proto__": {"x": 1}})), "key '__proto__'")
        self.refused(json.dumps(dict(chip(), attributes={"a": [{"__proto__": 1}]})), "key '__proto__'")
        self.assertEqual(check(dict(chip(), attributes={"note": "__proto__"})), [])


class Sources(unittest.TestCase):
    """Every `source`, wherever it sits: a string or an object, a string citation, a real date."""

    def has(self, needle, e, strict=True):
        errs = check(e, strict=strict)
        self.assertTrue(any(needle in x for x in errs), (needle, errs))

    def test_a_citation_is_a_string_wherever_it_sits(self):
        for bad in (5, ["x"], {"a": 1}, True, None):
            with self.subTest(bad=bad):
                self.has("$.source.citation must be a string", mutated(lambda e: e["source"].update(citation=bad), base=chip))
                self.has("$.module.source.citation must be a string",
                         mutated(lambda e: e["module"]["source"].update(citation=bad)))
                self.has("$.features.source.citation must be a string",
                         mutated(lambda e: e["features"]["source"].update(citation=bad), base=full))
                if not isinstance(bad, dict):  # an object is allowed; what it holds is checked above
                    self.has("$.features.items[0].source must be a string or an object",
                             mutated(lambda e: _item(e, 0).update(source=bad), base=full))

    def test_retrieved_is_a_real_date(self):
        ok = mutated(lambda e: e["source"].update(retrieved="2026-12-12"), base=chip)
        self.assertEqual(check(ok, strict=True), [])
        for bad in (5, None, "yesterday", "2026-13-45", "2026-12-12\n", "20261212", "2026-12-12T00:00:00"):
            with self.subTest(bad=bad):
                self.has("$.source.retrieved must be a date", mutated(lambda e: e["source"].update(retrieved=bad), base=chip))
                self.has("$.module.source.retrieved must be a date",
                         mutated(lambda e: e["module"]["source"].update(retrieved=bad)), strict=False)

    def test_strict_matches_a_citation_whole(self):
        self.assertEqual(check(module(), strict=True), [])
        for padded in (" " + VAULT, VAULT + "\n", VAULT + " ", "\t" + VAULT):
            with self.subTest(padded=padded):
                e = mutated(lambda e: e["source"].update(citation=padded), base=chip)
                self.assertEqual(check(e), [])
                self.has("$.source.citation is free text", e)
                self.has("$.module.source.citation is free text",
                         mutated(lambda e: e["module"]["source"].update(citation=padded)))


class ModuleOrNot(unittest.TestCase):
    """is_module decides whether a chip reference names a bare part. Either half of
    the pair marks a module, so a half-written one cannot be used as a chip."""

    def test_either_half_marks_a_module(self):
        self.assertTrue(validate.is_module({"module": {}}))
        self.assertTrue(validate.is_module({"part_kind": "module"}))
        self.assertFalse(validate.is_module(chip()))
        self.assertFalse(validate.is_module({"part_kind": "other"}))
        self.assertFalse(validate.is_module(["module"]))

    def test_a_chip_reference_to_half_a_module_is_refused(self):
        for half in ({"module": {}}, {"part_kind": "module"}):
            with self.subTest(half=half):
                found = validate.check_references([(Path("m.json"), module()), (Path("c.json"), dict(chip(), **half))])
                self.assertTrue(any("which is itself a module" in msg for _, msg in found), found)


class RustLiterals(unittest.TestCase):
    """Rust has no backspace or form-feed escape and writes a code point in braces.
    JSON's spelling of a control character does not compile."""

    def test_control_characters_are_spelled_the_rust_way(self):
        self.assertEqual(emit_rust.rust_str("a\x00b\x01c\x08d\x0ce\x7ff"), '"a\\u{0}b\\u{1}c\\u{8}d\\u{c}e\\u{7f}f"')
        self.assertEqual(emit_rust.rust_str('q"b\\s\nn\rr\tt'), '"q\\"b\\\\s\\nn\\rr\\tt"')

    def test_ordinary_text_is_spelled_as_before(self):
        for text in ("plain", "µ ° Ω é 中", "a/b {c} $d `e` */ 'f'", "  ", "", 'say "hi"\n\tback\\slash'):
            with self.subTest(text=text):
                self.assertEqual(emit_rust.rust_str(text), json.dumps(text, ensure_ascii=False))


class CrossRecords(unittest.TestCase):
    """Rules no single file can show: an id names one record, and a chip reference resolves."""

    def failed(self, needle, *entries):
        code, out = run_main(*entries)
        self.assertEqual(code, 1, out)
        self.assertIn(needle, out)
        return out

    def test_a_chip_that_is_not_in_the_registry(self):
        out = self.failed("names 'electronic/placeholder-chip', which is not a record in this registry", module())
        self.assertIn("0/1 entries valid", out)

    def test_a_module_cannot_be_its_own_chip(self):
        e = mutated(lambda e: e["module"].update(chips=["electronic/placeholder-module"]))
        self.failed("module.chips names the module itself", e, chip())

    def test_a_chip_reference_cannot_name_another_module(self):
        other = module()
        other["id"] = "electronic/placeholder-module-b"
        other["module"]["chips"] = ["electronic/placeholder-module"]
        out = self.failed("which is itself a module", module(), chip(), other)
        self.assertIn("2/3 entries valid", out)

    def test_two_modules_cannot_name_each_other(self):
        a, b = module(), module()
        b["id"] = "electronic/placeholder-module-b"
        a["module"]["chips"] = [b["id"]]
        b["module"]["chips"] = [a["id"]]
        out = self.failed("which is itself a module", a, b)
        self.assertIn("0/2 entries valid", out)

    def test_an_id_names_one_record(self):
        out = self.failed("id 'electronic/placeholder-chip' is declared by 2 files", module(), chip(), chip())
        self.assertIn("1/3 entries valid", out)

    def test_a_missing_datasheet_is_allowed_and_never_silent(self):
        e = mutated(lambda e: e["module"].update(datasheet="TODO(source): not yet held"))
        code, out = run_main(e, chip())
        self.assertEqual(code, 0, out)
        self.assertIn("note: 1 module record(s) have no datasheet yet (TODO(source)): electronic/placeholder-module", out)

    def test_a_file_that_cannot_be_read_does_not_hide_the_others(self):
        code, out = run_main(module(), chip(), '{"schema_version": 0, "schema_version": 1}')
        self.assertEqual(code, 1)
        self.assertIn("appears twice", out)
        self.assertIn("2/3 entries valid", out)


class SchemaAndValidatorAgree(unittest.TestCase):
    """Two hand-kept statements of one contract, held together by test."""

    @classmethod
    def setUpClass(cls):
        cls.schema = json.loads((ROOT / "schema" / "part.schema.json").read_text(encoding="utf-8"))
        cls.mod = cls.schema["$defs"]["module"]["properties"]

    def test_the_lists_are_the_same_lists(self):
        props = self.schema["properties"]
        self.assertEqual(props["schema_version"]["enum"], list(validate.SCHEMA_VERSIONS))
        self.assertEqual(props["part_kind"]["enum"], list(validate.PART_KINDS))
        self.assertEqual(set(props["namespace"]["enum"]), validate.NAMESPACES)
        self.assertEqual(self.schema["$defs"]["feature"]["properties"]["kind"]["enum"], list(validate.FEATURE_KINDS_V1))
        pin = self.mod["pins"]["items"]
        self.assertEqual(pin["properties"]["functions"]["items"]["enum"], list(validate.PIN_FUNCTIONS))
        self.assertEqual(pin["if"]["properties"]["functions"]["contains"]["enum"], list(validate.PASSIVE_FUNCTIONS))
        self.assertEqual(set(props) - {"part_kind", "module", "arduino", "pinout"}, validate.TOP_LEVEL_KEYS)
        self.assertEqual({"part_kind", "module"}, validate.V1_TOP_LEVEL_KEYS)
        self.assertEqual({"arduino"}, validate.V2_TOP_LEVEL_KEYS)
        self.assertEqual({"pinout"}, validate.V3_TOP_LEVEL_KEYS)

    def test_the_patterns_are_the_same_patterns(self):
        def anchored(regex):
            return "^" + regex.pattern + "$"
        pin = self.mod["pins"]["items"]["properties"]
        self.assertEqual(self.mod["chips"]["items"]["pattern"], anchored(validate.CHIP_ID_RE))
        self.assertEqual(pin["name"]["pattern"], anchored(validate.PIN_NAME_RE))
        self.assertEqual(pin["domain"]["pattern"], anchored(validate.DOMAIN_NAME_RE))
        self.assertEqual(self.mod["domains"]["items"]["properties"]["name"]["pattern"], anchored(validate.DOMAIN_NAME_RE))
        v1_id = self.schema["allOf"][0]["else"]["properties"]["id"]["pattern"]
        self.assertEqual(v1_id.replace("(boards|", "(?:boards|"), anchored(validate.V1_ID_RE))
        self.assertEqual(self.schema["properties"]["id"]["pattern"], validate.ID_RE.pattern)

    def test_the_bounds_are_the_same_bounds(self):
        self.assertEqual(self.mod["chips"]["maxItems"], validate.MAX_CHIPS)
        self.assertEqual(self.mod["domains"]["maxItems"], validate.MAX_DOMAINS)
        self.assertEqual(self.mod["pins"]["maxItems"], validate.MAX_PINS)
        self.assertEqual(self.mod["pins"]["items"]["properties"]["functions"]["maxItems"], validate.MAX_PIN_FUNCTIONS)
        self.assertEqual(self.mod["i2c"]["properties"]["addresses_7bit"]["maxItems"], validate.MAX_I2C_ADDRESSES)
        for bound in ("min_v", "max_v"):
            self.assertEqual(self.mod["domains"]["items"]["properties"][bound]["maximum"], validate.MAX_DOMAIN_V)

    def test_every_case_the_schema_can_state_gets_the_same_verdict(self):
        """The schema never accepts what it claims to cover, and never refuses what the validator accepts."""
        for label, change, _, by_schema in MODULE_CASES:
            with self.subTest(label):
                self.assertEqual(schema_refuses(mutated(change)), by_schema)

    def test_the_schema_accepts_what_the_validator_accepts(self):
        accepted = [module(), chip(), dict(chip(), schema_version=1),
                    mutated(lambda e: e["module"].pop("i2c")),
                    mutated(lambda e: e["module"].update(datasheet="TODO(source)"))]
        for e in accepted:
            self.assertEqual(check(e, strict=True), [])
            self.assertFalse(schema_refuses(e))


class Bindings(unittest.TestCase):
    """A module must not reach a consumer looking like a bare part."""

    def test_rust_carries_the_kind_and_the_module_block(self):
        text = emit_rust.render_part(module())
        self.assertIn("part_kind: Some(PartKind::Module)", text)
        self.assertIn("module_json: Some(", text)
        self.assertIn("placeholder-chip", text)
        plain = emit_rust.render_part(chip())
        self.assertIn("part_kind: None", plain)
        self.assertIn("module_json: None", plain)

    def test_rust_module_json_is_canonical_and_round_trips(self):
        text = emit_rust.render_part(module())
        line = next(x for x in text.splitlines() if "module_json" in x)
        literal = line.split("Some(", 1)[1].rsplit(")", 1)[0]
        self.assertEqual(json.loads(json.loads(literal)), module()["module"])

    def test_rust_declares_every_kind(self):
        header = emit_rust.render_header()
        for kind in validate.PART_KINDS:
            self.assertIn(f'PartKind::{emit_rust.rust_variant(kind)} => "{kind}",', header)
        self.assertIn("pub part_kind: Option<PartKind>,", header)

    def test_typescript_types_name_every_value(self):
        header = emit_ts.render_header()
        for value in validate.PIN_FUNCTIONS + validate.FEATURE_KINDS_V1 + validate.PART_KINDS:
            self.assertIn(f'"{value}"', header)
        self.assertIn("schema_version: 0 | 1 | 2 | 3;", header)
        self.assertIn("module?: PartModule;", header)


def namespace_disagreements(emitters, namespaces):
    """Where an emitter's namespace list differs from the validator's, as messages.

    `emitters` maps a file's name to the list it walks. The order of a list is
    the emitter's own (it decides the order of the generated file) and is not
    a difference."""
    found = []
    for name, listed in emitters.items():
        if len(set(listed)) != len(listed):
            found.append(f"{name}: a namespace is listed twice: {list(listed)}")
        if set(listed) != set(namespaces):
            found.append(f"{name}: lists {sorted(set(listed))}, validate.NAMESPACES is {sorted(namespaces)}")
    return found


class EmittersAndValidatorAgree(unittest.TestCase):
    """Each emitter walks data/ by its own copy of the namespace list. When the
    validator gains a namespace and an emitter does not, that folder's records
    are left out of the binding, and `--check` still passes: it compares the
    emitter's output with the committed binding, which lacks them too."""

    def test_the_emitters_list_the_validators_namespaces(self):
        emitters = {"scripts/emit_rust.py": emit_rust.NAMESPACES, "scripts/emit_ts.py": emit_ts.NAMESPACES}
        self.assertEqual(namespace_disagreements(emitters, validate.NAMESPACES), [])

    def test_each_difference_is_named(self):
        four = ("boards", "electronic", "mechanical", "material")
        cases = (("a namespace the emitter lacks", four[:3], "lists ['boards', 'electronic', 'mechanical'],"),
                 ("a namespace the validator lacks", four + ("optical",), "'optical'], validate.NAMESPACES is"),
                 ("a namespace written twice", four + ("boards",), "listed twice"))
        for label, listed, expected in cases:
            with self.subTest(label):
                found = namespace_disagreements({"scripts/emit_ts.py": listed}, set(four))
                self.assertEqual(len(found), 1, found)
                self.assertIn("scripts/emit_ts.py: ", found[0])
                self.assertIn(expected, found[0])

    def test_order_is_not_a_difference(self):
        self.assertEqual(namespace_disagreements({"x": ("material", "boards")}, {"boards", "material"}), [])


if __name__ == "__main__":
    unittest.main()
