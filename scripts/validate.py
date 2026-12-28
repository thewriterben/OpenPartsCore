#!/usr/bin/env python3
"""Validate all entries in data/ against the structural rules of schema versions 0 to 3.

The structural rules are stdlib only: required fields, id/namespace agreement,
citation presence, and the unit-suffix convention for length. The JSON Schema in
schema/ remains the authoritative definition for tooling that can consume it.

Schema versions (ADR-0010, ADR-0011, ADR-0012): an entry says which version it is written to and is
judged by that version's rules alone. Version 1 is version 0 plus the module
record: a part-level `part_kind` with a `module` block, the feature kind
`mounting_hole`, and a bounded id. Version 2 is version 1 plus the `arduino`
block of a `boards` record: the board's Arduino ids. Version 3 is version 2
plus the `pinout` block of a `boards` record: the pads a project can wire to.
An entry may carry nothing a later version added, and a version this file does not know is refused rather than
guessed at.

Namespace schemas (ADR-0007): when schema/<namespace>.schema.json exists, every
entry's `attributes` is validated against it with the jsonschema package. Only
`material` has one so far. Its absence is an error, not a skip, so CI cannot
pass by not looking.

Citation gate (OpenKnowledgeCore ADR-0001): SiYuan is a projection, never a
source. In every run, any string anywhere in an entry that references SiYuan is
an error. With --strict, every `source` citation must also use one of the
accepted forms. Free-text citations (the `boards` entries) pass by default.
"""
import argparse, datetime, json, math, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAMESPACES = {"boards", "electronic", "mechanical", "material"}
ID_RE = re.compile(r"^(boards|electronic|mechanical|material)/[a-z0-9][a-z0-9._-]*$")
SCHEMA_VERSIONS = (0, 1, 2, 3)
TOP_LEVEL_KEYS = {"schema_version", "id", "namespace", "name", "description",
                  "source", "attributes", "envelope_mm", "features", "links"}
# What version 1 adds at the top level (ADR-0010). A version 0 entry carrying
# either is refused: an old reader would drop the key and take a module for a
# bare part.
V1_TOP_LEVEL_KEYS = {"part_kind", "module"}
# What version 2 adds at the top level (ADR-0011), refused below it likewise.
V2_TOP_LEVEL_KEYS = {"arduino"}
# What version 3 adds at the top level (ADR-0012), refused below it likewise.
V3_TOP_LEVEL_KEYS = {"pinout"}
# Version 1 ids are bounded, and bounded the way OpenBuildCore's project schema
# version 1 bounds a part reference (its V1_PATTERNS["part_id"]), so every
# version 1 record can be named from a version 1 project. A copy, held by hand:
# the two repositories share no code.
V1_ID_RE = re.compile(r"(?:boards|electronic|mechanical|material)/[a-z0-9][a-z0-9._-]{0,63}")

# --- the module record (ADR-0010, contract C2) ---------------------------------
# One value. The field says "this record is a module" and nothing about records
# that lack it: absent means not stated, never "a bare chip".
PART_KINDS = ("module",)
CHIP_ID_RE = re.compile(r"electronic/[a-z0-9][a-z0-9._-]{0,63}")
# A project wires a module by "<ref>.<pin name>". This is the pin half of
# OpenBuildCore's V1_PATTERNS["endpoint"], so a name valid here is one a
# version 1 project can write. Also a copy held by hand.
PIN_NAME_RE = re.compile(r"[A-Za-z0-9+][A-Za-z0-9_+-]{0,23}")
DOMAIN_NAME_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
# What a pin is for, seen from the module: uart_tx is the pin the module sends on.
PIN_FUNCTIONS = (
    "power_in", "power_out", "ground",
    "i2c_sda", "i2c_scl",
    "spi_sck", "spi_mosi", "spi_miso", "spi_cs",
    "uart_tx", "uart_rx",
    "onewire_data",
    "i2s_bclk", "i2s_ws", "i2s_din", "i2s_dout",
    "analog_in", "analog_out",
    "digital_in", "digital_out", "digital_io",
    "pwm_in", "interrupt", "reset", "enable", "address_select",
    "no_connect",
)
# Functions that stand alone on a pin and carry no voltage domain.
PASSIVE_FUNCTIONS = ("ground", "no_connect")
# A bound that catches a value in the wrong unit (millivolts). It is not a
# safety limit and comes from no standard.
MAX_DOMAIN_V = 1000
MAX_CHIPS, MAX_DOMAINS, MAX_PINS, MAX_PIN_FUNCTIONS, MAX_I2C_ADDRESSES = 8, 8, 256, 4, 16
# --- the arduino block (ADR-0011) ----------------------------------------------
# What `arduino-cli --fqbn` takes, without board options: vendor:architecture:board.
# The three pieces and the version are copies, held by hand, of what the build
# planner in Accelerapp accepts (firmware/build_plan.py: _CORE_NAME, _BOARD_NAME,
# _VERSION), so an id recorded here is one the planner can be given.
ARDUINO_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,31}:[a-z0-9][a-z0-9_-]{0,31}:[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
CORE_VERSION_RE = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}")
# One line with no space around it. The space is written out: a class such as
# "whitespace" holds different characters in Python and in JavaScript, and the
# schema carries this same pattern.
LINE_RE = re.compile(r"[^ \x00-\x1f\x7f](?:[^\x00-\x1f\x7f]{0,198}[^ \x00-\x1f\x7f])?")
MAX_ARDUINO_BOARDS = 16

TODO_SOURCE_RE = re.compile(r"TODO\(source\)(: \S[^\r\n]*)?")
# The largest integer every consumer reads the same: past it a JavaScript
# reader rounds and a Rust f64 does too.
MAX_SAFE_INT = 2 ** 53
# Deeper than any record needs (the deepest today is 7), and far below the depth
# at which the recursive walks in this file would run out of stack.
MAX_DEPTH = 32
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# --- SiYuan rejection and strict citation forms -----------------------------
# Vendored from OpenKnowledgeCore okc/validate.py (ADR-0001), stdlib only. Keep
# the patterns in step with that file; this one is self-contained on purpose so
# CI here needs nothing from another repository.

SIYUAN_REJECTIONS = [
    ("siyuan URL", re.compile(r"siyuan://", re.IGNORECASE)),
    ("SiYuan block id", re.compile(r"\b\d{14}-[a-z0-9]{7}\b")),
    ("SiYuan kernel address", re.compile(r"(localhost|127\.0\.0\.1|\[::1\]):6806\b")),
    ("SiYuan .sy file path", re.compile(r"(^|[\\/ ])[^\s\\/]+\.sy(\b|$)")),
]

# Accepted citation forms, enforced only under --strict.
CITATION_FORMS = {
    "vault": re.compile(r"^vault:sha256:[0-9a-f]{64}(#page=\d+)?$"),
    "repo": re.compile(r"^repo:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{7,40}:[^\s:][^\s]*$"),
    "ledger": re.compile(r"^ledger:[a-z0-9_-]+:[A-Za-z0-9_.-]+$"),
    "doi": re.compile(r"^doi:10\.\d{4,9}/\S+$"),
    "arxiv": re.compile(r"^arxiv:\d{4}\.\d{4,5}(v\d+)?$"),
    "standard": re.compile(r"^standard:[A-Z][A-Z0-9/ -]*? [0-9][0-9.-]*:(19|20)\d{2}$"),
}


def siyuan_reference(text: str):
    """Label of the first SiYuan pattern found in text, or None."""
    for label, pattern in SIYUAN_REJECTIONS:
        if pattern.search(text):
            return label
    return None


def iter_strings(obj, crumb="$"):
    """Yield (json_path, string) for every string value and key in a document."""
    if isinstance(obj, str):
        yield crumb, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from iter_strings(k, f"{crumb}.<key {k!r}>")
            yield from iter_strings(v, f"{crumb}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_strings(v, f"{crumb}[{i}]")


def iter_citations(obj, crumb="$"):
    """Yield (json_path, citation) for every `source` key: a bare string, or the
    `citation` of a {citation, retrieved} object, at any depth."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{crumb}.{k}"
            if k == "source":
                cit = v.get("citation") if isinstance(v, dict) else v
                if isinstance(cit, str):
                    yield (path + ".citation" if isinstance(v, dict) else path), cit
            yield from iter_citations(v, path)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_citations(v, f"{crumb}[{i}]")


def iter_sources(obj, crumb="$"):
    """Yield (json_path, value) for every `source` key, at any depth."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{crumb}.{k}"
            if k == "source":
                yield path, v
            yield from iter_sources(v, path)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from iter_sources(v, f"{crumb}[{i}]")


def _is_date(v) -> bool:
    if not isinstance(v, str) or not DATE_RE.fullmatch(v):
        return False
    try:
        datetime.date.fromisoformat(v)
    except ValueError:
        return False
    return True


# features.items[].source and .access.source say where in the model cited by
# features.source a position or a direction came from ("step:J1", "inferred
# from the STEP geometry ..."). They are locators inside that citation, not
# citations of their own, so --strict does not ask them for a citation form.
# The SiYuan rule still applies to them, as to every string (ADR-0008).
FEATURE_LOCATOR = re.compile(r"^\$\.features\.items\[\d+\](\.access)?\.source$")


def check_citations(e, strict: bool) -> list[str]:
    errs = []
    for crumb, text in iter_strings(e):
        label = siyuan_reference(text)
        if label:
            errs.append(f"{crumb} references SiYuan ({label}): a projection is never a source (ADR-0001)")
    # A source is a string or an object wherever it sits, its citation a string
    # and its `retrieved` a real date. iter_citations skips a citation that is
    # not a string, so without this a list there passed even --strict.
    for crumb, src in iter_sources(e):
        if isinstance(src, dict):
            if "citation" in src and not isinstance(src["citation"], str):
                errs.append(f"{crumb}.citation must be a string")
            if "retrieved" in src and not _is_date(src["retrieved"]):
                errs.append(f"{crumb}.retrieved must be a date, YYYY-MM-DD")
        elif not isinstance(src, str):
            errs.append(f"{crumb} must be a string or an object")
    if strict:
        for crumb, cit in iter_citations(e):
            if FEATURE_LOCATOR.match(crumb):
                continue
            # Matched whole, as module.datasheet is: a leading space or a final
            # line break is not part of a citation.
            if not any(f.fullmatch(cit) for f in CITATION_FORMS.values()):
                errs.append(f"{crumb} is free text; --strict requires one of: {', '.join(CITATION_FORMS)}")
    return errs


def check_envelope(env) -> list[str]:
    """envelope_mm is optional; when present it is complete, positive and cited.

    It carries its own source (ADR-0006): the entry-level citation names where
    the identity came from, which for every ingested board is a registry that
    holds no dimensions. A number with no source of its own is a number that
    inherited a citation it is not covered by.
    """
    if env is None:
        return []
    errs = []
    if not isinstance(env, dict):
        return ["envelope_mm must be an object"]
    for axis in ("x", "y", "z"):
        v = env.get(axis)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            errs.append(f"envelope_mm.{axis} missing or not a number — absent means unknown, never zero")
        elif v <= 0:
            errs.append(f"envelope_mm.{axis} must be positive")
    tol = env.get("tolerance_mm")
    if tol is not None and (not isinstance(tol, (int, float)) or isinstance(tol, bool) or tol <= 0):
        errs.append("envelope_mm.tolerance_mm must be a positive number when present")
    source = env.get("source")
    citation = source.get("citation") if isinstance(source, dict) else None
    if not isinstance(citation, str) or not citation.strip():
        errs.append("envelope_mm has no citation of its own — the entry-level source does not cover it")
    extra = set(env) - {"x", "y", "z", "tolerance_mm", "source"}
    if extra:
        errs.append(f"envelope_mm has unknown keys {sorted(extra)}")
    return errs


# --- namespace schemas (ADR-0007) ---------------------------------------------

_SCHEMAS: dict[str, dict | None] = {}


def namespace_schema(namespace: str):
    """schema/<namespace>.schema.json parsed, or None when the namespace has no schema."""
    if namespace not in _SCHEMAS:
        path = ROOT / "schema" / f"{namespace}.schema.json"
        _SCHEMAS[namespace] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    return _SCHEMAS[namespace]


def check_attributes(e) -> list[str]:
    """Validate `attributes` against the namespace schema, when there is one."""
    schema = namespace_schema(e["namespace"])
    if schema is None:
        return []
    try:
        import jsonschema
    except ImportError:
        return [f"schema/{e['namespace']}.schema.json exists but the jsonschema package is not installed "
                "(pip install jsonschema)"]
    validator = jsonschema.Draft202012Validator(schema)
    errs = []
    for err in sorted(validator.iter_errors(e.get("attributes", {})), key=lambda x: x.json_path):
        where = "attributes" + err.json_path[1:]
        errs.append(f"{where}: {err.message}")
    return errs


FEATURE_KINDS_V0 = ("board", "connector", "switch", "card_slot", "antenna", "optic", "component")
# Version 1 adds the hole a screw goes through (ADR-0010; ADR-0006 named "a
# mounting-hole pattern" as the next fact to need a source of its own). It is
# a cylinder_mm item like any other, read from the model features.source cites.
FEATURE_KINDS_V1 = FEATURE_KINDS_V0 + ("mounting_hole",)
# Kinds something has to reach: a plug, a card, a finger, a lens's view.
ACCESS_KINDS = {"connector", "switch", "card_slot", "antenna", "optic"}
AXES = {"+x", "-x", "+y", "-y", "+z", "-z"}
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _vec3(v) -> bool:
    return isinstance(v, list) and len(v) == 3 and all(_num(c) for c in v)


def check_features(feat, kinds=FEATURE_KINDS_V0) -> list[str]:
    """features is optional; when present it is sourced, revisioned and complete (ADR-0008).

    The rules that matter are the ones a consumer cannot recover from later:
    which revision and which model file the positions came from, what the
    items do not cover, and - for anything a plug or finger must reach -
    whether the free volume is known. Unknown is allowed and spelled null;
    missing is not, because missing reads as "nothing to reach".
    """
    if feat is None:
        return []
    if not isinstance(feat, dict):
        return ["features must be an object"]
    errs = []
    extra = set(feat) - {"source", "frame", "not_modelled", "items"}
    if extra:
        errs.append(f"features has unknown keys {sorted(extra)}")
    src = feat.get("source")
    if not isinstance(src, dict):
        errs.append("features.source missing - features carry their own source (ADR-0008)")
    else:
        if not str(src.get("citation", "")).strip():
            errs.append("features.source has no citation")
        if not SHA256_RE.fullmatch(str(src.get("model_sha256", ""))):
            errs.append("features.source.model_sha256 must be the 64-hex sha256 of the model the positions came from")
        if not str(src.get("revision", "")).strip():
            errs.append("features.source.revision missing - positions belong to one hardware revision")
        extra = set(src) - {"citation", "model_sha256", "revision", "url", "retrieved", "note"}
        if extra:
            errs.append(f"features.source has unknown keys {sorted(extra)}")
    if not str(feat.get("frame", "")).strip():
        errs.append("features.frame missing - coordinates without a stated origin and axes mean nothing")
    nm = feat.get("not_modelled")
    if not isinstance(nm, list) or not all(isinstance(s, str) and s.strip() for s in nm):
        errs.append("features.not_modelled must be a list of non-empty strings (empty list if the items are complete)")
    items = feat.get("items")
    if not isinstance(items, list) or not items:
        errs.append("features.items must be a non-empty list")
        return errs
    seen: set[str] = set()
    for i, it in enumerate(items):
        errs.extend(_check_item(i, it, seen, kinds))
    return errs


def _check_item(i: int, it, seen: set[str], kinds=FEATURE_KINDS_V0) -> list[str]:
    if not isinstance(it, dict):
        return [f"features.items[{i}] must be an object"]
    errs = []
    fid = it.get("id")
    where = f"features.items[{i}]" + (f" '{fid}'" if isinstance(fid, str) else "")
    if not isinstance(fid, str) or not fid.strip():
        errs.append(f"{where}: id missing")
    elif fid in seen:
        errs.append(f"{where}: duplicate id")
    else:
        seen.add(fid)
    kind = it.get("kind")
    if not isinstance(kind, str):
        kind = None  # a list or an object here is refused below, not looked up
    if kind in FEATURE_KINDS_V1 and kind not in kinds:
        errs.append(f"{where}: kind '{kind}' needs schema_version 1 (ADR-0010)")
    elif kind not in kinds:
        errs.append(f"{where}: kind must be one of {sorted(kinds)}")
    if not str(it.get("source", "")).strip():
        errs.append(f"{where}: no source - say which STEP solid or which measurement")
    extra = set(it) - {"id", "kind", "box_mm", "cylinder_mm", "source", "access"}
    if extra:
        errs.append(f"{where}: unknown keys {sorted(extra)}")

    has_box, has_cyl = "box_mm" in it, "cylinder_mm" in it
    if has_box == has_cyl:
        errs.append(f"{where}: exactly one of box_mm or cylinder_mm")
    if has_box:
        box = it["box_mm"]
        if not isinstance(box, dict) or not _vec3(box.get("min_mm")) or not _vec3(box.get("max_mm")):
            errs.append(f"{where}: box_mm needs min_mm and max_mm, three numbers each")
        elif any(box["min_mm"][k] >= box["max_mm"][k] for k in range(3)):
            errs.append(f"{where}: box_mm min_mm must be below max_mm on every axis")
        elif set(box) - {"min_mm", "max_mm"}:
            errs.append(f"{where}: box_mm has unknown keys")
    if has_cyl:
        cyl = it["cylinder_mm"]
        ok = (isinstance(cyl, dict) and isinstance(cyl.get("axis"), str) and cyl["axis"] in AXES
              and _vec3(cyl.get("base_mm"))
              and _num(cyl.get("length_mm")) and cyl["length_mm"] > 0
              and _num(cyl.get("diameter_mm")) and cyl["diameter_mm"] > 0
              and not set(cyl) - {"axis", "base_mm", "length_mm", "diameter_mm"})
        if not ok:
            errs.append(f"{where}: cylinder_mm needs axis (±x/±y/±z), base_mm, positive length_mm and diameter_mm, nothing else")

    if kind == "mounting_hole" and not has_cyl:
        errs.append(f"{where}: a mounting_hole is a cylinder_mm - its axis is the screw's, its diameter the hole's")

    acc = it.get("access")
    if kind in ACCESS_KINDS and acc is None:
        errs.append(f"{where}: a {kind} must declare access (direction/depth_mm may be null = unknown, but not absent)")
    if acc is not None:
        if not isinstance(acc, dict):
            errs.append(f"{where}: access must be an object")
        else:
            if "direction" not in acc or (acc["direction"] is not None
                                          and not (isinstance(acc["direction"], str) and acc["direction"] in AXES)):
                errs.append(f"{where}: access.direction must be ±x/±y/±z or null")
            d = acc.get("depth_mm", "missing")
            if d == "missing" or (d is not None and (not _num(d) or d <= 0)):
                errs.append(f"{where}: access.depth_mm must be a positive number or null")
            sec = acc.get("section_mm")
            if sec is not None and not (isinstance(sec, list) and len(sec) == 2 and all(_num(s) and s > 0 for s in sec)):
                errs.append(f"{where}: access.section_mm must be two positive numbers when present")
            if not str(acc.get("source", "")).strip():
                errs.append(f"{where}: access has no source")
            if set(acc) - {"direction", "depth_mm", "section_mm", "source"}:
                errs.append(f"{where}: access has unknown keys")
    return errs


# --- the module block (ADR-0010) -----------------------------------------------

def is_citation(text) -> bool:
    """True when the whole string is one of the recognised citation forms."""
    return isinstance(text, str) and any(f.fullmatch(text) for f in CITATION_FORMS.values())


def _closed(obj, allowed, where) -> list[str]:
    extra = set(obj) - set(allowed)
    return [f"{where} has unknown keys {sorted(extra)}"] if extra else []


def _sized_list(v, lo, hi) -> bool:
    return isinstance(v, list) and lo <= len(v) <= hi


def check_own_source(block, where) -> list[str]:
    """The source a block carries for itself (ADR-0006): the entry-level one does not cover it."""
    src = block["source"]
    if not isinstance(src, dict):
        return [f"{where}.source must be an object"]
    errs = []
    if not isinstance(src.get("citation"), str) or not src["citation"].strip():
        errs.append(f"{where} has no citation of its own - the entry-level source does not cover it")
    errs.extend(_closed(src, ("citation", "url", "retrieved", "note"), f"{where}.source"))
    for k in ("url", "retrieved", "note"):
        if k in src and not isinstance(src[k], str):
            errs.append(f"{where}.source.{k} must be a string")
    return errs


# --- a pin list: voltage domains and pins (ADR-0010, ADR-0012) -----------------
# One statement of the rules a `module` block and a `pinout` block share. What
# differs between the two arrives as an argument, so neither block's rules can
# drift from the other's without a call site saying so.

MODULE_VOLT_KEYS = ("min_v", "max_v")


def check_module_volts(d, where) -> list[str]:
    """The voltage of one module domain: the range its pins work at."""
    lo, hi = d.get("min_v"), d.get("max_v")
    if not _num(lo) or not _num(hi):
        return [f"{where} needs min_v and max_v, numbers in volts"]
    if not (0 < lo <= hi <= MAX_DOMAIN_V):
        return [f"{where}: needs 0 < min_v <= max_v <= {MAX_DOMAIN_V} volts"]
    return []


def check_domains(block, prefix, volt_keys, volts) -> tuple[list[str], dict[str, bool]]:
    """The `domains` list of a block. Returns the errors, and each well-named
    domain with False: check_pins sets it to True when a pin uses it.

    `volt_keys` are the fields that state a domain's voltage and `volts(d,
    where)` judges them: a module's domain and a board's say different things.
    """
    errs: list[str] = []
    domains: dict[str, bool] = {}  # name -> used by a pin
    if "domains" not in block:
        return errs, domains
    doms = block["domains"]
    if not _sized_list(doms, 1, MAX_DOMAINS):
        errs.append(f"{prefix}.domains must list 1 to {MAX_DOMAINS} voltage domains")
        return errs, domains
    for i, d in enumerate(doms):
        where = f"{prefix}.domains[{i}]"
        if not isinstance(d, dict):
            errs.append(f"{where} must be an object")
            continue
        errs.extend(_closed(d, ("name",) + tuple(volt_keys), where))
        name = d.get("name")
        if not isinstance(name, str) or not DOMAIN_NAME_RE.fullmatch(name):
            errs.append(f"{where}.name must be a lower-case name of up to 32 characters")
        elif name in domains:
            errs.append(f"{where}: domain '{name}' is declared twice")
        else:
            domains[name] = False
        errs.extend(volts(d, where))
    return errs, domains


def check_pins(block, prefix, domains, need, domain_required) -> tuple[list[str], set[str]]:
    """The `pins` list of a block. Returns the errors and every function a pin carries.

    `need` are the functions at least one pin must carry. With `domain_required`
    a pin with a function names a domain; without it a pin may leave the domain
    out, which says its voltage is not stated. `domains` is check_domains'
    second result and is marked here.
    """
    errs: list[str] = []
    functions_seen: set[str] = set()
    if "pins" not in block:
        return errs, functions_seen
    pins = block["pins"]
    if not _sized_list(pins, 1, MAX_PINS):
        errs.append(f"{prefix}.pins must list 1 to {MAX_PINS} pins")
        return errs, functions_seen
    names: set[str] = set()
    for i, pin in enumerate(pins):
        where = f"{prefix}.pins[{i}]"
        if not isinstance(pin, dict):
            errs.append(f"{where} must be an object")
            continue
        errs.extend(_closed(pin, ("name", "functions", "domain"), where))
        name = pin.get("name")
        if not isinstance(name, str) or not PIN_NAME_RE.fullmatch(name):
            errs.append(f"{where}.name must be a pin name a project can wire to "
                        "(letters, digits, _ + -, up to 24 characters)")
        else:
            where = f"{where} '{name}'"
            # Compared without case: 'SDA' and 'sda' on one part is a wiring
            # mistake waiting for a reader.
            if name.lower() in names:
                errs.append(f"{where}: pin name is used twice (names are compared without case)")
            names.add(name.lower())
        funcs = pin.get("functions")
        if (not _sized_list(funcs, 1, MAX_PIN_FUNCTIONS)
                or not all(isinstance(f, str) and f in PIN_FUNCTIONS for f in funcs)):
            errs.append(f"{where}.functions must list 1 to {MAX_PIN_FUNCTIONS} of: {', '.join(PIN_FUNCTIONS)}")
            continue
        if len(set(funcs)) != len(funcs):
            errs.append(f"{where}.functions lists a function twice")
        functions_seen.update(funcs)
        passive = [f for f in funcs if f in PASSIVE_FUNCTIONS]
        if passive and len(funcs) > 1:
            errs.append(f"{where}: {passive[0]} stands alone on a pin")
        dom = pin.get("domain")
        if passive:
            if "domain" in pin:
                errs.append(f"{where}: a {passive[0]} pin carries no voltage domain")
        elif "domain" not in pin and not domain_required:
            pass  # not stated: a later reader checks the name and the function, not the voltage
        elif not isinstance(dom, str) or dom not in domains:
            errs.append(f"{where}.domain must name one of {prefix}.domains"
                        + (" - a pin with a function has a voltage" if domain_required else
                           " - leave it out when the source does not state the pin's voltage"))
        else:
            domains[dom] = True
    for function in need:
        if function not in functions_seen:
            errs.append(f"{prefix}.pins has no {function} pin")
    for name, used in domains.items():
        if not used:
            errs.append(f"{prefix}.domains: '{name}' is declared and no pin uses it")
    return errs, functions_seen


def check_module(mod) -> list[str]:
    """The `module` block of a version 1 record whose part_kind is "module".

    Contract C2's electrical half: pins with function and voltage domain, bus
    addresses, the supply range, the chip the module carries, and a datasheet
    citation or a TODO(source) marker. The supply range is not a field: it is
    the domain of the power_in pin, so there is no second number to disagree
    with the pin table. The physical half (envelope, outline, connectors,
    mounting holes) is envelope_mm and features, which already carry their own
    sources.
    """
    if not isinstance(mod, dict):
        return ["module must be an object"]
    errs = _closed(mod, ("source", "datasheet", "chips", "domains", "pins", "i2c"), "module")
    for field in ("source", "datasheet", "chips", "domains", "pins"):
        if field not in mod:
            errs.append(f"module.{field} is missing")

    # Its own source (ADR-0006): the pin table never comes from the document
    # the entry-level citation names.
    if "source" in mod:
        errs.extend(check_own_source(mod, "module"))

    # Checked on every run, strict or not: this is the one place a marker is
    # allowed to stand in for a citation, so its two shapes are the whole rule.
    if "datasheet" in mod:
        ds = mod["datasheet"]
        if not (is_citation(ds) or (isinstance(ds, str) and TODO_SOURCE_RE.fullmatch(ds))):
            errs.append("module.datasheet must be a citation "
                        f"({', '.join(CITATION_FORMS)}) or 'TODO(source)' / 'TODO(source): <what is missing>'")

    if "chips" in mod:
        chips = mod["chips"]
        if not _sized_list(chips, 1, MAX_CHIPS):
            errs.append(f"module.chips must list 1 to {MAX_CHIPS} part ids - a board with no chip is not a module in version 1")
        else:
            for i, c in enumerate(chips):
                if not isinstance(c, str) or not CHIP_ID_RE.fullmatch(c):
                    errs.append(f"module.chips[{i}] must be an 'electronic/<slug>' id")
            if len({c for c in chips if isinstance(c, str)}) != len(chips):
                errs.append("module.chips lists a chip twice")

    found, domains = check_domains(mod, "module", MODULE_VOLT_KEYS, check_module_volts)
    errs.extend(found)
    found, functions_seen = check_pins(mod, "module", domains, need=("power_in", "ground"), domain_required=True)
    errs.extend(found)

    if "i2c" in mod:
        i2c = mod["i2c"]
        if not isinstance(i2c, dict):
            errs.append("module.i2c must be an object")
        else:
            errs.extend(_closed(i2c, ("addresses_7bit", "default_7bit"), "module.i2c"))
            addrs = i2c.get("addresses_7bit")
            ok = (_sized_list(addrs, 1, MAX_I2C_ADDRESSES)
                  and all(type(a) is int and 0 <= a <= 127 for a in addrs)
                  and len(set(addrs)) == len(addrs))
            if not ok:
                errs.append(f"module.i2c.addresses_7bit must list 1 to {MAX_I2C_ADDRESSES} distinct integers, 0 to 127")
            if "default_7bit" in i2c:
                dflt = i2c["default_7bit"]
                if type(dflt) is not int or not ok or dflt not in addrs:
                    errs.append("module.i2c.default_7bit must be one of addresses_7bit")
            if "pins" in mod and not {"i2c_sda", "i2c_scl"} <= functions_seen:
                errs.append("module.i2c gives addresses but the pins have no i2c_sda and i2c_scl")
    return errs


# --- reading a file ------------------------------------------------------------

def check_arduino(block) -> list[str]:
    """The `arduino` block of a version 2 board record (ADR-0011).

    The ids one Arduino core's board list gives this very board. More than one
    means the board is sold in variants the record does not tell apart, so each
    then says what sets it apart, and none is marked as the usual one: whoever
    reads the list has to ask which board is on the bench.
    """
    if not isinstance(block, dict):
        return ["arduino must be an object"]
    errs = _closed(block, ("source", "core_version", "boards"), "arduino")
    for field in ("source", "core_version", "boards"):
        if field not in block:
            errs.append(f"arduino.{field} is missing")
    if "source" in block:
        errs.extend(check_own_source(block, "arduino"))
    if "core_version" in block:
        v = block["core_version"]
        if not isinstance(v, str) or not CORE_VERSION_RE.fullmatch(v):
            errs.append("arduino.core_version must be a version string of two to four numbers, like \"4.0.0\"")
    if "boards" not in block:
        return errs
    boards = block["boards"]
    if not _sized_list(boards, 1, MAX_ARDUINO_BOARDS):
        errs.append(f"arduino.boards must be a list of 1 to {MAX_ARDUINO_BOARDS} - "
                    "leave the arduino block out when no id is known")
        return errs
    ids, differences = [], []
    for i, b in enumerate(boards):
        where = f"arduino.boards[{i}]"
        if not isinstance(b, dict):
            errs.append(f"{where} must be an object")
            continue
        errs.extend(_closed(b, ("id", "name", "told_apart_by"), where))
        if isinstance(b.get("id"), str) and ARDUINO_ID_RE.fullmatch(b["id"]):
            ids.append(b["id"])
        else:
            errs.append(f"{where}.id must be vendor:architecture:board, without board options")
        if not isinstance(b.get("name"), str) or not LINE_RE.fullmatch(b["name"]):
            errs.append(f"{where}.name must be the board list's own name for it, one line of up to 200 characters")
        if "told_apart_by" in b:
            if len(boards) == 1:
                errs.append(f"{where}.told_apart_by has nothing to tell apart - the record lists one id")
            if isinstance(b["told_apart_by"], str) and LINE_RE.fullmatch(b["told_apart_by"]):
                differences.append(b["told_apart_by"])
            else:
                errs.append(f"{where}.told_apart_by must be one line of up to 200 characters")
        elif len(boards) > 1:
            errs.append(f"{where}.told_apart_by is missing - a record with more than one id "
                        "says what tells each apart")
    if len(set(ids)) != len(ids):
        errs.append("arduino.boards lists an id twice")
    if len({i.rsplit(":", 1)[0] for i in ids}) > 1:
        errs.append("arduino.boards names more than one core - the block has one source and one core_version")
    if len(set(differences)) != len(differences):
        errs.append("arduino.boards gives two ids the same told_apart_by, which tells nothing apart")
    return errs


# --- the pinout block (ADR-0012) -----------------------------------------------
# A board's domain states its voltage in exactly one of two forms, whichever the
# source gives: `nominal_v`, one figure (a page that says "5 V"), or `min_v`
# with `max_v`, a range. Which form fits is the record author's call from the
# source; equal ends are accepted, since a source may state them.
PINOUT_VOLT_KEYS = ("nominal_v", "min_v", "max_v")


def check_pinout_volts(d, where) -> list[str]:
    """The voltage of one pinout domain: what the board's own source says the pad carries."""
    has_nominal = "nominal_v" in d
    has_range = "min_v" in d or "max_v" in d
    if has_nominal == has_range:
        return [f"{where} needs either nominal_v or min_v with max_v, and not both"]
    if has_range:
        return check_module_volts(d, where)
    v = d["nominal_v"]
    if not _num(v) or not (0 < v <= MAX_DOMAIN_V):
        return [f"{where}: nominal_v must be a number in volts, 0 < nominal_v <= {MAX_DOMAIN_V}"]
    return []


def check_pinout(block) -> list[str]:
    """The `pinout` block of a version 3 board record (ADR-0012).

    The pads of a board a project can wire to: for each its name, what it is
    for, and its voltage where the source states one. `complete` says whether
    the list names every such pad. It decides what a name the list lacks means
    to a reader: on a complete list, a pad the board does not have; on any
    other, a pad nobody has recorded, which is not checked and never refused
    for being absent. A name that differs from a listed one only in case is
    no such pad, since names are unique without regard to case, and a reader
    may refuse it.
    """
    if not isinstance(block, dict):
        return ["pinout must be an object"]
    errs = _closed(block, ("source", "complete", "domains", "pins"), "pinout")
    for field in ("source", "complete", "pins"):
        if field not in block:
            errs.append(f"pinout.{field} is missing")
    if "source" in block:
        errs.extend(check_own_source(block, "pinout"))
    # `type(...) is bool`: 1 and "true" are not answers to a yes-or-no question.
    if "complete" in block and type(block["complete"]) is not bool:
        errs.append("pinout.complete must be true or false: does the list name every pad a project can wire to")
    found, domains = check_domains(block, "pinout", PINOUT_VOLT_KEYS, check_pinout_volts)
    errs.extend(found)
    # A board is not required to have a power_in pad (one fed through its USB
    # socket alone has none), and a pad's voltage is recorded only where the
    # source states it.
    found, _ = check_pins(block, "pinout", domains, need=("ground",), domain_required=False)
    errs.extend(found)
    return errs


class _Refused(ValueError):
    """A JSON text this registry does not accept, though a parser would."""


def _no_duplicate_keys(pairs):
    seen = {}
    for k, v in pairs:
        if k in seen:
            # Two readers disagree about which one wins. Python keeps the last,
            # others keep the first; an entry must mean one thing to all of them.
            raise _Refused(f"key '{k}' appears twice in one object")
        seen[k] = v
    return seen


def _no_constant(name):
    raise _Refused(f"{name} is not a number this registry accepts")


def _finite_float(text):
    v = float(text)
    if not math.isfinite(v):
        raise _Refused(f"number {text[:24]} overflows")
    return v


def _safe_int(text):
    v = int(text)
    if abs(v) > MAX_SAFE_INT:
        raise _Refused(f"integer {text[:24]} is beyond 2^53 - not every reader holds it exactly")
    return v


def _refuse_shape(e):
    """What a parser reads and a later step cannot hold.

    Walked with a stack, not by recursion: bounding the depth here is what lets
    every recursive walk after it run. A string with half of a surrogate pair
    (one escaped d800 with no partner) is legal JSON and cannot be printed or written as
    UTF-8. The key __proto__ is a field here and the prototype in a JavaScript
    object literal, so the TypeScript binding would drop it without a word.
    """
    stack = [(e, 1)]
    while stack:
        obj, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise _Refused(f"nested too deeply: more than {MAX_DEPTH} levels")
        if isinstance(obj, str):
            try:
                obj.encode("utf-8")
            except UnicodeEncodeError:
                raise _Refused(f"string {ascii(obj[:24])} holds half of a surrogate pair "
                               "and cannot be written as UTF-8") from None
        elif isinstance(obj, dict):
            for k, v in obj.items():
                if k == "__proto__":
                    raise _Refused("key '__proto__' is the prototype, not a field, "
                                   "to a JavaScript object literal")
                stack.append((k, depth))
                stack.append((v, depth + 1))
        elif isinstance(obj, list):
            stack.extend((v, depth + 1) for v in obj)


def load(path: Path):
    """Read one entry. Returns (entry, []) or (None, [why not]).

    Stricter than JSON, at every schema version: a key may not appear twice in
    one object, a number must be finite and exact, nesting has a limit, every
    string can be written as UTF-8, and the text is one object. Each of those
    is a way for two readers of the same file to hold two different entries,
    or for a later step to fail on a file this one passed.
    """
    try:
        text = path.read_text(encoding="utf-8")
        e = json.loads(text, object_pairs_hook=_no_duplicate_keys, parse_constant=_no_constant,
                       parse_float=_finite_float, parse_int=_safe_int)
        _refuse_shape(e)
    except _Refused as ex:
        return None, [f"refused: {ex}"]
    except RecursionError:
        return None, ["refused: nested too deeply to read"]
    except (ValueError, OSError) as ex:  # JSONDecodeError and UnicodeDecodeError are ValueErrors
        return None, [f"invalid JSON: {ex}"]
    if not isinstance(e, dict):
        return None, ["an entry is a JSON object"]
    return e, []


def check(path: Path, strict: bool = False) -> list[str]:
    e, errs = load(path)
    if e is None:
        return errs
    return check_entry(e, path.parent.name, strict)


def check_entry(e: dict, folder: str, strict: bool = False) -> list[str]:
    """The rules one entry answers to on its own. `folder` is the directory it was read from."""
    errs = []
    for field in ("schema_version", "id", "namespace", "name", "source"):
        if field not in e:
            errs.append(f"missing required field '{field}'")
    if errs:
        return errs
    # The version is read first and decides which rules apply. `type(...) is
    # int` because False == 0 in Python: a boolean here is not a version.
    version = e["schema_version"]
    if type(version) is not int or version not in SCHEMA_VERSIONS:
        return [f"schema_version {version!r} is not a version this validator knows "
                f"{SCHEMA_VERSIONS} - refusing to judge it by another version's rules"]
    for field in ("id", "namespace", "name"):
        if not isinstance(e[field], str):
            errs.append(f"'{field}' must be a string")
    if not isinstance(e["source"], dict):
        errs.append("'source' must be an object")
    for field, kind in (("description", str), ("attributes", dict), ("links", dict)):
        if field in e and not isinstance(e[field], kind):
            errs.append(f"'{field}' must be {'a string' if kind is str else 'an object'}")
    if errs:
        return errs
    if not e["name"]:
        errs.append("'name' is empty")
    if not ID_RE.fullmatch(e["id"]):
        errs.append(f"bad id '{e['id']}'")
    elif version >= 1 and not V1_ID_RE.fullmatch(e["id"]):
        errs.append("id is longer than 64 characters after the namespace - a version 1 id is bounded "
                    "so a version 1 project can reference it")
    if e["namespace"] not in NAMESPACES:
        errs.append(f"bad namespace '{e['namespace']}'")
    elif not e["id"].startswith(e["namespace"] + "/"):
        errs.append("id prefix does not match namespace")
    if e["namespace"] != folder:
        errs.append(f"file is in data/{folder}/ but namespace is '{e['namespace']}'")
    if not str(e["source"].get("citation", "")).strip():
        errs.append("empty citation — uncited entries are invalid")
    errs.extend(check_envelope(e.get("envelope_mm")))
    if e["namespace"] in NAMESPACES:
        errs.extend(check_attributes(e))
    errs.extend(check_citations(e, strict))
    errs.extend(check_features(e.get("features"), FEATURE_KINDS_V1 if version >= 1 else FEATURE_KINDS_V0))

    # What version 1 adds (ADR-0010). A version 0 entry carrying it is refused
    # rather than read: a version 0 reader would drop the key and keep the rest.
    newer = sorted(V1_TOP_LEVEL_KEYS & set(e))
    if version < 1:
        if newer:
            errs.append(f"{newer} need schema_version 1 (ADR-0010); this entry says {version}")
    else:
        if "part_kind" in e:
            kind = e["part_kind"]
            if not isinstance(kind, str) or kind not in PART_KINDS:
                errs.append(f"part_kind must be one of {list(PART_KINDS)} - leave it out when the kind is not stated")
            if e["namespace"] != "electronic":
                errs.append("part_kind is defined for the electronic namespace only (ADR-0010)")
            if "module" not in e:
                errs.append("part_kind 'module' needs the module block")
        if "module" in e:
            if "part_kind" not in e:
                errs.append("a module block needs part_kind 'module'")
            errs.extend(check_module(e["module"]))
    # What version 2 adds (ADR-0011), refused below it the same way.
    if "arduino" in e:
        if version < 2:
            errs.append(f"['arduino'] need schema_version 2 (ADR-0011); this entry says {version}")
        else:
            if e["namespace"] != "boards":
                errs.append("arduino is defined for the boards namespace only (ADR-0011)")
            errs.extend(check_arduino(e["arduino"]))
    # What version 3 adds (ADR-0012), refused below it the same way.
    if "pinout" in e:
        if version < 3:
            errs.append(f"['pinout'] need schema_version 3 (ADR-0012); this entry says {version}")
        else:
            if e["namespace"] != "boards":
                errs.append("pinout is defined for the boards namespace only (ADR-0012)")
            errs.extend(check_pinout(e["pinout"]))
    # The schema says additionalProperties:false at the top level; this is
    # where that is enforced, since a new key is exactly how a fact arrives
    # without its own source.
    extra = set(e) - TOP_LEVEL_KEYS - V1_TOP_LEVEL_KEYS - V2_TOP_LEVEL_KEYS - V3_TOP_LEVEL_KEYS
    if extra:
        errs.append(f"unknown top-level keys {sorted(extra)} - a new fact needs a schema field and an ADR")
    # unit-suffix convention: numeric leaf keys about length must end in _mm
    def walk(obj, crumb=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    lk = k.lower()
                    if any(w in lk for w in ("length", "width", "height", "depth", "diameter", "pitch")) and not lk.endswith("_mm"):
                        errs.append(f"length-like numeric field '{crumb}{k}' must end in _mm")
                walk(v, crumb + k + ".")
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, f"{crumb}{i}.")
    walk(e)
    return errs


def is_module(e) -> bool:
    return isinstance(e, dict) and ("module" in e or e.get("part_kind") == "module")


def check_references(entries) -> list[tuple[Path, str]]:
    """The rules that need every entry at once. `entries` is [(path, entry)].

    An id names one record; a module's chip is a record that exists, is not the
    module itself and is not another module; and an Arduino id is one board's.
    None of these can be seen from inside one file.
    """
    out: list[tuple[Path, str]] = []
    by_id: dict[str, list] = {}
    for path, e in entries:
        if isinstance(e.get("id"), str):
            by_id.setdefault(e["id"], []).append((path, e))
    for pid, holders in by_id.items():
        if len(holders) > 1:
            names = ", ".join(sorted(h[0].name for h in holders))
            for path, _ in holders:
                out.append((path, f"id '{pid}' is declared by {len(holders)} files ({names}) - an id names one record"))
    for path, e in entries:
        mod = e.get("module")
        chips = mod.get("chips") if isinstance(mod, dict) else None
        if not isinstance(chips, list):
            continue
        for chip in chips:
            if not isinstance(chip, str):
                continue  # check_module has already said so
            if chip == e.get("id"):
                out.append((path, f"module.chips names the module itself ('{chip}')"))
            elif chip not in by_id:
                out.append((path, f"module.chips names '{chip}', which is not a record in this registry"))
            elif any(is_module(t) for _, t in by_id[chip]):
                out.append((path, f"module.chips names '{chip}', which is itself a module - a chip reference names the bare part"))
    # A record lists the ids of its own board. The same id on two records means
    # one of them borrowed a sibling's, which is what leaving the block out is for.
    claims: dict[str, dict] = {}
    for path, e in entries:
        block = e.get("arduino")
        boards = block.get("boards") if isinstance(block, dict) else None
        for b in boards if isinstance(boards, list) else []:
            if isinstance(b, dict) and isinstance(b.get("id"), str):
                claims.setdefault(b["id"], {})[path] = str(e.get("id"))
    for aid, holders in claims.items():
        if len(holders) > 1:
            names = ", ".join(sorted(holders.values()))
            for path in holders:
                out.append((path, f"Arduino id '{aid}' is listed by {len(holders)} records ({names}) - it is one board's"))
    return out


def unsourced_datasheets(entries) -> list[str]:
    """Ids of the module records whose datasheet is still a TODO(source) marker."""
    return sorted(e["id"] for _, e in entries
                  if isinstance(e.get("module"), dict) and isinstance(e.get("id"), str)
                  and isinstance(e["module"].get("datasheet"), str)
                  and e["module"]["datasheet"].startswith("TODO(source)"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--strict", nargs="*", metavar="NAMESPACE", default=None,
                    help="require a recognised citation form; bare --strict applies to every "
                         "namespace, or name namespaces (e.g. --strict material) to limit it")
    ap.add_argument("--data", type=Path, default=ROOT / "data", help="entries directory (default: data/)")
    args = ap.parse_args(argv)
    strict_ns = None if args.strict is None else (set(args.strict) or set(NAMESPACES))
    unknown = (strict_ns or set()) - NAMESPACES
    if unknown:
        ap.error(f"unknown namespace(s) for --strict: {sorted(unknown)}")
    data = args.data
    files = sorted(data.rglob("*.json"))
    if not files:
        print("no entries found under data/", file=sys.stderr)
        return 1
    problems: dict[Path, list[str]] = {}
    entries = []
    for f in files:
        e, errs = load(f)
        if e is not None:
            entries.append((f, e))
            errs = check_entry(e, f.parent.name, strict=strict_ns is not None and f.parent.name in strict_ns)
        if errs:
            problems[f] = list(errs)
    for f, err in check_references(entries):
        problems.setdefault(f, []).append(err)
    for f in files:
        for err in problems.get(f, []):
            print(f"FAIL {f.relative_to(ROOT) if f.is_relative_to(ROOT) else f}: {err}")
    todo = unsourced_datasheets(entries)
    if todo:
        # Allowed (contract C2), and never silent: a record without its
        # datasheet says so on every run.
        print(f"note: {len(todo)} module record(s) have no datasheet yet (TODO(source)): {', '.join(todo)}")
    print(f"{len(files) - len(problems)}/{len(files)} entries valid")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
