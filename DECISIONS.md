# Decisions

Append-only. Newest at the bottom.

---

## ADR-0001 — Schema-first registry with generated bindings

**Date:** 2026-08-15
**Status:** accepted (platform decisions PD-2/PD-3, recorded in OpenDesignCore `wiki/concepts/platform-decisions.md`)

**Context.** Oh-Ben-Claw's `registry.json` is ground truth for ~69 boards, but consumers hand-maintain copies in TS (OBC-deployment-generator) and Python (Accelerapp); drift is documented upstream. The platform needs far more part kinds (electronic, mechanical, material) plus links into EDA tooling, and four consumer languages (Rust, TS, Python, C#).

**Options.** (1) Extend OBC's registry — bloats an agent-deployment registry and keeps the drift mechanism. (2) Federated per-domain registries — cross-domain BOMs stitch multiple sources forever. (3) One canonical schema + data repo with codegen'd bindings.

**Decision.** Option 3, this repo. OBC's registry is ingested as the `boards` namespace with provenance per entry; OBC remains upstream for its own fields and eventually consumes the generated Rust binding. User inventory is explicitly out of scope — separate store, references part ids.

**Consequences.** A codegen toolchain becomes load-bearing (choice of tool is an open question — quicktype vs. hand-rolled emitters — needs its own ADR before bindings ship). Schema changes become platform-wide events and get versioned (`schema_version`). Until bindings exist, consumers may read the JSON directly but must not vendor the model.

---

## ADR-0002 — Apache-2.0

**Date:** 2026-08-15
**Status:** accepted (PD-4; mirrors OpenDesignCore ADR-0005)

Express patent grant in a domain encoding manufacturing data; uniform with OpenDesignCore and the PicoGK stack. Adopted at creation, before any external contribution.

---

## ADR-0003 — Hand-rolled binding emitters, not quicktype

**Date:** 2026-08-15
**Status:** accepted

**Context.** ADR-0001 promises generated bindings for Rust, TS, Python, and C#. Two routes: quicktype (mature multi-language generator consuming JSON Schema) or small hand-rolled emitters (Python stdlib scripts reading schema + data, emitting each language).

**Options.**
1. quicktype — broad language coverage for free, but a Node toolchain dependency, output style we don't control, and its output still needs per-language wrapping (id types, namespace enums, data embedding vs. loading).
2. Hand-rolled emitters — we own ~4 small templates; schema v0 is deliberately tiny (one object type, one enum, one nested source/links pair), which is exactly the case where a generator earns least.

**Decision.** Option 2. `scripts/emit_<lang>.py`, stdlib only (matching the validator and the BINGO v3 precedent). Correctness by golden fixtures, borrowing OBC-Prime's parity discipline: every emitter's output for the committed data set is itself committed, CI regenerates and diffs — byte-identical or red.

**Consequences.** Adding a language is writing an emitter, not configuring a tool. If schema complexity ever outgrows this (unions, deep polymorphism), revisit quicktype in a superseding ADR — the schema staying emitter-simple is a feature, not an accident. First target is TS (OBC-deployment-generator), second Rust (Oh-Ben-Claw).

---

## ADR-0004 — A board is not a USB identity

**Date:** 2026-08-15
**Status:** accepted

**Context.** Ingesting Oh-Ben-Claw's `registry.json` (schema_version 1) exposed a shape that neither repo had written down. The file reads as a list of boards, but it is a list of **USB identity rows**: 69 rows covering **66 board models** and **44 distinct VID/PID pairs**. Neither field is a key.

- One board, several identities: `esp32-s3` appears three times (native USB `303a:1001`, CP2102 `10c4:ea60`, CH343 `1a86:7523`); `arduino-uno` twice.
- One identity, several boards: `303a:1001` is shared by **17** board models, `1a86:7523` (CH340) by 5, `10c4:ea60` (CP2102) by 4, and `0955:7020` by both Jetson Nano and Orin Nano.

This is not upstream sloppiness — it is what USB actually does, since a bridge chip's identity says nothing about the board it is soldered to. Oh-Ben-Claw's hardware-scout reports note the consequence in passing ("registry resolves these by selecting on `name`, not VID/PID"), but with duplicate names present that rule is incomplete on its own.

**Options considered.**
1. Mirror upstream row-for-row — inherits a structure where no field identifies an entry, and makes `boards/esp32-s3` ambiguous.
2. Key on VID/PID — collides 5 ways, worst case 17 boards to one id.
3. One entry per **board model**, carrying its identities as a list.

**Decision.** Option 3. A canonical entry is a board model, id `boards/<name-slug>`, with `attributes.usb_ids: [{vid, pid, architecture}]` sorted by `(vid, pid)`, and capabilities/connectors unioned across the merged rows. `scripts/ingest_obc.py` performs the grouping and is idempotent: an unchanged upstream rewrites nothing.

**Consequences.** Identification becomes explicitly a *match* problem, not a lookup: enumerating `303a:1001` narrows to 17 candidates and needs another signal (a probe, or the user saying which board they own). That is the honest model, and it is better to make callers confront it than to have a lookup silently return the first match. Upstream keeps its row-oriented shape; this repo does not fork it, and a correction to a board fact still goes to Oh-Ben-Claw first. **Worth reporting upstream:** the duplicate-name rows mean name-based selection is ambiguous for `esp32-s3` and `arduino-uno` today.

---

## ADR-0005 — Accessories are electronic parts

**Date:** 2026-08-15
**Status:** accepted

**Context.** Upstream splits `boards` and `accessories`. This repo's namespaces are `boards | electronic | mechanical | material` (ADR-0001), with no accessory namespace.

**Decision.** Upstream accessories — sensors, displays, HATs, accelerator modules — ingest into `electronic`, keeping `bus`, `default_i2c_addr`, `capabilities`, `compatible_boards`, and `connector` under `attributes`.

**Consequences.** `electronic` will eventually hold both breakout modules and bare components (ICs, passives) once OpenCircuitCore's reference board needs them. That is intended: they are the same kind of thing to a BOM, differing in packaging. If the distinction later earns its keep, it becomes a field, not a namespace — namespaces are expensive to change because they are baked into every id.

---

## ADR-0006 — An envelope carries its own source

**Date:** 2026-09-06
**Status:** accepted

**Context.** OpenDesignCore's thin thread is "a component from the registry → an enclosure around its dimensions". Its `run_enclosure` reads envelopes from a private `data/parts/` holding one hand-copied module, because *this* registry — the one the thread is named after — carried no dimensions at all. Every `boards/*` entry has exactly one `source`, and it is Oh-Ben-Claw's `registry.json`, which has never held a length. Adding `x, y, z` under that citation would put a number under a source that does not cover it: it would validate, it would look sourced, and it would be the invented-value failure wearing a citation. Two further facts shaped the shape: `ingest_obc.py` rewrites every board file from upstream, so a hand-added field is deleted by the next run; and the generic `boards/esp32-s3` groups three USB bridges under one name, so there is no single drawing it could cite.

**Options.**
1. `attributes.envelope_mm` under the entry's existing source — rejected for the reason above; `attributes` is documented as "preserved verbatim from the cited source", and upstream has no such field.
2. A parallel `physical/` namespace keyed to the same slug — splits one part across two ids and forces every consumer to join.
3. Optional top-level `envelope_mm {x, y, z, tolerance_mm?, source}` with a mandatory citation of its own; the ingest preserves it.

**Decision.** Option 3. `envelope_mm` is optional and, when present, complete (all three axes), positive, and cited *in itself*. Absent means unknown, never zero — the same rule as ClawBot's `limits: null`. `scripts/ingest_obc.py` now carries `envelope_mm` and `links` across a re-ingest (`PRESERVED_KEYS`): they are the fields upstream cannot supply, so the ingest must not remove them. The Rust binding hoists it as `Option<EnvelopeMm>` with the citation inline, so a consumer that reads `x` is one field away from where `x` came from. A derived envelope is acceptable when the derivation is stated in full: the first board entry is the bounding box of the vendor's own STEP model, with the file's hash, the tool and version, the meshing tolerance, the unrounded result and what the box does and does not include, all in the citation.

**Consequences.** Most entries will have no envelope for a long time, and the generic multi-bridge boards never can; that is correct and visible. OpenDesignCore can now read this registry instead of its private store (its ROADMAP's "consume, don't fork" item), and entries without an envelope are simply not offered to `run_enclosure` rather than defaulted. A schema field with its own `source` is a precedent: any future fact that does not come from the entry's source (mass, a mounting-hole pattern) follows this shape rather than borrowing the entry's citation. The re-ingest was idempotent only within a day — `source.retrieved` was stamped with today's date — which predated this ADR; fixed the same day (`retrieved` is re-stamped only when the entry's upstream facts changed).

---

## ADR-0007 — Material attributes have one layout, and a schema checks it

**Date:** 2026-11-06
**Status:** accepted

**Context.** `part.schema.json` leaves `attributes` free ("namespace-specific facts, preserved verbatim"), which is right for ingested boards and wrong for `material/`: those entries are built, not ingested, and the three merged ones (PR #12) already shared a layout — `identity`, `spool_rfid`, `tds`, `normalised`, `review` — that lived in three files and one line of a plan. Nothing checked it. OpenKnowledgeCore's proposal pipeline (its ADR-0004) now generates that layout, so a drift between what it writes and what this registry accepts would surface only when a human read both. One difference already existed: the merged entries nested the sample print settings under `normalised.sample_print`, the pipeline writes one flat field per number (`sample_print_nozzle_c`, ...) so that each number carries its own page and row.

**Options.**
1. Keep `attributes` free and rely on review — the status quo; the layout stays a convention nobody can check.
2. Fold the material layout into `part.schema.json` with `if namespace == material` — one schema, but every namespace's rules in one file, and the part schema stops being the small contract the bindings are generated from.
3. `schema/<namespace>.schema.json`, applied to `attributes` by `scripts/validate.py` when the file exists. `material` is the first.

**Decision.** Option 3. `schema/material.schema.json` is the authoritative layout: `identity` and `review` required; `tds` is the document row by row, every block with its page; `normalised` keys end in their unit and every field names a page in the cited document or a stated basis; `review.status` is `proposed | accepted | rejected` and `review.flags` is what a reviewer must read. Sample print settings are flat fields, one per number; the two merged entries were migrated by hand in the same change. `validate.py` stays stdlib for the structural rules but needs the `jsonschema` package for namespace schemas, and errors rather than skips when it is missing, so CI cannot pass by not looking. OpenKnowledgeCore vendors a copy of the schema and validates every proposal against it before writing it, with a drift test against this file.

**Consequences.** A proposal that validates in OpenKnowledgeCore validates here, and a hand edit that breaks the layout fails CI instead of reaching a consumer. The layout is now expensive to change (two repositories, a migration), which is the point. The other namespaces keep free `attributes` until each earns a schema; `boards` never will while it is ingested verbatim from Oh-Ben-Claw.

---

## ADR-0008 - A part's surface: features, each with its own source and revision

**Date:** 2026-09-26
**Status:** accepted

**Context.** OpenDesignCore cut two bench fixtures for `boards/lilygo-t-camera-plus-s3` and neither could be used. v0.1 gripped the board's long edges and collided with the two JST connectors at the bottom corners; v0.2 held it by the lens barrel and put a solid base under the USB-C port, which overhangs the board edge by 1.6 mm. Both were cut from an *outline* - three numbers and a few caliper readings - and every check passed, because every check compared the fixture with its own parameters. Nothing anywhere recorded where the connectors are. The vendor STEP did: `envelope_mm` was already derived from it, and its solids are named `<prefix>-<refdes>-<footprint>` by EasyEDA. The information existed and was thrown away at the envelope.

Two further facts shaped this. The bench board is **V1.1** and the envelope came from the **V1.2** STEP; comparing both models (2026-09-26) shows the bottom-edge connectors identical but the laminate 1.20 vs 1.14 mm thick, CN4 and LED1 moved by about 1 mm, and a slide switch (SW4) that V1.1 does not have. A feature therefore belongs to one revision, and saying so is not optional. And neither STEP contains the camera module or the display, so a feature set can be incomplete in ways that matter; that has to be stated in the data, not discovered by a third failed print.

**Options.**
1. More numbers under `envelope_mm` - rejected: an envelope is a box, and a box is precisely the description that failed twice.
2. A `links.model_3d` pointer and let each consumer parse the STEP - pushes OCCT into every consumer and gives none of them the revision, the gaps, or which way a plug goes in.
3. Optional top-level `features {source, frame, not_modelled, items[]}`, following ADR-0006's precedent: a fact from a different source gets its own key and its own citation.

**Decision.** Option 3.
- `features.source` requires a `citation`, the `model_sha256` of the file the positions were read from, and the board `revision` they describe.
- `features.frame` states the origin and axes in words. Coordinates are in that frame, millimetres.
- `features.not_modelled` is a required list, which may be empty, of regions the items do *not* describe (here: the camera module, lens beyond the measured barrel, and the display). A consumer that checks clearance must surface it, because "no collision" against an incomplete description is a weaker claim than it looks.
- Each item has a unique `id`, a `kind` (`board | connector | switch | card_slot | antenna | optic | component`), exactly one of `box_mm {min_mm, max_mm}` or an axis-aligned `cylinder_mm {axis, base_mm, length_mm, diameter_mm}`, and a `source` naming the STEP solid (`step:<name>`) or the measurement.
- Items of kind `connector`, `switch`, `card_slot`, `antenna` and `optic` must carry `access {direction, depth_mm, section_mm?, source}`: the volume that must stay free for a plug, a card or a finger, extruded from the item's face. `direction` and `depth_mm` may be **null, meaning unknown**; a consumer reports those items as unverified rather than passing them. Unknown is not zero here any more than it is for an envelope.
- `scripts/extract_step_features.py` produces the per-component census from a STEP (OCCT via `uv run --with cadquery-ocp`, run by hand like `ingest_obc.py`). It is not in CI: the registry keeps no heavy dependencies, and its output is reviewed and committed, not regenerated.
- `features` joins `PRESERVED_KEYS`. The TypeScript binding already embeds whole entries, so it gains a typed `PartFeatures`; the Rust binding does not hoist `features`, because nothing that consumes it reads them yet.

**Consequences.** Positions from a vendor model are only as good as the model and the revision match, and the frame is the model's, not a physical datum; consumers place the part with a transform they own. Access directions read off the geometry (a connector body overhanging the board edge mates through that edge) are recorded as inferences, and say so in their `source`, until someone confirms them on the board. EasyEDA shares one STEP product between same-footprint instances, so shared passives lose their refdes; their ids are the footprint plus an ordinal, which is honest about what the model knows. The first entry is `boards/lilygo-t-camera-plus-s3` at V1.1. Its envelope note, which guessed that the tallest solid was a lens barrel, is corrected: the census names it SW3, the 6 x 6 mm tactile switch.

**Addendum (2026-11-06, merging main's strict citation gate).** `features.source.citation` is a citation like any other and takes one of the strict forms; the prose that explains how the positions were computed moves to `features.source.note`. `items[].source` and `items[].access.source` are not citations: they say where inside the cited model a box or a direction came from (`step:J1`, or an inference from the geometry), so `--strict` does not ask them for a citation form. The SiYuan rule still applies to them.

---

## ADR-0009 - A source block may carry a note; the citation holds only the citation

**Date:** 2026-11-07
**Status:** accepted (records a change made in PR #17, 2026-11-06)

**Context.** Before `--strict` covered every namespace, nine hand-written citations in `boards/` and `electronic/` were prose: which file, where in it, and how a number was read off it ("STEP inside the zip, bounding box of the board solid"). PR #17 moved each to a strict form (`vault:sha256:...`, `repo:owner/name@sha:path`). The method did not fit in a citation and was still worth keeping: the DFRobot STEP sits in a RAR inside the zip, the ROBOTIS numbers come from a data file because the rendered page has none, and a reviewer re-deriving a value needs to know that. OpenKnowledgeCore ADR-0001 already says a citation is only a pointer to archived bytes.

**Options.**
1. Keep the prose in `citation` and exempt those entries from `--strict` - leaves a namespace half strict, and the prose is exactly what strict mode exists to stop.
2. Drop the prose - loses the method; the next person repeats the archaeology.
3. An optional `note` string on `source` and on `envelope_mm.source`, beside `citation`, following ADR-0008's `features.source.note`.

**Decision.** Option 3. `note` explains how the cited bytes yield the values (method, page, container, caveats). It never replaces the citation: `--strict` checks `citation` and ignores `note`, and an entry with a note and no valid citation still fails. The SiYuan rejection scans every string, notes included, so a note cannot smuggle a second-brain reference in. Free text stays in `note`, never in `citation`.

**Consequences.** Seven entries carry a top-level `source.note` and six an `envelope_mm.source.note` (2026-11-07). The bindings embed entries whole, so a note travels with its entry; nothing in them reads it. A consumer must not parse a note for values; anything it needs as data belongs in `attributes`, `envelope_mm` or `features` with its own citation.

---

## ADR-0010 - Schema version 1: a part may say it is a module

**Date:** 2026-12-12
**Status:** accepted

**Context.** The electronics design studio (OBC Master `docs/electronics-design-studio/PLAN.md`) needs a record for the thing a builder holds: a breakout or module, a small board carrying one or more chips, with its own pins. Its contract C2 lists what that record carries: "Pins with function and voltage domain; bus addresses; supply range; mounting holes; envelope with height; connector positions; outline; a datasheet citation or `TODO(source)`". The plan's open decision OD-6 asked where the record lives. Benji decided it on 2026-12-12: a new kind inside the existing `electronic` namespace, with a reference to the record of the chip the module carries, and no `modules` namespace. ADR-0005 had left the door open in those words: "If the distinction later earns its keep, it becomes a field, not a namespace — namespaces are expensive to change because they are baked into every id."

Four facts shaped the rest.
- The part schema had **no part-level kind field**. The only `kind` was `features.items[].kind`. The plan speaks of "a new `kind`"; the field itself is new.
- `schema_version` had never done any work. All 114 records say 0, and the validator compared the value with `!= 0`, which the JSON value `false` passes. ADR-0001 said "Schema changes become platform-wide events and get versioned (`schema_version`)"; this is the first such change.
- A project manifest in OpenBuildCore refers to a part by id and to a pin by name (`"from": "U1.3V3"`), and its schema version 1 (OpenBuildCore ADR-0008) fixes the patterns both must match. A pin name that pattern cannot spell is a pin no project can wire to.
- Of the 40 `electronic` records, 7 name a connector ecosystem in `attributes.connector` (`stemma_qt`, `qwiic`, `hat_pi`, `grove`), which suggests a module and proves nothing. No record says what it is.

**Options.**
1. A `modules` namespace - rejected by OD-6 and by ADR-0005. The namespace list is repeated in six files here and four in OpenBuildCore, and it is in every id.
2. Module facts under `attributes` - the `electronic` namespace has no attributes schema, so nothing would check them, and pin facts do not come from the entry's source (for an ingested accessory that is a registry holding a name and a bus), which is the situation ADR-0006 exists for.
3. A part-level field and a `module` block with its own source, introduced by a schema version.

**Decision.** Option 3.

*The version switch.* `schema_version` is 0 or 1. The validator reads it first and judges the entry by that version's rules; a version it does not know, or one that is not a JSON integer (`false`, `true`, `"1"`, `1.0`), is refused outright rather than judged by another version's rules. Version 1 is version 0 plus three things: `part_kind`, `module`, and the feature kind `mounting_hole`. A version 0 entry carrying any of them is refused. A version 1 id is also bounded, `<namespace>/` plus 1 to 64 characters, matching what OpenBuildCore's manifest can reference; the longest id today is 39. One schema file describes both versions with `if`/`then` gates. Nothing is migrated: the 114 existing files stay at version 0 and load unchanged.

*The field.* `part_kind`, whose only value is `"module"`. It is named `part_kind` because `kind` already means something else one level down. **Absent means not stated, never "not a module"**: version 0 records could not say, and none is reclassified here. It is allowed only in the `electronic` namespace. `part_kind` and `module` come together; each without the other is an error.

*The `module` block* is closed, and carries:
- `source {citation, url?, retrieved?, note?}`: where the pin facts were read. Its own citation, per ADR-0006: "any future fact that does not come from the entry's source (mass, a mounting-hole pattern) follows this shape rather than borrowing the entry's citation." `--strict` checks it like any other citation.
- `datasheet`: a citation in one of the strict forms, or `TODO(source)`, or `TODO(source): <what is missing>`. This is checked on every run, strict or not, and a run prints the ids of the records still carrying the marker, so a missing datasheet is allowed and never silent. `source` and `datasheet` are separate because the pins of a breakout are often read from the maker's pinout page while the manufacturer's datasheet is not yet held.
- `chips`: 1 to 8 ids of `electronic` records. Each must exist in the registry, must not be the module itself, and must not be another module: a chip reference names the bare part.
- `domains`: 1 to 8 named voltage ranges `{name, min_v, max_v}`, volts, `0 < min_v <= max_v <= 1000`. A name matches `[a-z][a-z0-9_]{0,31}` (lower case: `vin`, not `VIN`) and is declared once. The upper bound is not a rating and comes from no standard; it is there to catch a value entered in millivolts.
- `pins`: 1 to 256 of `{name, functions, domain?}`. A name matches the pin half of OpenBuildCore's endpoint pattern and is unique without regard to case. `functions` is 1 to 4 values from a closed list (below). A `ground` or `no_connect` pin has that one function and no domain; every other pin names a declared domain. Every declared domain is used. There is at least one `power_in` pin and one `ground` pin.
- `i2c {addresses_7bit, default_7bit?}`, optional: 1 to 16 distinct integers 0 to 127, and a default that is one of them. It requires an `i2c_sda` and an `i2c_scl` pin.

Pin functions, named from the module's side (`uart_tx` is the pin the module transmits on): `power_in`, `power_out`, `ground`, `i2c_sda`, `i2c_scl`, `spi_sck`, `spi_mosi`, `spi_miso`, `spi_cs`, `uart_tx`, `uart_rx`, `onewire_data`, `i2s_bclk`, `i2s_ws`, `i2s_din`, `i2s_dout`, `analog_in`, `analog_out`, `digital_in`, `digital_out`, `digital_io`, `pwm_in`, `interrupt`, `reset`, `enable`, `address_select`, `no_connect`.

*How C2 maps.* Pins with function and voltage domain: `pins` and `domains`. Bus addresses: `i2c`. **Supply range is not a field**: it is the domain of the `power_in` pin, so it cannot disagree with the pins. A datasheet citation or `TODO(source)`: `datasheet`. The geometric half reuses what ADR-0006 and ADR-0008 built: envelope with height is `envelope_mm` (z); the outline is the `features` item of kind `board`; connector positions are items of kind `connector` with their `access`; mounting holes are items of the new kind `mounting_hole`, each a `cylinder_mm` whose axis is the screw's and whose diameter is the hole's.

*The reader.* Reading a file is now one function, and at every version it refuses what two JSON readers could read differently: a key that appears twice in one object, `NaN` and `Infinity`, a number that overflows a double, an integer beyond 2^53, nesting beyond 32 levels (the deepest record today has 7), bytes that are not UTF-8, half of a surrogate pair written as an escape, and a top level that is not an object. It also refuses the key `__proto__`: a JavaScript object literal reads it as the prototype and not as a field, so the TypeScript binding would have dropped it. Ids and hashes are matched whole, and so, under `--strict`, are citations: a trailing line break or a leading space no longer passes. Every `source` is a string or an object, its `citation` a string and its `retrieved` a real date. Fields of the wrong JSON type are errors, not tracebacks. An id declared by two files is an error on both.

*Bindings and ingest.* Both emitters take their lists from `validate.py`, so the closed lists exist once in code and once in the schema, and a test holds the two equal. TypeScript types `PartKind`, `PinFunction` and `PartModule`. Rust gains `part_kind: Option<PartKind>` and `module_json: Option<&'static str>`, canonical JSON like `attributes_json`; ADR-0003's "the schema staying emitter-simple is a feature, not an accident" is the reason the block is not typed there. `part_kind` and `module` join the ingest's `PRESERVED_KEYS`, and the ingest never lowers an existing file's `schema_version`.

**Consequences.** No record changes and no module record is added here; the first ones arrive with their sources. What version 1 deliberately cannot say, each a later decision rather than an oversight:
- **One kind.** `part_kind` has one value. A second arrives with its own rules.
- **No chipless modules.** `chips` needs at least one id, so a level shifter built from discrete transistors, or a bare connector breakout, is not a module record yet. Each chip must already have a record, so adding a module can mean adding its chip first.
- **Positive rails only.** A negative or split supply does not fit `0 < min_v`.
- **I2C addresses only.** No SPI mode, UART rate or 1-Wire family code.
- **No electrical limits.** No current, no pull-ups, no 5 V tolerance. A consumer must not read them into `functions` or `domains`.
- **A box outline and round holes.** A non-rectangular board outline and a slotted hole are not expressible.
- **No features without a model.** ADR-0008 requires `features.source` to carry a `model_sha256` and a `revision`. A module measured by hand has no model, so it can carry pins and an envelope and no hole or connector positions until that rule is revisited. Undescribed, never clear.
- **Two copied patterns.** The version 1 id pattern and the pin name pattern are hand-held copies of OpenBuildCore's `V1_PATTERNS`. Nothing checks them against each other across the two repositories; a change to either side must be made in both.
- **The schema is the weaker statement.** JSON Schema cannot say that a domain is used, that a default is one of the addresses, that names are unique without case, or that a chip exists, and it accepts `1.0` as an integer. `validate.py` is the gate; the schema's `$comment` lists what only the validator enforces.

Generating Oh-Ben-Claw's registry file from these records is the other half of the plan's item F4 and is not part of this change.

---

## ADR-0011 - Schema version 2: a board may list its Arduino board ids

**Date:** 2026-12-21
**Status:** accepted

**Context.** Compiling a sketch needs the id `arduino-cli` calls the board by: `vendor:architecture:board`, for example `esp32:esp32:XIAO_ESP32S3`. Accelerapp's build planner takes that id from its caller, because no record here holds one, and its design document (`docs/FIRMWARE_BUILD_PLAN.md`) carries a `TODO(source)` for a cited table. The id is not in Oh-Ben-Claw's registry either, so it cannot come through the ingest, and `attributes` is rewritten on every ingest. A wrong id is not a cosmetic error: it can build for the wrong flash size or memory, and the build still succeeds.

**Options.**
1. *A table outside the records.* One file to cite, but a second place that names boards, kept in step by hand.
2. *One id per board.* Simple to read, and wrong for a board sold in variants: somebody has to choose, and the choice then looks like a fact.
3. *A block on the board record, listing every id the core's list gives it.* A reader with more than one has to ask.

**Decision.** Option 3, as schema version 2: version 1 plus one optional block, `arduino`, in the `boards` namespace. Under ADR-0010 an entry is judged by its own version's rules, so a new field is a new version, and only the records that gain ids move to it.

- **`source`** is the block's own (ADR-0006): the board list, at a commit.
- **`core_version`** is the release whose list was read. Ids belong to a release; another one may differ.
- **`boards`** lists `id` and `name` (the list's own), one to 16. An id carries no board options.
- **More than one id has no default.** Each must then say what tells it apart (`told_apart_by`), and nothing marks one as usual. A tool that finds more than one asks which board is on the bench. With one id, `told_apart_by` is refused: there is nothing to tell apart.
- **No entry of its own, no block.** A board the list does not name gets no id, even when a sibling's or a generic one would compile. Absent means unknown; the caller still gives an id by hand. The validator refuses the same id on two records, which is what borrowing looks like.

**The first ids.** Nineteen records carry 20 ids, read from `boards.txt` of Espressif's ESP32 core 4.0.0 and matched by product name and chip. A second reader matched all 71 board records against the list without seeing the first result, and found the same 20.

- `boards/adafruit-qtpy-esp32s3` has two: 8 MB flash without PSRAM, and 4 MB flash with 2 MB PSRAM. The record does not say which board it means.
- Two records disagree with the list about USB ids: `boards/waveshare-esp32-s3-touch-lcd-2.1` and `boards/xiao-esp32c5`. The name and the chip agree, so the id stands, and the block's note states the disagreement. Which side is right is not settled here.
- No entry of their own: `boards/xiao-esp32s3-sense`, `boards/lilygo-t-deck-plus`, `boards/lilygo-t-camera-plus-s3` and other ESP32 boards. The records for a bare Espressif chip have only the list's generic "Dev Module" entries, which are not a board.
- Boards of other cores (AVR, RP2040, STM32, Teensy, nRF and so on) have no block because their board lists were not read. That is a gap, not a finding.

**Consequences.**
- **An id does not settle the board options.** Some entries have options that matter: `t-beam` and `tlora_pager` have one that picks the radio. The block does not record options.
- **One core per record.** The block has one `source` and one `core_version`, so its ids share one `vendor:architecture`. A board that two cores support needs a change here.
- **Copied patterns.** The id and version patterns are hand-held copies of the ones in Accelerapp's build planner, so an id valid here is one it accepts. Nothing checks them against each other across the two repositories.
- **The schema is the weaker statement.** It cannot say that ids are unique, that they share a core, or that two `told_apart_by` differ. `validate.py` does.
- A later core release means reading its list again and changing `source`, `core_version` and the ids together.

## ADR-0012 - Schema version 3: a board may list the pads a project wires to

**Date:** 2026-12-28
**Status:** accepted

**Context.** ADR-0010 gave pins to one kind of record: a module in the `electronic` namespace. A `boards` record has no place for them. OpenBuildCore checks a project's wiring against the pin list of each part and counts a wire end on a part without one as unchecked, so every wire that ends on a microcontroller board is unchecked: the name of the pad, what it is for, and its voltage. The board is the part most wires end on. Benji asked on 2026-12-28 for boards to carry a checked pin list, with one id per board.

A board is not a module in three ways that matter to a pin list.
- *Its sources are partial.* A maker's pin table names the pads on the two long edges. Battery pads, test pads and a board-to-board connector are in the schematic, which is often not a file a record can cite.
- *Its sources state less about voltage.* A module's datasheet gives the range a pin works at. A board's page gives the name printed beside a power pad and often nothing about the logic level of the others.
- *It may have no supply pad.* A board fed through its USB socket alone has none.

**Options.**
1. *A second record for the same board, in `electronic` with `part_kind: "module"`.* No schema change, and two ids for one thing: a project could name either, and the Arduino ids, the USB ids and the pins would sit on different records.
2. *Allow the `module` block in `boards`.* One id, but the block requires what a board's sources do not give: a domain on every pin with a function, a `power_in` pin, `chips` that name `electronic` records, a `datasheet`. Each would be loosened for boards or filled with a guess.
3. *A block of its own on the board record, with the same pin rules where they apply.*

**Decision.** Option 3, as schema version 3: version 2 plus one optional block, `pinout`, in the `boards` namespace. Under ADR-0010 an entry is judged by its own version's rules, so only the records that gain a pin list move to it. A record at version 3 keeps its `arduino` block.

- **`source`** is the block's own (ADR-0006): the maker's pin table or schematic, at a commit or by hash.
- **`complete`** is required, true or false, and says what a name the list lacks means. `true`: the list names every pad of the board a project can wire to, so a name it lacks is a pad the board does not have. `false`: the board has pads the list does not name, so a name it lacks is not checked and never refused for being absent. A reader may still refuse a name that differs from a listed one only in case, since no two pin names of a record do (Benji's choice, 2026-12-28). Without this field a partial list would turn "nobody recorded this pad" into "this pad does not exist" in every reader that refuses unknown pin names.
- **`pins`** are 1 to 256 of `{name, functions, domain?}`, under ADR-0010's rules for a module pin: the same name pattern, names unique without regard to case, 1 to 4 functions from the same closed list, `ground` and `no_connect` alone on a pin and without a domain. A function is named from the board's side: `uart_tx` is the pad the board sends on.
- **A pin may leave `domain` out.** Absent means the source does not state the pad's voltage. This is the difference from a module, where every pin with a function names a domain. A pin that names a domain names a declared one.
- **At least one `ground` pin, and no rule about `power_in`.**
- **`domains`** is optional: 1 to 8, each declared once and used by a pin. A domain states its voltage in exactly one of two forms, whichever the source gives (Benji's decision, 2026-12-28): `nominal_v`, one figure, where the source names a voltage and no range ("5 V"); or `min_v` with `max_v`, where it gives a range. Both forms in one domain are refused, and so is a domain with neither. Whoever writes the record does not turn a nominal figure into a range with equal ends: that would claim an exact range nobody stated. No check can catch it, because a source may state equal ends itself, so the validator accepts `min_v` equal to `max_v`, and the block's note says where each figure comes from. The two forms considered and not taken: a range alone, where a page's "5 V" becomes a range with equal ends, and a nominal figure alone, which has no place for a range a later source states.
- **Only what the source states.** A function is recorded when the cited source states it for that pad. A pad with more uses than four lists the four a project wires to most; the note says what was left out.

*Not in this version.* The processor pin behind a pad (`GPIO5` behind `D4`) has no field. Firmware needs it and no reader exists yet; a field nothing reads is a field nothing checks. It is a later version's.

**The first record.** `boards/xiao-esp32s3-plus`: 23 pads, read from the pin table of Seeed's page for the module at a commit. `complete` is `false`: the table does not name the battery pads or the board-to-board connector. The 5V pad carries the one domain, `usb_5v` with `nominal_v` 5, the page's own figure for that pad. The 3V3 pad carries none: the page writes no figure for it, and a pad's name is not a source. The pads D0 to D19 carry none, because the page states no logic level.

**Consequences.**
- **Nothing reads the block yet.** OpenBuildCore reads pins from `module` alone, and no reader refuses a key it does not know, so a `pinout` changes no check until OpenBuildCore is changed. That change must honour `complete`.
- **Two copies of the pin rules in the schema.** The `pinout` block's pin item is written out beside the `module` block's, because readers and tests address both by fixed path. `scripts/test_board_pinout.py` holds the two equal but for the one meant difference. The validator has one copy: both blocks call the same two functions.
- **A board's domain and a module's say different things.** A module's is the range its pins work at. A board's is what the source says the pad carries. A reader that compares the two must not treat them as the same kind of figure, and must not read `nominal_v` as a range: it has no tolerance, so a check that needs a bound answers "not checked" for that pad and says why.
- **The schema is the weaker statement,** as in ADR-0010: it cannot say that a named domain is declared, that a declared one is used, or that pad names are unique without case. `validate.py` does.
- **The ingest keeps the block** and the raised version, as it keeps `module` and `arduino`: the upstream registry cannot supply either.
