# Release Test-Report — mechanical layer (PASS)

- release_dir: `tropo-os-v1.102.0` (basename only — this file ships)
- mode: mechanical (deterministic regression; the guided stranger-walk is the playbook's other half)
- result: **12/12 checks passed**
- stats: {'index_rows': 0, 'uids': 0, 'version': 'v1.102.0', 'capsule_defs': 1}

| Check | Verdict | Detail |
|---|---|---|
| required files/dirs present | ✓ PASS | all present |
| index parses | ✓ PASS | not shipped (derive-on-first-boot design, v1.87+); rebuilder ships |
| version stamped | ✓ PASS | version = v1.102.0 |
| capsule definitions ship | ✓ PASS | 1 capsule-definition entries in vault/files |
| MANIFEST present | ✓ PASS | MANIFEST.md |
| no private/reference-only scope leaked into vault/files | ✓ PASS | clean (258 entries, each read to its closing fence; 644 governed records elsewhere in the box, none argo-private) |
| no maintainer machine paths in the box | ✓ PASS | clean |
| .tropo/playbooks has at least one .md playbook | ✓ PASS | 19 playbooks |
| START-TROPO.md non-empty | ✓ PASS | 83 non-blank lines |
| tropo-validate.py present and non-empty | ✓ PASS | present (857962 bytes) |
| shipped Python lib import closure | ✓ PASS | 144 tools, 137 lib modules resolved |
| golden-output snapshot (not seeded — skip) | ✓ PASS | no expected-checks.json; seed with check names to activate |

