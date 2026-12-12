# Roadmap

## Now
- [x] Schema v0 stabilised against 100 real entries (66 boards + 34 accessories) (2026-08-15)
- [x] `scripts/ingest_obc.py`: idempotent, groups USB identity rows into board models (ADR-0004) (2026-08-15)
- [x] Validation + binding staleness check in CI — plus `tsc --strict` and `cargo test`, the two verifications ARCHITECTURE.md names and neither of which ran anywhere (2026-08-22)

## Next
- [x] Codegen ADR (ADR-0003) and first generated binding: `bindings/typescript/parts.ts`, `--check` staleness gate, compiles under `tsc --strict` (2026-08-15)
- [ ] Report upstream: duplicate board names make name-based selection ambiguous (`esp32-s3`, `arduino-uno`)
- [x] Rust binding (`openpartscore`, zero deps, 7 tests) so Oh-Ben-Claw *can* consume this registry rather than own it (2026-08-15)
- [ ] Oh-Ben-Claw actually switching to it — the other half, and upstream's call
- [x] `envelope_mm` with its own citation (ADR-0006), preserved across re-ingest; first two entries sourced (2026-09-06)
- [ ] OpenDesignCore reading `envelope_mm` from here instead of its private `data/parts/` — the other half of the thin thread
- [ ] `electronic` namespace: first cited entries with KiCad footprint/symbol + atopile package links (for OpenCircuitCore)
- [x] `material` namespace: first filament entries (for the OpenDesignCore thin thread) — Creality Hyper PLA, CR-PETG, Ender Fast PLA (PR from OpenKnowledgeCore P0, 2026-11-06)
- [x] Schema version 1: `part_kind` and the `module` block, so a breakout is a record of its own with its pins and a reference to its chip (ADR-0010) (2026-12-12)
- [ ] First module records, each with its sources; and the chips they name, where those have no record yet
- [ ] Oh-Ben-Claw's registry file generated from these records rather than kept beside them (the electronics design studio plan, item F4)

## Not ever
- User inventory data
- Uncited values
- Hand-edited bindings
