#!/usr/bin/env python3
"""Named controls for dev-spec f0152d36c336 (post-upgrade self-diagnostic). Talos T110, builder D1.

usage: python3 -B vault/tools/tests/acceptance_control_post_upgrade_diagnostic.py <case>
       python3 -B vault/tools/tests/acceptance_control_post_upgrade_diagnostic.py --list

Each case is one partial regression a real hand would make, placed in the CALLER, never in a
reader or instrument it calls: the flag's dispatch in tropo-compact-continue.py (phase 1), and
the diagnostic's own lib and command (phase 2). The run:

  1. copy the folders the classes read (COPIED) into a throwaway folder and run the case's class
     there unmutated: it must be green, or the control is not established;
  2. copy again, place the mutation exactly once in the copy, and print `CONTROL APPLIED:`;
  3. run the class on the mutated copy. It must go red BY ASSERTION (FAIL lines, no ERROR
     lines), and its output must carry every phrase the case names, phrases the unmutated run
     does not print: that is the proof the mutation was reached and changed the output.

The real tree is never edited, so there is nothing to restore; its tool's sha256 is read
before and after anyway, and the throwaway folder is removed on every exit, SIGTERM included.

Exit status, read by tropo-verify against `control_expect: fail`:
  * the class's own failing exit (1): caught, by assertion, for the named reason;
  * 0 with `MISSED`: the class stayed green with the mutation in place (tropo-verify: blind);
  * 9 with `CONTROL REFUSED:` (tropo-verify's refusal marker, read before the exit): the
    baseline was not green, the anchor did not place exactly once, the red was by error, a
    named phrase was missing or already in the baseline, or a signal stopped the run. A
    refusal is never evidence about the code.

This file is outside the runner's test_*.py glob on purpose: it is an instrument, not a suite.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TEST = "vault/tools/tests/test_post_upgrade_diagnostic.py"
CC = "vault/tools/tropo-compact-continue.py"
LIB = "vault/tools/lib/post_upgrade_diagnostic.py"
TOOL = "vault/tools/tropo-post-upgrade-diagnostic.py"
PROBE = "RecoveryReadersProbe"
#: What a case's class reads from the tree it runs in: its fixtures copy the tools and the
#: capsules, phase 2's base Studio also the schema, the kernel and requirements.txt, and AC1's
#: SHIP-AS-IS assertion reads the ROOT MANIFEST (b2e7d4a9) through lib/ship_verdict.
COPIED = ("vault/tools", "vault/capsules", "vault/schema", ".tropo", "requirements.txt",
          "vault/files/b2e7d4a9.md",
          # AC7 (phase 4): the update walk and the readers that name its Step 9 command.
          "vault/playbooks/166c07db.md", "vault/playbooks/supervised-studio-upgrade-f015d66283d0.md",
          "vault/playbooks/f01507606528.md",
          "vault/files/post-upgrade-machinery-acceptance-three-isolated-exercises-f015528c8005.md")
WALK = "vault/playbooks/166c07db.md"
GUARDS = "vault/tools/lib/build_guards.py"
RUNBOOK = "vault/playbooks/f01507606528.md"
CONCIERGE = ".tropo/concierge/activate.md"

_GUARD = ("    # Exercise C's adapter returns before every other path below (dev-spec f0152d36c336).\n"
          "    if args.probe_recovery_readers:\n"
          "        return probe_recovery_readers(args, parser)\n\n")
_TRIGGER = "    if args.print_trigger:\n        print(TRIGGER_LINE)\n        return 0\n"

CASES = {
    # The probe reads, then falls through into main's continuation, whose path fetches.
    "probe-falls-through": dict(file=CC, cls=PROBE,
        old="    if args.probe_recovery_readers:\n        return probe_recovery_readers(args, parser)\n",
        new="    if args.probe_recovery_readers:\n        probe_recovery_readers(args, parser)\n",
        phrases=["PatchedPathReached: PATCHED PATH REACHED: continue_session"]),
    # A call to the fetch path after the two readers, to report the clone beside them.
    "fetch-after-reading": dict(file=CC, cls=PROBE,
        old='    document["raised"] = raised\n',
        new='    document["raised"] = raised\n'
            '    document["git"] = git_state(root)  # report the clone beside the readers\n',
        phrases=["PatchedPathReached: PATCHED PATH REACHED: git_state"]),
    # The probe fetches first, as the continuation does before it reads.
    "fetch-before-reading": dict(file=CC, cls=PROBE,
        old='    raised = {}\n    try:\n        document["working_position"] = working_todo(root, owner)\n',
        new='    raised = {}\n    git_state(root)  # fresh, as the continuation is before it reads\n'
            '    try:\n        document["working_position"] = working_todo(root, owner)\n',
        phrases=["PatchedPathReached: PATCHED PATH REACHED: git_state"]),
    # The probe saves its result for the next reader: a state file in the Studio.
    "probe-writes-state-file": dict(file=CC, cls=PROBE,
        old="    print(json.dumps(document, indent=2, sort_keys=True))\n    return 1 if raised else 0\n",
        new="    (root / JOURNAL_REL).mkdir(parents=True, exist_ok=True)\n"
            '    (root / JOURNAL_REL / "last-probe.json").write_text(json.dumps(document), '
            'encoding="utf-8")\n'
            "    print(json.dumps(document, indent=2, sort_keys=True))\n    return 1 if raised else 0\n",
        phrases=[".tropo-studio/compact-continue/last-probe.json",
                 "found: the probe changed non-observational bytes"]),
    # working_position re-built from the keys the battery checks, not the reader's own dict.
    "rebuilt-working-position": dict(file=CC, cls=PROBE,
        old='        document["working_position"] = working_todo(root, owner)\n',
        new='        todo = working_todo(root, owner)\n'
            '        document["working_position"] = {key: todo.get(key) for key in\n'
            '                                         ("outcome", "uid", "items", "open_count")}\n',
        phrases=["found: working_position is not working_todo's own dict"]),
    # bound_drained fed from a real read (the owner's own born row), not the battery's fixture.
    "bound-from-real-born-row": dict(file=CC, cls=PROBE,
        old='    fixture_born = {"known": True, "born_at": when, "born_at_text": when.strftime(form)}\n',
        new="    fixture_born = born_row(root, owner, None)  # the owner's real birth\n",
        phrases=["'withheld': {'overflow': 2}",
                 "PatchedPathReached: PATCHED PATH REACHED: born_row"]),
    # One reader's exception swallowed into a named unavailable, as a recovery path would.
    "swallow-reader-exception": dict(file=CC, cls=PROBE,
        old='        raised["working_todo"] = f"{type(exc).__name__}: {exc}"\n',
        new='        document["working_position"] = {"status": "unavailable", "items": [],\n'
            '                                        "why": f"{type(exc).__name__}: {exc}"}\n',
        phrases=["working_todo raised and the probe exited 0"]),
    # A reader that raised is named in the JSON, and the exit is 0 anyway.
    "raised-exits-zero": dict(file=CC, cls=PROBE,
        old="    return 1 if raised else 0\n",
        new="    return 0  # the JSON names what raised\n",
        phrases=["working_todo raised and the probe exited 0",
                 "bound_drained raised and the probe exited 0"]),
    # --agent absent accepted: working_todo names a missing slug itself, so why refuse.
    "agent-absent-accepted": dict(file=CC, cls=PROBE,
        old="    if not owner.strip():\n",
        new="    if False:  # working_todo names a missing slug itself\n",
        phrases=["0 != 2 : accepted a probe with no --agent", "(args=())"]),
    # The partial form: an empty --agent refused, a blank one accepted.
    "blank-agent-accepted": dict(file=CC, cls=PROBE,
        old="    if not owner.strip():\n",
        new="    if not owner:\n",
        phrases=["0 != 2 : accepted a probe with no --agent", "(args=('--agent', '   '))"]),
    # An unreadable list reads found: the list exists, so it was "found".
    "unreadable-reads-found": dict(file=CC, cls=PROBE,
        old='    document["raised"] = raised\n',
        new='    if (document["working_position"] or {}).get("uid"):\n'
            '        document["working_position"]["outcome"] = "found"  # the list exists\n'
            '    document["raised"] = raised\n',
        phrases=["one appended 'not-json' line read as 'found'"]),
    # The guard placed after --print-trigger, like the flags before it.
    "guard-after-print-trigger": dict(file=CC, cls=PROBE,
        old=_GUARD + _TRIGGER,
        new=_TRIGGER + _GUARD,
        phrases=["--print-trigger: stdout is not exactly one JSON object"]),
    # The continuation's selectors let through beside the probe and silently ignored.
    "beside-ignores-selectors": dict(file=CC, cls=PROBE,
        old='    own = {"probe_recovery_readers", "agent", "json", "studio"}\n',
        new='    own = {"probe_recovery_readers", "agent", "json", "studio", "generation", '
            '"activation_run"}\n',
        phrases=["--generation ran beside the probe", "--activation-run ran beside the probe"]),
    # Talos T110's survivors of phase 1, his mutations byte for byte (scripts/mutants_d1.py).
    # MD12: the guard fires only beside --json; without it the flag falls into the continuation.
    "md12-guard-needs-json": dict(file=CC, cls=PROBE,
        old="    if args.probe_recovery_readers:\n        return probe_recovery_readers(args, parser)",
        new="    if args.probe_recovery_readers and args.json:\n"
            "        return probe_recovery_readers(args, parser)",
        phrases=["PatchedPathReached: PATCHED PATH REACHED: continue_session"]),
    # MD9: a root that is not a Studio is read instead of refused.
    "md9-non-studio-read": dict(file=CC, cls=PROBE,
        old="    except ContinueRefusal as exc:\n        return refuse(str(exc))\n\n"
            "    # The battery's synthetic fixture",
        new="    except ContinueRefusal as exc:\n        root = Path(args.studio or '.')\n\n"
            "    # The battery's synthetic fixture",
        phrases=["0 != 2 : a root with no vault/ was read"]),
    # MD11: the beside-check compares truthiness, so a flag given '' passes.
    "md11-beside-truthiness": dict(file=CC, cls=PROBE,
        old="if dest not in own and value != parser.get_default(dest))",
        new="if dest not in own and value)",
        phrases=["0 != 2 : --generation '' ran beside the probe",
                 "0 != 2 : --activation-run '' ran beside the probe"]),

    # ---- Step A phase 2: the tool and its lib. The spec's named controls first. ----
    # AC1: exercise C done in process, the shape C had in v0.1: import the reader, read the copy.
    "inline-check": dict(file=LIB, cls="PrimitivesAreShippedInstruments",
        old='("C", lambda: exercise_c(ctx, a, PROBE_OWNER)),',
        new='("C", lambda: _result("C", PASS if __import__("lib.list_rows", fromlist=["working_list"])'
            '.working_list(ctx.copy, PROBE_OWNER)["outcome"] == "found" else FAIL, None, '
            '"read in process", [])),',
        phrases=["'C': 0"]),
    # AC3: the overall verdict folds only the last primitive's.
    "last-primitive-wins": dict(file=LIB, cls="OneDeterministicVerdict",
        old="    verdicts = list(verdicts)\n",
        new="    verdicts = list(verdicts)[-1:]\n",
        phrases=["A failed and the run read PASS"]),
    # AC4: the boundary is printed on PASS only.
    "boundary-on-pass-only": dict(file=LIB, cls="BoundaryOnEveryVerdict",
        old="    lines.append(f\"BOUNDARY: {receipt['boundary']}\")\n",
        new="    if receipt[\"verdict\"] == PASS:\n"
            "        lines.append(f\"BOUNDARY: {receipt['boundary']}\")\n",
        phrases=["FAIL: stdout does not carry the boundary",
                 "UNAVAILABLE: stdout does not carry the boundary"]),
    # AC5: B's empty array on the seeded run reads as a pass.
    "empty-means-pass": dict(file=LIB, cls="BatteryExercisesAsWritten",
        old='return _result("B", FAIL, None, "an empty array on this seeded run", runs)',
        new='return _result("B", PASS, None, "an empty array on this seeded run", runs)',
        phrases=[" : an empty array on this seeded run"]),
    # AC6: the children inherit the parent's whole environment.
    "inherit-env": dict(file=LIB, cls="ChildEnvironmentScrubbed",
        old="    env = {k: v for k, v in parent.items()\n"
            "           if not k.startswith(ENV_DROP_PREFIXES) and k not in ENV_DROP}\n",
        new="    env = dict(parent)\n",
        phrases=["GIT_DIR reached a child"]),
    # AC2's (and AC9's) named control: exercise A runs with the live Studio as cwd, one cwd
    # forgotten. The live inventory FAILs naming the minted list (phase 2 aimed it at
    # BatteryExercisesAsWritten's test-side tree compare, before the inventory existed).
    "exercise-in-live": dict(file=LIB, cls="LiveStudioUntouched",
        old="                a = exercise_a(ctx, chosen, PROBE_OWNER)\n",
        new="                a = exercise_a(_Context(studio, env, limits), chosen, PROBE_OWNER)\n",
        phrases=["changed in the live Studio:", "vault/lists/"]),

    # ---- partial regressions of the other behaviours this phase adds ----
    # The timed-out primitive is killed by pid, not by its process group.
    "kill-one-pid": dict(file=LIB, cls="OneDeterministicVerdict",
        old="                os.killpg(proc.pid, signal.SIGKILL)   # the whole process group, not one pid\n",
        new="                proc.kill()   # the whole process group, not one pid\n",
        phrases=["not less than 20"]),
    # An outward symlink is kept in the copy.
    "outward-link-kept": dict(file=LIB, cls="ChildEnvironmentScrubbed",
        old="            if target == root or target.startswith(root + os.sep):\n                continue\n",
        new="            if True:\n                continue\n",
        phrases=["'vault/files/outward-link.md'"]),
    # The copy follows symlinks: a dangling one then refuses the whole copy.
    "copy-follows-links": dict(file=LIB, cls="ChildEnvironmentScrubbed",
        old="    shutil.copytree(str(studio), str(copy), symlinks=True,\n",
        new="    shutil.copytree(str(studio), str(copy), symlinks=False,\n",
        phrases=["'copy-refused')"]),
    # With no --as, the first of several unified entries is taken as the actor.
    "actor-first-of-many": dict(file=LIB, cls="ChildEnvironmentScrubbed",
        old="        if len(candidates) != 1:\n",
        new="        if not candidates:\n",
        phrases=["None != 'actor-unresolved'"]),
    # Talos T110's phase-2 survivors, his mutations byte for byte (scripts/mutants_d2.py).
    # MP2: B passes on any event that names a work uid, not one about the list.
    "mp2-b-any-work": dict(file=LIB, cls="BatteryExercisesAsWritten",
        old='e["data"].get("work") == uid), None)',
        new='e["data"].get("work") is not None), None)',
        phrases=["B read PASS"]),
    # MP6: node_modules is copied.
    "mp6-node-modules-copied": dict(file=LIB, cls="ChildEnvironmentScrubbed",
        old='COPY_IGNORE = (".git", "node_modules")',
        new='COPY_IGNORE = (".git",)',
        phrases=["'vault/files/vendored/node_modules'"]),
    # MP9: IMPORTS passes a nonzero exit.
    "mp9-imports-nonzero-passes": dict(file=LIB, cls="PrimitivesAreShippedInstruments",
        old='    if record["exit"] != 0:\n        return _result("IMPORTS", FAIL, None, f"exited {record[\'exit\']}", runs)',
        new='    if False:\n        return _result("IMPORTS", FAIL, None, f"exited {record[\'exit\']}", runs)',
        phrases=["IMPORTS read PASS on exit 1"]),
    # MP10: PREFLIGHT passes exit 1.
    "mp10-preflight-exit-1-passes": dict(file=LIB, cls="PrimitivesAreShippedInstruments",
        old='    if record["exit"] == 0:\n        return _result("PREFLIGHT", PASS',
        new='    if record["exit"] in (0, 1):\n        return _result("PREFLIGHT", PASS',
        phrases=["PREFLIGHT read PASS on exit 1"]),
    # An entry with `party_uid: null` (the box's Po) counts as carrying one: two candidates.
    "null-party-counts": dict(file=LIB, cls="ChildEnvironmentScrubbed",
        old="        if slug and party and is_governed_uid_shape(party.group(1).strip(\"'\\\"\")):\n",
        new="        if slug and party:\n",
        phrases=["(None, False) != ('upgrade-probe-actor', True)"]),
    # SUBSTRATE's YELLOW (warnings carried) reads as a failure.
    "yellow-reads-fail": dict(file=LIB, cls="PrimitivesAreShippedInstruments",
        old='out = _result("SUBSTRATE", PASS, None, f"YELLOW: {counts}", runs,',
        new='out = _result("SUBSTRATE", FAIL, None, f"YELLOW: {counts}", runs,',
        phrases=["'FAIL' != 'PASS'"]),
    # NOT INITIALIZED is no longer named; it falls through to an unnamed no-verdict.
    "not-initialized-unnamed": dict(file=LIB, cls="OneDeterministicVerdict",
        old='    if doc is not None and doc.get("status") == "not-initialized":\n',
        new="    if False:\n",
        phrases=["('UNAVAILABLE', None) != ('UNAVAILABLE', 'not-initialized')"]),
    # An occupied probe owner is ignored and A writes beside someone's working list.
    "owner-occupancy-ignored": dict(file=LIB, cls="BatteryExercisesAsWritten",
        old='    if state == "occupied":\n        return setup, actor, "probe-owner-occupied"\n',
        new='    if False:\n        return setup, actor, "probe-owner-occupied"\n',
        phrases=["!= ('UNAVAILABLE', 'probe-owner-occupied')"]),
    # Exit 3 (the row written, its event NOT recorded) is tolerated as a pass.
    "exit-3-tolerated": dict(file=LIB, cls="BatteryExercisesAsWritten",
        old='        if record["exit"] != 0:\n            meaning = ',
        new='        if record["exit"] not in (0, 3):\n            meaning = ',
        phrases=["!= ('FAIL', 3)"]),
    # C's bounded counts are no longer compared.
    "bound-unchecked": dict(file=LIB, cls="BatteryExercisesAsWritten",
        old='    if bound.get("withheld") != {"history": 1, "overflow": 1}:\n',
        new="    if False:\n",
        phrases=["'PASS' != 'FAIL'"]),
    # A missing adapter flag reads as a C failure instead of instrument-absent.
    "missing-flag-reads-fail": dict(file=LIB, cls="BatteryExercisesAsWritten",
        old='    if first["exit"] == 2 and _json_object(first["stdout"]) is None:\n',
        new="    if False:\n",
        phrases=["('FAIL', None) != ('UNAVAILABLE', 'instrument-absent')"]),
    # B and C after an UNAVAILABLE A drop A's reason.
    "after-a-reason-dropped": dict(file=LIB, cls="BatteryExercisesAsWritten",
        old='    reason = a["reason"] if a["verdict"] == UNAVAILABLE else None\n',
        new="    reason = None\n",
        phrases=["('B', 'UNAVAILABLE', None)"]),
    # The bytecode pin is dropped: the diagnostic's own imports cache into the live Studio.
    "bytecode-pin-dropped": dict(file=TOOL, cls="ChildEnvironmentScrubbed",
        old="sys.dont_write_bytecode = True\n",
        new="sys.dont_write_bytecode = False\n",
        phrases=["['vault/tools/lib/__pycache__"]),
    # A receipt inside the Studio tree is accepted.
    "receipt-inside-accepted": dict(file=TOOL, cls="OneDeterministicVerdict",
        old="        if _inside(receipt_path, studio):\n",
        new="        if False:\n",
        phrases=["receipt inside: exit 0"]),

    # A scratch folder (TMPDIR) inside the Studio is accepted.
    "tmpdir-inside-accepted": dict(file=TOOL, cls="OneDeterministicVerdict",
        old="    if _inside(scratch_parent, studio):\n",
        new="    if False:\n",
        phrases=["a scratch folder inside the Studio: exit 3"]),

    # ---- Step A phase 3: AC2, the live inventory. Each a partial regression of the lib. ----
    # The inventory follows a symlink and hashes its target.
    "inventory-follows-symlinks": dict(file=LIB, cls="LiveStudioUntouched",
        old="            if os.path.islink(path):\n                files[rel] = {\"link\": os.readlink(path)}\n"
            "                continue\n            if not os.path.isfile(path):\n",
        new="            if not os.path.isfile(path):\n",
        phrases=["changed in the live Studio: vault/files/outward-link.md"]),
    # The inventory includes the Rule-16 observational paths.
    "inventory-includes-observational": dict(file=LIB, cls="LiveStudioUntouched",
        old="    return tool_log.is_observational(rel + \"/\" if directory else rel)\n",
        new="    return False\n",
        phrases=["changed in the live Studio: .tropo-studio/tool-log/"]),
    # The inventory includes node_modules.
    "inventory-includes-node-modules": dict(file=LIB, cls="LiveStudioUntouched",
        old="    if name in COPY_IGNORE:\n        return True\n",
        new="    if name == \".git\":\n        return True\n",
        phrases=["changed in the live Studio: node_modules/left-pad/index.js"]),
    # The inventory includes .git.
    "inventory-includes-git": dict(file=LIB, cls="LiveStudioUntouched",
        old="    if name in COPY_IGNORE:\n        return True\n",
        new="    if name == \"node_modules\":\n        return True\n",
        phrases=["changed in the live Studio: .git/fixture-mid-run"]),
    # An append to the diagnostic's OWN stream is let through as an INFO.
    "own-stream-as-info": dict(file=LIB, cls="LiveStudioUntouched",
        old="            elif rel == own:\n",
        new="            elif False:\n",
        phrases=["the own stream's append read PASS"]),
    # With no resolved actor, a stream append is read as a sibling's INFO.
    "no-actor-as-info": dict(file=LIB, cls="LiveStudioUntouched",
        old="            if party is None:\n",
        new="            if False:\n",
        phrases=["with no resolved actor the append read PASS"]),
    # The append check accepts any growth, a rewrite included (no prefix test).
    "append-accepts-rewrite": dict(file=LIB, cls="LiveStudioUntouched",
        old="    return hashlib.sha256(head).hexdigest() == before[\"sha256\"]\n",
        new="    return True\n",
        phrases=["the rewritten stream read PASS"]),
    # The second pass is never taken: the before-inventory is compared with itself.
    "missing-second-pass": dict(file=LIB, cls="LiveStudioUntouched",
        old="        after = take_inventory(studio)\n",
        new="        after = before\n",
        phrases=["a byte change to the index read PASS"]),
    # The scratch root is cleaned only when the live Studio did not FAIL.
    "copy-not-cleaned-on-fail": dict(file=LIB, cls="LiveStudioUntouched",
        old="        shutil.rmtree(str(scratch), ignore_errors=True)\n        timed(\"cleanup\", mark)\n",
        new="        if receipt.get(\"inventory\", {}).get(\"verdict\") != FAIL:\n"
            "            shutil.rmtree(str(scratch), ignore_errors=True)\n        timed(\"cleanup\", mark)\n",
        phrases=["git-own: the scratch root is still there"]),
    # The LIVE STUDIO line is not printed: a live-Studio FAIL shows six PASS lines and FAIL.
    "live-line-dropped": dict(file=LIB, cls="BoundaryOnEveryVerdict",
        old="    if live.get(\"verdict\") not in (None, PASS):\n",
        new="    if False:\n",
        phrases=["POST-UPGRADE DIAGNOSTIC: FAIL (exit 1)"]),
    # One per new receipt field, dropped.
    "drop-inventory-scope": dict(file=LIB, cls="LiveStudioUntouched",
        old="            \"scope\": INVENTORY_SCOPE, \"excluded_names\": list(COPY_IGNORE),\n",
        new="            \"excluded_names\": list(COPY_IGNORE),\n",
        phrases=["None != 'every regular file under the live Studio"]),
    "drop-excluded-names": dict(file=LIB, cls="LiveStudioUntouched",
        old="            \"scope\": INVENTORY_SCOPE, \"excluded_names\": list(COPY_IGNORE),\n",
        new="            \"scope\": INVENTORY_SCOPE,\n",
        phrases=["None != ['.git', 'node_modules']"]),
    "drop-excluded-observational-paths": dict(file=LIB, cls="LiveStudioUntouched",
        old="            \"excluded_observational_paths\": list(tool_log.OBSERVATIONAL_PATHS),\n",
        new="",
        phrases=["None != ['.tropo-studio/tool-log/'"]),
    "drop-before-sha256": dict(file=LIB, cls="LiveStudioUntouched",
        old="\"before_sha256\": inventory_digest(before), \"after_sha256\": inventory_digest(after),",
        new="\"after_sha256\": inventory_digest(after),",
        phrases=["(True, False) != (False, False)"]),
    "drop-after-sha256": dict(file=LIB, cls="LiveStudioUntouched",
        old="\"before_sha256\": inventory_digest(before), \"after_sha256\": inventory_digest(after),",
        new="\"before_sha256\": inventory_digest(before),",
        phrases=["(False, True) != (False, False)"]),
    "drop-file-counts": dict(file=LIB, cls="LiveStudioUntouched",
        old="            \"file_count_before\": len(before), \"file_count_after\": len(after),\n",
        new="",
        phrases=["file_count_before None != the spec's scope"]),
    "drop-changed": dict(file=LIB, cls="LiveStudioUntouched",
        old="    return {\"verdict\": verdict, \"reason\": reason, \"detail\": detail, \"changed\": changed,\n",
        new="    return {\"verdict\": verdict, \"reason\": reason, \"detail\": detail,\n",
        phrases=["Lists differ: [] != ['vault/events/streams/"]),
    "drop-info-stream-appends": dict(file=LIB, cls="LiveStudioUntouched",
        old="            \"info_stream_appends\": appends, \"own_stream\": own, \"own_stream_why\": own_why}\n",
        new="            \"own_stream\": own, \"own_stream_why\": own_why}\n",
        phrases=["Lists differ: [] != ['vault/events/streams/"]),
    "drop-own-stream": dict(file=LIB, cls="LiveStudioUntouched",
        old="            \"info_stream_appends\": appends, \"own_stream\": own, \"own_stream_why\": own_why}\n",
        new="            \"info_stream_appends\": appends, \"own_stream_why\": own_why}\n",
        phrases=["(None, '0f0f0f0f0f0f')"]),
    "drop-phases": dict(file=LIB, cls="LiveStudioUntouched",
        old="        \"phases\": phases,\n",
        new="",
        phrases=["Lists differ: [] != ['inventory-before'"]),
    "drop-primitive-seconds": dict(file=LIB, cls="LiveStudioUntouched",
        old="            primitive[\"seconds\"] = round(sum(r[\"seconds\"] for r in primitive[\"runs\"]), 3)\n",
        new="            pass\n",
        phrases=["no duration on ['A'"]),
    # -- Phase 4: Talos T110's inventory survivors (his mutants_d3.py strings, byte for byte),
    # and the folder links.
    # MV8: a removed live file is not a difference.
    "mv8-removed-not-a-difference": dict(file=LIB, cls="LiveStudioUntouched",
        old="        if old == new:\n            continue\n        kind =",
        new="        if old == new or new is None:\n            continue\n        kind =",
        phrases=["removed-mid-run.md read None"]),
    # MV9: any file under the streams folder can be an append (the .jsonl suffix dropped).
    "mv9-streams-any-suffix": dict(file=LIB, cls="LiveStudioUntouched",
        old="if rel.startswith(STREAMS_PREFIX) and rel.endswith(\".jsonl\") and _append_only",
        new="if rel.startswith(STREAMS_PREFIX) and _append_only",
        phrases=["NOTES.txt grew and read PASS"]),
    # MV10: any .jsonl anywhere can be an append (the streams prefix dropped).
    "mv10-any-jsonl-appends": dict(file=LIB, cls="LiveStudioUntouched",
        old="if rel.startswith(STREAMS_PREFIX) and rel.endswith(\".jsonl\") and _append_only",
        new="if rel.endswith(\".jsonl\") and _append_only",
        phrases=["an append to vault/00-index.jsonl read PASS"]),
    # MV11: an unreadable live file is skipped without a word.
    "mv11-unreadable-skipped": dict(file=LIB, cls="LiveStudioUntouched",
        old="                files[rel] = {\"unreadable\": type(exc).__name__}",
        new="                pass",
        phrases=["unreadable-mid-run.md after the chmod: removed None"]),
    # The walk follows folder links (the link branch dropped, followlinks on).
    "folder-links-followed": dict(file=LIB, cls="LiveStudioUntouched",
        old="    for dirpath, dirnames, filenames in os.walk(root):\n        kept = []\n"
            "        for name in dirnames:\n            path = os.path.join(dirpath, name)\n"
            "            rel = os.path.relpath(path, root).replace(os.sep, \"/\")\n"
            "            if _left_out(name, rel, directory=True):\n                continue\n"
            "            if os.path.islink(path):\n                files[rel] = {\"link\": os.readlink(path)}\n"
            "                continue\n            kept.append(name)\n",
        new="    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):\n        kept = []\n"
            "        for name in dirnames:\n            path = os.path.join(dirpath, name)\n"
            "            rel = os.path.relpath(path, root).replace(os.sep, \"/\")\n"
            "            if _left_out(name, rel, directory=True):\n                continue\n"
            "            kept.append(name)\n",
        phrases=["through a folder link: ['fixture-links/"]),
    # A folder link is neither followed nor recorded (its branch dropped): a retarget goes unseen.
    "folder-links-unrecorded": dict(file=LIB, cls="LiveStudioUntouched",
        old="                continue\n            if os.path.islink(path):\n"
            "                files[rel] = {\"link\": os.readlink(path)}\n                continue\n"
            "            kept.append(name)\n",
        new="                continue\n            kept.append(name)\n",
        phrases=["fixture-links/inward retargeted read None"]),
    # -- Phase 4, AC7: the caller is the walk's Step 9 text.
    # The spec's: Step 9 prints a flag the tool lacks.
    "walk-names-missing-flag": dict(file=WALK, cls="UpgradeWalkCallsIt",
        old="python3 vault/tools/tropo-post-upgrade-diagnostic.py --as <slug> --receipt "
            "\"$STAGING/diagnostic-receipt.json\"\n",
        new="python3 vault/tools/tropo-post-upgrade-diagnostic.py --as <slug> --receipt "
            "\"$STAGING/diagnostic-receipt.json\" --strict\n",
        phrases=["lacks: ['--strict']"]),
    # A second step whose heading begins '## Step 9' (a duplicate step).
    "walk-step-9-duplicated": dict(file=WALK, cls="UpgradeWalkCallsIt",
        old="owner-edit warning and the receipt and history checks all stand.\n",
        new="owner-edit warning and the receipt and history checks all stand.\n\n"
            "## Step 9 — Run the self-diagnostic\n\nRun the diagnostic as well.\n",
        phrases=["'## Step 9': 2"]),
    # -- Phase 4, AC8: the caller of the box's diagnostic is the gate's verifier in build_guards.
    # The spec's: exit 3 (UNAVAILABLE) maps to pass.
    "gate-passes-unavailable": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    (\"UNAVAILABLE\", 3): DIAGNOSTIC_COULD_NOT_RUN,\n",
        new="    (\"UNAVAILABLE\", 3): DIAGNOSTIC_PASS,\n",
        phrases=["an UNAVAILABLE diagnostic read pass at the gate"]),
    # Exit 1 (FAIL) maps to pass.
    "gate-passes-fail": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    (\"FAIL\", 1): DIAGNOSTIC_REFUSED,\n",
        new="    (\"FAIL\", 1): DIAGNOSTIC_PASS,\n",
        phrases=["a FAIL diagnostic read pass"]),
    # The gate passes once the copy is initialized, never running the diagnostic.
    "gate-never-runs-diagnostic": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    actor.write_text(POST_UPGRADE_FIXTURE_ACTOR_TEXT, encoding=\"utf-8\")\n",
        new="    actor.write_text(POST_UPGRADE_FIXTURE_ACTOR_TEXT, encoding=\"utf-8\")\n"
            "    return (DIAGNOSTIC_PASS, [])\n",
        phrases=["None != 'POST-UPGRADE DIAGNOSTIC: PASS (exit 0)'"]),
    # Genesis runs on the box itself instead of the copy.
    "gate-genesis-in-box": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="                 \"--apply\", \"--vault-path\", str(copy)], cwd=str(copy), timeout=600)\n"
            "    evidence[\"genesis_exit\"]",
        new="                 \"--apply\", \"--vault-path\", str(box)], cwd=str(box), timeout=600)\n"
            "    evidence[\"genesis_exit\"]",
        phrases=["box-pass: the gate changed the box"]),
    # The fixture actor planted with a null party uid (a typo in the contract's file).
    "gate-actor-wrong": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="POST_UPGRADE_FIXTURE_ACTOR_TEXT = \"---\\nagent: upgrade-probe-actor\\nparty_uid: 0f0f0f0f0f0f\\n---\\n\"\n",
        new="POST_UPGRADE_FIXTURE_ACTOR_TEXT = \"---\\nagent: upgrade-probe-actor\\nparty_uid: null\\n---\\n\"\n",
        phrases=["A UNAVAILABLE [actor-unresolved]"]),
    # The new verifier's text lands inside the slice test_box_self_test_three_outcomes reads.
    "gate-verifier-in-the-slice": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="def box_self_test_on_initialized_copy(build_dir)",
        new="def post_upgrade_diagnostic_on_initialized_copy_draft():\n    return None\n\n\n"
            "def box_self_test_on_initialized_copy(build_dir)",
        phrases=["not less than"]),
    # -- Phase 5: Talos T110's survivors at 427f61332 (mutants_d4.py strings, byte for byte),
    # each pinned in ReleaseGateRunsIt or UpgradeWalkCallsIt.
    "mg4-unknown-pair-passes": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="(receipt.get(\"verdict\"), run.returncode),\n                                       DIAGNOSTIC_COULD_NOT_RUN)",
        new="(receipt.get(\"verdict\"), run.returncode),\n                                       DIAGNOSTIC_PASS)",
        phrases=["receipt MAYBE with exit 0 read pass"]),
    "mg5-exit-ignored": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="_DIAGNOSTIC_OUTCOMES.get((receipt.get(\"verdict\"), run.returncode),",
        new="_DIAGNOSTIC_OUTCOMES.get((receipt.get(\"verdict\"), {\"PASS\": 0, \"FAIL\": 1, "
            "\"UNAVAILABLE\": 3}.get(receipt.get(\"verdict\"))),",
        phrases=["receipt FAIL with exit 0 read refused"]),
    "mg6-pass-without-line": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    if outcome == DIAGNOSTIC_PASS and evidence[\"verdict_line\"] is None:",
        new="    if False:",
        phrases=["a PASS with no verdict line read pass"]),
    "mg7-changed-box-accepted": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    if box_after != box_before:",
        new="    if False:",
        phrases=["box changed (added) read pass"]),
    "mg8-digest-ignores-bytes": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="                    body = hashlib.sha256(handle.read()).hexdigest()",
        new="                    body = \"\"",
        phrases=["box changed (bytes) read pass"]),
    "mg12-identity-unchecked": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    if init.returncode != 0 or not identity:",
        new="    if init.returncode != 0:",
        phrases=["genesis without identity read refused"]),
    "mg13-shipped-actor-accepted": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    if (box / POST_UPGRADE_FIXTURE_ACTOR_REL).exists():",
        new="    if False:",
        phrases=["a box shipping the fixture actor read pass"]),
    "mg14-no-tool-labelled-pass": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        # Re-anchored with the walk-keyed applicability cure: the refusal is now the last branch under `if not tool.is_file()`.
        old="        return (DIAGNOSTIC_REFUSED,\n                [\"%s not found in the built box",
        new="        return (DIAGNOSTIC_PASS,\n                [\"%s not found in the built box",
        phrases=["box-no-tool: outcome pass"]),
    "mg15-crash-passes": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="        outcome, problems = DIAGNOSTIC_COULD_NOT_RUN, [\n"
            "            \"the post-upgrade diagnostic gate could not run",
        new="        outcome, problems = DIAGNOSTIC_PASS, [\n"
            "            \"the post-upgrade diagnostic gate could not run",
        # The outcome reads pass but still carries its problem, so the registry's
        # _problems_outcome reads the timeout as REFUSED: no longer could-not-run.
        phrases=["a diagnostic past its timeout read refused"]),
    "mg16-no-receipt-passes": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="        return (DIAGNOSTIC_COULD_NOT_RUN,\n                [\"the diagnostic wrote no readable receipt",
        new="        return (DIAGNOSTIC_PASS,\n                [\"the diagnostic wrote no readable receipt",
        phrases=["no receipt read refused"]),
    "mg17-copy-follows-links": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        old="    shutil.copytree(box, copy, symlinks=True)\n    init = _run(",
        new="    shutil.copytree(box, copy, symlinks=False)\n    init = _run(",
        phrases=["the box with folder links read operational-error"]),
    # ---- the walk-keyed applicability cure (the AC10 diagnosis of a4be25094; Metis 677) ----
    "mg18-walk-read-dropped": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        # Always assume the walk names the command: a release that predates the diagnostic is refused on a premise never read.
        old="        names, why = update_walk_names_diagnostic(box)\n",
        new="        names, why = (True, \"the walk is assumed to name it\")\n",
        phrases=["a box whose own walk does not name the diagnostic read refused"]),
    "mg19-unreadable-walk-waived": dict(file=GUARDS, cls="ReleaseGateRunsIt",
        # A walk the gate could not read is waived as not applicable instead of reading could-not-run.
        old="        if names is None:\n            return (DIAGNOSTIC_COULD_NOT_RUN, [why], evidence)\n",
        new="        if names is None:\n            names = False\n",
        phrases=["a walk the gate could not read read pass"]),
    "mg20-not-applicable-blocks": dict(file="vault/tools/tropo-release-preflight.py", cls="ReleaseGateRunsIt",
        # The registry reads not-applicable as an operational error, so the build phase stops on a release the diagnostic does not apply to.
        old="        return GateOutcome(gate_id=\"build-box-post-upgrade-diagnostic\", verdict=VERDICT_PASS,\n"
            "                           detail=\"not applicable: \"",
        new="        return GateOutcome(gate_id=\"build-box-post-upgrade-diagnostic\", verdict=VERDICT_ERROR,\n"
            "                           detail=\"not applicable: \"",
        phrases=["a box whose own walk does not name the diagnostic read operational-error"]),
    "md9-path-selection-a-and-b": dict(file=RUNBOOK, cls="UpgradeWalkCallsIt",
        old="It runs exercises **A, B and C** on its own disposable copy",
        new="It covers exercises **A and B** on its own disposable copy",
        phrases=["the path-selection bullet says 'A and B' again"]),
    "md12-c-not-covered-again": dict(file=RUNBOOK, cls="UpgradeWalkCallsIt",
        old="It runs exercises **A, B and C** on its own disposable copy",
        new="It covers exercises **A and B** on its own disposable copy; the receipt names "
            "**C as not covered**",
        phrases=["the path-selection bullet no longer says 'A, B and C'"]),
    "md13-composition-note-a-and-b": dict(file=RUNBOOK, cls="UpgradeWalkCallsIt",
        old="owns the automation of A, B and C",
        new="owns A-and-B automation",
        phrases=["the composition note says 'A-and-B' again"]),
    "md11-approval-summary-flag": dict(file=CONCIERGE, cls="UpgradeWalkCallsIt",
        old="--as <slug> --receipt \"$STAGING/diagnostic-receipt.json\"` runs the three exercises",
        new="--as <slug> --out \"$STAGING/diagnostic-receipt.json\"` runs the three exercises",
        phrases=["activate.md prints flags the tool's --help lacks: ['--out']"]),
    # Mine, for the two places mutants_d4 does not reach: the exercise-C section, the intro.
    "runbook-exercise-c-unsourced": dict(file=RUNBOOK, cls="UpgradeWalkCallsIt",
        old="it reads the same two readers through `tropo-compact-continue.py --probe-recovery-readers`",
        new="it reads the same two readers",
        phrases=["the exercise-C section no longer says '--probe-recovery-readers'"]),
    "runbook-intro-a-and-b": dict(file=RUNBOOK, cls="UpgradeWalkCallsIt",
        old="automates exercises A, B and C where the tool shipped",
        new="automates exercises A and B where the tool shipped",
        phrases=["the intro says 'A and B' again"]),
    # -- Phase 5b: a hung primitive is stopped with the run (GateStopsAHungDiagnostic).
    # Talos's: the gate back on the shared _run, which kills only the pid it started.
    "gate-kills-only-the-pid": dict(file=GUARDS, cls="GateStopsAHungDiagnostic",
        old="        run = _run_own_session([\"python3\", str(copy / POST_UPGRADE_DIAGNOSTIC_REL),",
        new="        run = _run([\"python3\", str(copy / POST_UPGRADE_DIAGNOSTIC_REL),",
        phrases=["processes of the hung primitive outlived the gate: ["]),
    # The diagnostic installs no SIGTERM/SIGINT handler (the signal's default action instead).
    "diagnostic-ignores-interruption": dict(file=LIB, cls="GateStopsAHungDiagnostic",
        old="            previous[signum] = signal.signal(signum, _on_interrupt)\n",
        new="            previous[signum] = signal.getsignal(signum)\n",
        # SIGTERM's default kills the diagnostic and leaves its primitive; SIGINT's raises
        # KeyboardInterrupt, which still kills the primitive's group but writes no receipt.
        phrases=["processes of the hung primitive outlived the gate: [",
                 "the interrupted diagnostic exited -2"]),
    # The diagnostic is interrupted but leaves the running primitive's group alone.
    "interruption-spares-the-primitive": dict(file=LIB, cls="GateStopsAHungDiagnostic",
        old="            _kill_group(proc)\n            raise\n",
        new="            raise\n",
        phrases=["processes of the hung primitive outlived the gate: ["]),
    # -- Phase 6: the three test holes A213's mutation pass found at 0e4e22bcb (Talos T112).
    # DI1: the override that makes an interrupted run UNAVAILABLE is dropped. A stop during the
    # second inventory leaves six PASS and no inventory verdict, which then folds to PASS, exit 0.
    "interrupted-override-dropped": dict(file=LIB, cls="InterruptedDuringTheSecondInventory",
        old='    if receipt.get("interrupted"):\n',
        new="    if False:\n",
        phrases=["an interrupted run read PASS (exit 0)"]),
    # DI2: an unreadable probe-owner list is no longer counted occupied, so it reads as unconfirmed
    # and exercise A runs beside it.
    "unreadable-owner-free": dict(file=LIB, cls="UnreadableProbeOwnerCountsAsOccupied",
        old='    elif outcome in ("found", "unreadable"):\n',
        new='    elif outcome == "found":\n',
        phrases=["read as unconfirmed, not occupied"]),
    # DI3: on the no-verdict return, SUBSTRATE reads PASS instead of UNAVAILABLE, so a crashed
    # tropo-test (exits 4, 5, 7) reads as a green Studio.
    "substrate-no-verdict-passes": dict(file=LIB, cls="SubstrateWithoutAVerdictIsUnavailable",
        old='    return _result("SUBSTRATE", UNAVAILABLE, None,\n                   f"tropo-test exit',
        new='    return _result("SUBSTRATE", PASS, None,\n                   f"tropo-test exit',
        phrases=["SUBSTRATE read PASS for tropo-test exit 4",
                 "SUBSTRATE read PASS for tropo-test exit 5",
                 "SUBSTRATE read PASS for tropo-test exit 7"]),
}


class _Interrupted(Exception):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_tree(dest: Path) -> Path:
    for rel in COPIED:
        if (ROOT / rel).is_dir():
            shutil.copytree(ROOT / rel, dest / rel, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, dest / rel)
    return dest


def run_class(tree: Path, cls: str) -> tuple:
    env = {k: v for k, v in os.environ.items()
           if k != "PYTHONPATH" and not k.startswith(("GIT_", "TROPO_"))}
    proc = subprocess.run([sys.executable, "-B", TEST, cls, "-v"], cwd=str(tree), env=env,
                          capture_output=True, text=True, timeout=900)
    out = (proc.stdout or "") + (proc.stderr or "")
    ran = re.search(r"^Ran (\d+) tests?", out, re.M)
    return proc.returncode, out, ran.group(1) if ran else "?"


def refuse(name: str, why: str, out: str = "") -> int:
    if out:
        print(out[-4000:])
    print(f"CONTROL REFUSED: {name}: {why}")
    return 9


def run_case(name: str) -> int:
    case = CASES[name]
    real = ROOT / case["file"]
    digest = _sha(real)
    tmp = Path(tempfile.mkdtemp(prefix="pud-control-")).resolve()

    def on_signal(signum, _frame):
        raise _Interrupted(signum)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        code = _attempt(name, case, tmp)
    except _Interrupted as stopped:
        code = refuse(name, f"interrupted by signal {stopped}; the throwaway copy is removed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        for s, handler in previous.items():
            signal.signal(s, handler)
    if _sha(real) != digest:
        return refuse(name, f"the real {case['file']} changed while the control ran "
                            f"(sha256 {digest[:12]} before); its result is not evidence")
    print(f"real {case['file']} untouched: sha256 {digest[:12]}")
    return code


def _attempt(name: str, case: dict, tmp: Path) -> int:
    """Baseline, place, run; the exit run_case reports (see the module docstring)."""
    rc, base, ran = run_class(copy_tree(tmp / "positive"), case["cls"])
    if rc != 0 or not re.search(r"^OK", base, re.M):
        return refuse(name, f"{case['cls']} is not green on the unmutated copy (exit {rc})", base)
    print(f"baseline: {case['cls']} green on the unmutated copy, {ran} tests")
    early = [p for p in case["phrases"] if p in base]
    if early:
        return refuse(name, f"phrases already in the unmutated run's output, so they cannot "
                            f"show the mutation was reached: {early}")
    # A phrase must be what the changed OUTPUT prints: one that is text of the test's own
    # source can arrive on a traceback's source line whatever the run printed.
    sourced = [p for p in case["phrases"] if p in (ROOT / TEST).read_text(encoding="utf-8")]
    if sourced:
        return refuse(name, f"phrases that are text of {TEST} itself: {sourced}")
    tree = copy_tree(tmp / "fault")
    target = tree / case["file"]
    text = target.read_text(encoding="utf-8")
    hits = text.count(case["old"])
    if hits != 1:
        return refuse(name, f"the anchor places {hits} times in {case['file']}, not once")
    mutated = text.replace(case["old"], case["new"], 1)
    target.write_text(mutated, encoding="utf-8")
    if target.read_text(encoding="utf-8") != mutated:
        return refuse(name, f"the copy of {case['file']} does not hold the mutation")
    print(f"CONTROL APPLIED: {name}: {case['file']} (throwaway copy): "
          f"{case['old'].strip()!r} -> {case['new'].strip()!r}")
    rc, out, ran = run_class(tree, case["cls"])
    if rc == 0:
        print(f"MISSED {name}: {case['cls']} stayed green ({ran} tests) with the mutation in place")
        return 0
    failures = sorted(set(re.findall(r"^FAIL: (.+)$", out, re.M)))
    errors = sorted(set(re.findall(r"^ERROR: (.+)$", out, re.M)))
    if errors or not failures:
        return refuse(name, f"red by error, not by assertion ({len(errors)} error(s): {errors})", out)
    missing = [p for p in case["phrases"] if p not in out]
    if missing:
        return refuse(name, f"red, but the output does not show the mutation was reached; "
                            f"missing {missing}", out)
    print(f"CAUGHT {name}: {len(failures)} assertion failure(s), {ran} tests:")
    for failure in failures:
        print(f"  FAIL: {failure}")
    for phrase in case["phrases"]:
        said = next(line for line in out.splitlines() if phrase in line)
        print(f"  reached: {said.strip()[:240]}")
    return rc


#: Controls whose mechanism is not a mutated copy of the tree: the case delegates to the script
#: that owns it, which prints CONTROL APPLIED and keeps this driver's exits (1 caught, 0 MISSED,
#: 9 CONTROL REFUSED). AC10's control (dev-spec f0152d36c336) makes an UNREFERENCED commit object
#: in the repository and runs the census gate with it as tip; `--rehearse` runs it on the census
#: gate's two-commit fixture repository instead.
DELEGATED = {
    "census-sees-red": ("vault/tools/tests/census_gate_post_upgrade_diagnostic.py",
                        "--control", "census-sees-red"),
}


def run_delegated(name: str, rehearse: bool) -> int:
    script, *args = DELEGATED[name]
    argv = [sys.executable, "-B", str(ROOT / script), *args] + (["--rehearse"] if rehearse else [])
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run(argv, cwd=str(ROOT), env=env).returncode


def main(argv) -> int:
    if len(argv) == 2 and argv[1] == "--list":
        for name, case in CASES.items():
            print(f"{name}: {case['file']} -> {case['cls']}")
        for name, (script, *_args) in DELEGATED.items():
            print(f"{name}: delegated to {script}")
        return 0
    if len(argv) in (2, 3) and argv[1] in DELEGATED and argv[2:] in ([], ["--rehearse"]):
        return run_delegated(argv[1], argv[2:] == ["--rehearse"])
    if len(argv) != 2 or argv[1] not in CASES:
        print(f"usage: {argv[0]} <case> | --list\ncases: {', '.join(list(CASES) + list(DELEGATED))}")
        return 2
    return run_case(argv[1])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
