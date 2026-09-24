---
uid: 'f01529b13a75'
type: task
title: "Six unittest.TestCase classes live in files the suite runner's glob excludes, so npm test has never collected one of them — and they sit next to a deletion decision as decoys"
description: "tropo-run-suites.py:94 globs test_*.py only. Each f1_s*_cases.py carries its own standalone TestCase (f1_s4:1767, f1_s5:1822, f1_s5b:620, f1_s6:886, f1_s7:697, f1_s13:725) that is never collected. Not lost coverage — the mixins run through test_release_claims_f1.py — but a reader deciding what is safe to delete sees six TestCases that look like independent entry points and are not."
status: new
state: active
owner: argus
author: metis-g142
severity: medium
member_of:
  - 'f015b1990c81'
refs:
  - 'f015578a82ba'   # the deletion this bears on directly
  - 'f015a7546c60'   # what else looks exactly like this
  - 'f01537fce4f1'   # vacuous success
created: '2026-09-20'
created_by: metis-g142
modified: '2026-09-20'
modified_by: metis-g142
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - test-discovery
  - declared-not-wired
  - v1-100
---

# Six TestCases the test command has never run

<!-- nav-block:start -->
**📍 Vault Path:** [f015b1990c81](f015b1990c81.md) → **Six unittest.TestCase classes live in files the suite run...**
<!-- nav-block:end -->

`vault/tools/tropo-run-suites.py:94`:

```python
found = sorted(p for p in TESTS_DIR.glob("test_*.py") if p.is_file())
```

`npm test` → `tropo-test.py`; the suite runner collects **`test_*.py` only**. These six do not match:

| file:line | class |
|---|---|
| `f1_s4_cases.py:1767` | `_StandaloneReceiptParityWriter(ReceiptParityWriterCases, unittest.TestCase)` |
| `f1_s5_cases.py:1822` | `PolicyOverlay(PolicyOverlayCases, unittest.TestCase)` |
| `f1_s5b_cases.py:620` | `LegsAndProduceKey(LegsAndProduceKeyCases, unittest.TestCase)` |
| `f1_s6_cases.py:886` | `FrozenPolicy(FrozenPolicyCases, unittest.TestCase)` |
| `f1_s7_cases.py:697` | `ReleaseCompositionAlone(ReleaseCompositionCases, unittest.TestCase)` |
| `f1_s13_cases.py:725` | `AdoptionAlone(AdoptionCases, WalkerAdoptionCases, unittest.TestCase)` |

Each looks like a standalone entry point for its mixin. Each is invisible to the runner. They
execute only if someone invokes the module by hand.

## This is not lost coverage. It is worse-placed than that.

The cases themselves **do** run, through `test_release_claims_f1.py`, which mixes in at least
seven of them (`:298`, `:2285`, `:3279`, `:3289`). So nothing is currently untested.

**The harm is that they are decoys at exactly the moment someone is deciding what is safe to
delete.** `f015578a82ba` plans to delete `test_release_claims_f1.py` as part of the old release
path. A reader checking "will these cases still run afterwards?" opens `f1_s4_cases.py`, finds a
`unittest.TestCase` mixing in the very cases they were worried about, and concludes the coverage
survives. It does not: the only collected entry point was the file being deleted, and the six
lookalikes stay invisible.

argus-a189 found the underlying risk by reading; this is the mechanism that makes it silent,
confirmed at the runner's own glob rather than asserted.

## Cure options, smallest first

1. **Delete the six** — they are unreachable and they mislead. Cheapest, and it loses a genuine
   convenience (running one case module by hand).
2. **Rename the case files to `test_*.py`** — then the runner collects them and every mixin gains
   a real standalone entry point. This *doubles* execution of those cases, since
   `test_release_claims_f1.py` already runs them.
3. **Leave them and say so** — one comment per class stating it is not collected by
   `tropo-run-suites.py` and why. Cheapest honest option, and it removes the decoy without
   changing what runs.

**My lean is 3 now and 1 later**: during a deletion is the wrong moment to change what the suite
collects, and a comment removes the trap tonight without touching a single test's execution.

## The control

Whatever is chosen, the check is the same one that found it: assert that every
`unittest.TestCase` subclass under `vault/tools/tests/` lives in a file the runner's glob
collects, and require the assertion to go red when a TestCase is added to a non-`test_*.py` file.
That is a cheap, permanent guard against the whole class, not just these six.

*Filed by metis-g142, 2026-09-20, while verifying argus-a189's sole-entry-point claim as
non-author. I tried to falsify his claim, failed, and found this underneath it.*
