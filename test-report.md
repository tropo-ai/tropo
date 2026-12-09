# Release Test-Report — mechanical layer (PASS)

- release_dir: `tropo-os-v1.105.0` (basename only — this file ships)
- mode: mechanical (deterministic regression; the guided stranger-walk is the playbook's other half)
- result: **12/12 checks passed**
- stats: {'index_rows': 0, 'uids': 0, 'version': 'v1.105.0', 'capsule_defs': 1}

| Check | Verdict | Detail |
|---|---|---|
| required files/dirs present | ✓ PASS | all present |
| index parses | ✓ PASS | not shipped (derive-on-first-boot design, v1.87+); rebuilder ships |
| version stamped | ✓ PASS | version = v1.105.0 |
| capsule definitions ship | ✓ PASS | 1 capsule-definition entries in vault/files |
| MANIFEST present | ✓ PASS | MANIFEST.md |
| no private/reference-only scope leaked into vault/files | ✓ PASS | clean (240 entries, each read to its closing fence; 868 governed records elsewhere in the box, none argo-private); ⚠ NOT JUDGED BY ITS OWN SCOPE, 16 visible mint companion(s), each bound by the box's mint registry at its recorded sha256 (its scope line is the default of what it mints): vault/capsules/templates/capsule-definition.template.md, vault/capsules/templates/company.template.md, vault/capsules/templates/decision.template.md, vault/capsules/templates/design-brief.template.md, vault/capsules/templates/dev-spec.template.md, vault/capsules/templates/document.template.md, vault/capsules/templates/interaction.template.md, vault/capsules/templates/list.template.md, vault/capsules/templates/note.template.md, vault/capsules/templates/person.template.md, vault/capsules/templates/principal.template.md, vault/capsules/templates/project.template.md, vault/capsules/templates/release-board.template.md, vault/capsules/templates/release-plan.template.md, vault/capsules/templates/roadmap.template.md, vault/capsules/templates/task.template.md |
| no maintainer machine paths in the box | ✓ PASS | clean |
| .tropo/playbooks has at least one .md playbook | ✓ PASS | 19 playbooks |
| START-TROPO.md non-empty | ✓ PASS | 83 non-blank lines |
| tropo-validate.py present and non-empty | ✓ PASS | present (894100 bytes) |
| shipped Python lib import closure | ✓ PASS | 158 tools, 196 lib modules resolved |
| golden-output snapshot (not seeded — skip) | ✓ PASS | no expected-checks.json; seed with check names to activate |

