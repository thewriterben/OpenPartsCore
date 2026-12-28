#!/usr/bin/env python3
"""Tests for schema version 3 and a board's pin list (ADR-0012).

    python -m unittest discover scripts

`boards/placeholder-board` describes no real board. It lives here, with the
tests, and never under data/.

As in test_module_record.py, each rule is measured against its absence: the
fixture passes, one change makes it fail, and the failure names the rule. The
flag on each case says whether the JSON Schema states the rule too.
"""
import copy, json, re, sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import emit_rust  # noqa: E402
import emit_ts  # noqa: E402
import validate  # noqa: E402
from test_arduino_boards import one  # noqa: E402
from test_module_record import OTHER, VAULT, check, module, mutated, run_main, schema_refuses  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def board():
    """A version 3 board with a pin list whose source states no voltage."""
    return {
        "schema_version": 3,
        "id": "boards/placeholder-board",
        "namespace": "boards",
        "name": "Placeholder board (describes no real board)",
        "source": {"citation": VAULT},
        "pinout": {
            "source": {"citation": OTHER, "note": "synthetic test fixture"},
            "complete": False,
            "pins": [
                {"name": "5V", "functions": ["power_in", "power_out"]},
                {"name": "GND", "functions": ["ground"]},
                {"name": "D4", "functions": ["digital_io", "analog_in", "i2c_sda"]},
                {"name": "D5", "functions": ["digital_io", "analog_in", "i2c_scl"]},
                {"name": "NC", "functions": ["no_connect"]},
            ],
        },
    }


def volts():
    """The same board with one domain of each form: a nominal figure, and a range."""
    e = board()
    e["pinout"]["domains"] = [{"name": "usb", "nominal_v": 5}, {"name": "logic", "min_v": 3.0, "max_v": 3.6}]
    e["pinout"]["pins"][0]["domain"] = "usb"
    e["pinout"]["pins"][2]["domain"] = "logic"
    e["pinout"]["pins"][3]["domain"] = "logic"
    return e


USB, LOGIC = 0, 1


def _domain(i, drop=(), **changes):
    def change(e):
        d = e["pinout"]["domains"][i]
        d.update(changes)
        for key in drop:
            del d[key]
    return change


def _unnamed(i, change):
    """Change domain 0 so that it has no usable name, and take the one pad off it,
    so the rule about the name is the only one left to speak."""
    def both(e):
        del e["pinout"]["pins"][0]["domain"]
        change(e)
    return both


def _set(key, value):
    return lambda e: e["pinout"].update({key: value})


def _drop(key):
    return lambda e: e["pinout"].pop(key)


def _pin(i, **changes):
    return lambda e: e["pinout"]["pins"][i].update(changes)


def _pins(fn):
    return lambda e: fn(e["pinout"]["pins"])


GND, D4, D5 = 1, 2, 3

# (label, base, change, the message it must cause, does the schema state it)
CASES = [
    ("not an object", board, lambda e: e.update(pinout=[]), "pinout must be an object", True),
    ("null", board, lambda e: e.update(pinout=None), "pinout must be an object", True),
    ("no source", board, _drop("source"), "pinout.source is missing", True),
    ("no complete", board, _drop("complete"), "pinout.complete is missing", True),
    ("no pins", board, _drop("pins"), "pinout.pins is missing", True),
    ("unknown key", board, _set("chip", "acme-1"), "pinout has unknown keys", True),
    ("source is a string", board, _set("source", OTHER), "pinout.source must be an object", True),
    ("source without a citation", board, lambda e: e["pinout"]["source"].pop("citation"),
     "pinout has no citation of its own", True),
    ("source with a blank citation", board, lambda e: e["pinout"]["source"].update(citation=" "),
     "pinout has no citation of its own", True),
    ("source with an unknown key", board, lambda e: e["pinout"]["source"].update(author="x"),
     "pinout.source has unknown keys", True),
    ("complete is a number", board, _set("complete", 1), "pinout.complete must be true or false", True),
    ("complete is a word", board, _set("complete", "true"), "pinout.complete must be true or false", True),
    ("complete is null", board, _set("complete", None), "pinout.complete must be true or false", True),
    ("pins is empty", board, _set("pins", []), "pinout.pins must list 1 to 256 pins", True),
    ("pins is not a list", board, _set("pins", {"GND": "ground"}), "pinout.pins must list 1 to 256 pins", True),
    ("too many pins", board, _pins(lambda p: p.extend({"name": f"P{i}", "functions": ["digital_io"]} for i in range(252))),
     "pinout.pins must list 1 to 256 pins", True),
    ("a pin name on its own", board, _pins(lambda p: p.__setitem__(D4, "D4")), "pinout.pins[2] must be an object", True),
    ("pin with an unknown key", board, _pin(D4, chip_pin="GPIO5"), "pinout.pins[2] has unknown keys", True),
    ("pin without a name", board, _pins(lambda p: p[D4].pop("name")), "pinout.pins[2].name must be a pin name", True),
    ("pin name with a space", board, _pin(D4, name="D 4"), "pinout.pins[2].name must be a pin name", True),
    ("pin name too long", board, _pin(D4, name="D" * 25), "pinout.pins[2].name must be a pin name", True),
    ("two pins alike but for case", board, _pin(D5, name="d4"), "pin name is used twice", False),
    ("pin without functions", board, _pins(lambda p: p[D4].pop("functions")), "'D4'.functions must list 1 to 4 of", True),
    ("functions is a word", board, _pin(D4, functions="digital_io"), "'D4'.functions must list 1 to 4 of", True),
    ("a function nobody defined", board, _pin(D4, functions=["gpio"]), "'D4'.functions must list 1 to 4 of", True),
    ("five functions", board, _pin(D4, functions=["digital_io", "analog_in", "i2c_sda", "pwm_in", "interrupt"]),
     "'D4'.functions must list 1 to 4 of", True),
    ("a function twice", board, _pin(D4, functions=["digital_io", "digital_io"]), "lists a function twice", True),
    ("ground beside a function", board, _pin(GND, functions=["ground", "power_out"]), "ground stands alone on a pin", True),
    ("ground with a voltage", board, _pin(GND, domain="usb"), "a ground pin carries no voltage domain", True),
    ("no ground pin", board, _pins(lambda p: p.pop(GND)), "pinout.pins has no ground pin", True),
    ("a domain nobody declared", board, _pin(D4, domain="logic"), "'D4'.domain must name one of pinout.domains", False),
    ("a domain that is not a name", board, _pin(D4, domain=3), "'D4'.domain must name one of pinout.domains", True),
    ("domains is empty", board, _set("domains", []), "pinout.domains must list 1 to 8 voltage domains", True),
    ("domains is not a list", board, _set("domains", "usb"), "pinout.domains must list 1 to 8 voltage domains", True),
    ("a domain with no voltage", volts, _domain(USB, drop=("nominal_v",)), "needs either nominal_v or min_v with max_v", True),
    ("a domain in both forms", volts, _domain(USB, min_v=4.5, max_v=5.5), "needs either nominal_v or min_v with max_v", True),
    ("a nominal figure and half a range", volts, _domain(USB, max_v=5.5), "needs either nominal_v or min_v with max_v", True),
    ("half a range", volts, _domain(LOGIC, drop=("max_v",)), "needs min_v and max_v, numbers in volts", True),
    ("a range of words", volts, _domain(LOGIC, min_v="3.0"), "needs min_v and max_v, numbers in volts", True),
    ("a range upside down", volts, _domain(LOGIC, min_v=3.6, max_v=3.0), "needs 0 < min_v <= max_v <= 1000 volts", False),
    ("a range from zero", volts, _domain(LOGIC, min_v=0), "needs 0 < min_v <= max_v <= 1000 volts", True),
    ("a range in millivolts", volts, _domain(LOGIC, max_v=3600), "needs 0 < min_v <= max_v <= 1000 volts", True),
    ("a nominal figure of zero", volts, _domain(USB, nominal_v=0), "nominal_v must be a number in volts", True),
    ("a nominal figure below zero", volts, _domain(USB, nominal_v=-5), "nominal_v must be a number in volts", True),
    ("a nominal figure in millivolts", volts, _domain(USB, nominal_v=5000), "nominal_v must be a number in volts", True),
    ("a nominal figure as a word", volts, _domain(USB, nominal_v="5"), "nominal_v must be a number in volts", True),
    ("a nominal figure of true", volts, _domain(USB, nominal_v=True), "nominal_v must be a number in volts", True),
    ("a nominal figure of null", volts, _domain(USB, nominal_v=None), "nominal_v must be a number in volts", True),
    ("a domain with an unknown key", volts, _domain(USB, typical_v=5), "pinout.domains[0] has unknown keys", True),
    ("a domain without a name", volts, _unnamed(USB, _domain(USB, drop=("name",))), "pinout.domains[0].name must be a lower-case name", True),
    ("a domain named in capitals", volts, _unnamed(USB, _domain(USB, name="USB")), "pinout.domains[0].name must be a lower-case name", True),
    ("a domain declared twice", volts, lambda e: e["pinout"]["domains"].append({"name": "usb", "min_v": 4.75, "max_v": 5.25}),
     "domain 'usb' is declared twice", False),
    ("a domain no pad uses", volts, _pin(0, domain="logic"), "'usb' is declared and no pin uses it", False),
    ("a domain that is a name alone", volts, _unnamed(USB, lambda e: e["pinout"]["domains"].__setitem__(USB, "usb")),
     "pinout.domains[0] must be an object", True),
]


class PinoutRules(unittest.TestCase):
    def test_the_fixture_is_valid(self):
        self.assertEqual(check(board(), strict=True), [])
        self.assertFalse(schema_refuses(board()))

    def test_each_rule_fires_alone_and_names_itself(self):
        for label, base, change, message, in_schema in CASES:
            with self.subTest(label):
                e = mutated(change, base)
                errs = check(e)
                self.assertEqual(len(errs), 1, errs)
                self.assertIn(message, errs[0])
                self.assertEqual(schema_refuses(e), in_schema)

    def test_a_domain_is_a_nominal_figure_or_a_range(self):
        """Each form alone is accepted, at both ends of what it may hold."""
        self.assertEqual(check(volts(), strict=True), [])
        self.assertFalse(schema_refuses(volts()))
        for change in (_domain(USB, nominal_v=1000), _domain(USB, nominal_v=0.8),
                       _domain(USB, drop=("nominal_v",), min_v=4.75, max_v=5.25),
                       _domain(LOGIC, min_v=3.3, max_v=3.3),
                       _domain(LOGIC, drop=("min_v", "max_v"), nominal_v=3.3)):
            e = mutated(change, volts)
            self.assertEqual(check(e), [])
            self.assertFalse(schema_refuses(e))

    def test_a_nominal_figure_is_never_written_as_a_range_by_the_rule(self):
        """The two forms stay apart in the record: a reader can tell which one the source gave."""
        e = volts()
        self.assertEqual(set(e["pinout"]["domains"][USB]), {"name", "nominal_v"})
        self.assertEqual(set(e["pinout"]["domains"][LOGIC]), {"name", "min_v", "max_v"})
        self.assertEqual(validate.PINOUT_VOLT_KEYS, ("nominal_v", "min_v", "max_v"))

    def test_a_complete_list_is_a_list_like_any_other(self):
        """`complete` changes what a reader may conclude, never what the list may hold."""
        e = mutated(_set("complete", True), board)
        self.assertEqual(check(e, strict=True), [])
        self.assertFalse(schema_refuses(e))

    def test_a_pin_may_leave_its_voltage_out(self):
        """Absent means the source does not state it. A module's pin may not: its
        record is refused, where the same pin on a board is accepted."""
        self.assertTrue(all("domain" not in p for p in board()["pinout"]["pins"]))
        without = mutated(lambda e: e["module"]["pins"][0].pop("domain"), module)
        self.assertTrue(any(".domain must name one of module.domains" in x for x in check(without)), check(without))
        self.assertFalse(any(".domain must name" in x for x in check(board())))

    def test_a_board_needs_no_power_in_pad(self):
        """One fed through its USB socket alone has none. A module is refused without one."""
        e = mutated(_pins(lambda p: p.pop(0)), board)
        self.assertEqual(check(e), [])
        self.assertFalse(schema_refuses(e))

    def test_the_longest_names_and_the_fullest_list_are_accepted(self):
        e = board()
        four = ["digital_io", "analog_in", "pwm_in", "interrupt"]
        e["pinout"]["pins"] = ([{"name": "GND", "functions": ["ground"]}]
                               + [{"name": f"P{i:03d}" + "x" * 20, "functions": four} for i in range(255)])
        self.assertEqual(check(e), [])
        self.assertFalse(schema_refuses(e))

    def test_the_source_is_swept_by_the_strict_citation_gate(self):
        e = board()
        e["pinout"]["source"]["citation"] = "the pin table"
        self.assertEqual(check(e), [])
        self.assertTrue(any("$.pinout.source" in x and "free text" in x for x in check(e, strict=True)))


class VersionThree(unittest.TestCase):
    def test_an_older_entry_may_not_carry_the_block(self):
        for version in (0, 1, 2):
            with self.subTest(version=version):
                e = dict(board(), schema_version=version)
                self.assertEqual(check(e), [f"['pinout'] need schema_version 3 (ADR-0012); this entry says {version}"])
                self.assertTrue(schema_refuses(e))

    def test_the_block_is_for_boards(self):
        e = dict(board(), namespace="electronic", id="electronic/placeholder-board")
        self.assertEqual(check(e), ["pinout is defined for the boards namespace only (ADR-0012)"])
        self.assertTrue(schema_refuses(e))

    def test_version_3_keeps_every_earlier_rule(self):
        plain = board()
        del plain["pinout"]
        self.assertEqual(check(plain), [], "version 3 does not require the block")
        self.assertFalse(schema_refuses(plain))
        for raised in (dict(module(), schema_version=3),                       # the version 1 block
                       dict(one(), schema_version=3),                          # the version 2 block
                       dict(one(), schema_version=3, pinout=board()["pinout"])):  # both of a board's blocks
            self.assertEqual(check(raised), [])
            self.assertFalse(schema_refuses(raised))
        for e in (mutated(lambda e: e.pop("module"), lambda: dict(module(), schema_version=3)),
                  dict(one(), schema_version=3, namespace="electronic", id="electronic/placeholder-board"),
                  dict(plain, id="boards/" + "a" * 200)):
            self.assertNotEqual(check(e), [])
            self.assertTrue(schema_refuses(e))

    def test_a_malformed_block_is_reported_not_raised(self):
        for bad in (None, [], {"pins": 3}, {"pins": [3, {"name": 4}, {"functions": "ground"}]},
                    {"domains": 3}, {"domains": [3, {"name": []}], "pins": [{"domain": []}]}):
            with self.subTest(bad=bad):
                code, out = run_main(dict(board(), pinout=bad))
                self.assertEqual(code, 1)
                self.assertIn("0/1 entries valid", out)

    def test_no_shape_of_input_raises(self):
        """Replace every node of a full record with every kind of JSON value, and delete it.

        The validator may say anything about the result except by exception. The
        domain here carries every voltage field anyone might write, so the walk
        reaches the domain rules whichever of them a pinout domain allows.
        The base has one domain of each form, so junk reaches both branches of
        the voltage rule.
        """
        base = dict(one(), schema_version=3, pinout=volts()["pinout"])
        junk = [None, True, False, 0, -1, 1.5, "", "x", "usb", [], {}, [1], ["x"], [[]], [{}], {"a": 1},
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
                for version in (3, 2):
                    if path != ("schema_version",):
                        e["schema_version"] = version
                    with self.subTest(path=path, value=value, version=version):
                        self.assertIsInstance(validate.check_entry(e, "boards", strict=True), list)
                        validate.check_references([(Path("a.json"), e), (Path("b.json"), copy.deepcopy(e))])
                        emit_rust.render_part(e) if validate.check_entry(e, "boards") == [] else None
                    runs += 1
        self.assertGreater(runs, 2000)  # guards against a walk that visits nothing


class Agreement(unittest.TestCase):
    """The schema's pinout block, the validator and the module block say the same things."""

    def setUp(self):
        defs = json.loads((ROOT / "schema" / "part.schema.json").read_text("utf-8"))["$defs"]
        self.schema, self.module, self.arduino = defs["pinout"], defs["module"], defs["arduino"]
        self.pin = self.schema["properties"]["pins"]["items"]
        self.domain = self.schema["properties"]["domains"]["items"]

    def test_the_schema_states_the_validator_s_lists_and_bounds(self):
        props = self.schema["properties"]
        self.assertEqual(self.pin["properties"]["functions"]["items"]["enum"], list(validate.PIN_FUNCTIONS))
        self.assertEqual(self.pin["if"]["properties"]["functions"]["contains"]["enum"], list(validate.PASSIVE_FUNCTIONS))
        self.assertEqual(self.pin["properties"]["name"]["pattern"], f"^{validate.PIN_NAME_RE.pattern}$")
        for stated in (self.pin["properties"]["domain"], self.domain["properties"]["name"]):
            self.assertEqual(stated["pattern"], f"^{validate.DOMAIN_NAME_RE.pattern}$")
        functions = self.pin["properties"]["functions"]
        self.assertEqual((props["pins"]["minItems"], props["pins"]["maxItems"]), (1, validate.MAX_PINS))
        self.assertEqual((functions["minItems"], functions["maxItems"]), (1, validate.MAX_PIN_FUNCTIONS))
        self.assertEqual((props["domains"]["minItems"], props["domains"]["maxItems"]), (1, validate.MAX_DOMAINS))

    def test_a_domain_states_its_voltage_in_the_validator_s_fields(self):
        self.assertEqual(set(self.domain["properties"]) - {"name"}, set(validate.PINOUT_VOLT_KEYS))
        self.assertIs(self.domain["additionalProperties"], False)

    def test_a_board_s_pin_is_a_module_s_pin_but_for_the_voltage(self):
        """Two copies of one rule in the schema, held together here. The one
        difference is meant: a module's pin with a function must name a domain
        (`else`), a board's may leave it out."""
        theirs = self.module["properties"]["pins"]["items"]

        def stated(pin):
            rules = copy.deepcopy(pin)
            rules.pop("else", None)
            for prop in rules["properties"].values():
                prop.pop("description", None)
            return rules

        self.assertEqual(stated(self.pin), stated(theirs))
        self.assertEqual(theirs["else"], {"required": ["domain"]})
        self.assertNotIn("else", self.pin)

    def test_the_source_is_shaped_like_every_other_block_s(self):
        def shape(source):
            return (source["required"], sorted(source["properties"]), source["additionalProperties"],
                    source["properties"]["citation"])
        self.assertEqual(shape(self.schema["properties"]["source"]), shape(self.arduino["properties"]["source"]))

    def test_rust_carries_the_block_as_canonical_json(self):
        rendered = emit_rust.render_part(board())
        canonical = json.dumps(board()["pinout"], sort_keys=True, separators=(",", ":"))
        self.assertIn(f"pinout_json: Some({emit_rust.rust_str(canonical)}),", rendered)
        self.assertIn("pinout_json: None,", emit_rust.render_part(module()))
        self.assertIn("pub pinout_json: Option<&'static str>,", emit_rust.PART_STRUCT)

    def test_typescript_names_every_field(self):
        header = emit_ts.HEADER.replace("{{", "{").replace("}}", "}")
        self.assertIn("pinout?: PartPinout;", header)
        for name, stated in (("PartPinout", self.schema), ("PinoutPin", self.pin), ("PinoutDomain", self.domain)):
            body = re.search(r"interface %s \{\n(.*?)\n\}" % name, header, re.S).group(1)
            fields = re.findall(r"^  (\w+)(\??):", body, re.M)
            self.assertEqual({f for f, _ in fields}, set(stated["properties"]))
            self.assertEqual({f for f, optional in fields if not optional}, set(stated["required"]))


if __name__ == "__main__":
    unittest.main()
