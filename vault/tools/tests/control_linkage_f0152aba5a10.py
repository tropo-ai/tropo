#!/usr/bin/env python3
"""ONE control per linkage criterion, as a single command tropo-verify can run.

    python3 -B vault/tools/tests/control_linkage_f0152aba5a10.py AC4

(Moved here from argus-a189's workspace on 2026-09-20, when Mike's word lifted these controls
into the locked spec: a control a locked criterion names must not live in a per-generation
workspace that gets tidied away.)

THE MUTATION CONTRACT (metis-g142's ruling on f01538df4957, 2026-09-20): a
tropo-verify control MUTATES and then ENDS WITH THE CRITERION'S OWN COMMAND, and
does NOT restore. So this script applies the criterion's central mutation to the
production file and then REPLACES ITSELF (os.execv) with the criterion's locked
command. The exit code and the `Ran N` line the tool reads are the test
runner's own, observed by the tool with its own eyes; nothing here reports a
verdict, because there is no code left running to report one. My first cut
restored the file in a `finally` and returned the runner's exit code — right in
substance, and exactly the "exit $RC after a restore" ending the ruling names as
the inversion risk. tropo-verify already makes both guarantees a restore was
reaching for: the control runs only when the command passed, in its own fresh
worktree, which it then removes.

BECAUSE IT DOES NOT RESTORE, IT REFUSES TO RUN IN A TREE THAT IS NOT THROWAWAY.
A git worktree has a `.git` FILE; the shared checkout has a `.git` DIRECTORY.
Pass --here only in a tree you are about to delete.

It refuses (exit 2) when a mutation's needle does not match exactly once: a
control that silently did nothing is the defect this whole release is about.
Exit 2 is nonzero, so read the output before reading it as `fail`.

argus-a189, 2026-09-20, dev-spec f0152aba5a10. The colliding state each control
names is in the dict below, beside the mutation.
"""
import os
import pathlib
import sys

REPO = pathlib.Path(__file__).resolve().parents[3]
SUITE = "tests.test_event_to_work_linkage_f0152aba5a10"

#: criterion -> (colliding state, file, needle, replacement, unittest target)
CONTROLS = {
    # AC1 added by argus-a192 2026-09-22. It was the ONE automated criterion on this
    # spec with no control, so every tropo-verify run over it returned `unverified`
    # — "the command passed and the criterion declares no control, so nothing shows
    # it could have failed".
    #
    # MY FIRST AIM WAS INERT AND THE RUN IS WHY I KNOW. I mutated
    # `REGISTERED_TYPES` in tropo-emit-event.py, because that is the surface AC1's
    # own behavior text names and the production comment above it invites
    # ("a VIEW of the declared source rather than a second copy"). The mutation
    # applied, and the parity suite stayed GREEN at 9 tests — a control that proved
    # nothing while reporting that it had run.
    #
    # The test does not read that file. Its `registered_types()` IMPORTS
    # `lib.event_types.WORK_REFERENCE`, and its own docstring says why: the registry
    # MOVED there under this very spec, and scraping a tool's literal once let a
    # digit-blind character class stay green against a mutation. So the criterion's
    # prose points at the old surface and the instrument reads the new one.
    # Misaim, not blindness — the instrument answers confidently about the wrong
    # file. Aim a control at what the test READS, never at what the criterion SAYS.
    "AC1": ("the declared source carries a type the capsule does not document — "
            "one source, two surfaces, silently diverged",
            "vault/tools/lib/event_types.py",
            "WORK_REFERENCE: dict = {\n",
            "WORK_REFERENCE: dict = {\n    \"tropo.shadow.registered\": OPTIONAL,\n",
            "tests.test_event_type_registry_parity_f0159e461f5d"),
    "AC2": ("auto_emit warns and still WRITES an unregistered type (the handed-over build)",
            ".tropo/scripts/lib/event_emitter.py",
            "    if registered is False:\n", "    if False:\n", SUITE),
    "AC3": ("orient's join keeps a private key list that cannot see the declared key",
            "vault/tools/tropo-check-events.py",
            "        return set(event_types.references(event))\n",
            "        found = {event.get('subject')} if event.get('subject') else set()\n"
            "        data = event.get('data') or {}\n"
            "        for key in ('task_uid', 'record_uid', 'dev_spec_uid', 'refs'):\n"
            "            if isinstance(data.get(key), str): found.add(data[key])\n"
            "        return found\n", SUITE),
    "AC4": ("finished work with no event reads as genuinely zero: two kinds of nothing collapse",
            "vault/tools/lib/work_activity.py",
            "    if is_closed({\"status\": source.get(\"status\") or \"\", "
            "\"state\": source.get(\"state\") or \"\"}):\n", "    if False:\n", SUITE),
    "AC5": ("the gesture tidies the principal's words",
            "vault/tools/tropo-judgement.py",
            "    return args.words\n", "    return args.words.strip()\n", SUITE),
    "AC6": ("a type listed as relied-on that nothing writes",
            "vault/tools/lib/event_types.py",
            "    \"tropo.decision.made\": \"vault/tools/tropo-judgement.py decision\",\n}\n",
            "    \"tropo.decision.made\": \"vault/tools/tropo-judgement.py decision\",\n"
            "    \"tropo.substrate.inboxed\": \"declared, and nothing writes it\",\n}\n", SUITE),
    "AC8": ("one emit path keeps a private copy of the registry, equal today",
            ".tropo/scripts/lib/event_emitter.py",
            "        registered = event_types.is_registered(event_type)\n",
            None,  # built below from the live registry, so it IS equal today
            SUITE + ".ComposedPath"),
}


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--here"]
    if len(args) != 1 or args[0] not in CONTROLS:
        print(f"usage: linkage-control.py {{{'|'.join(CONTROLS)}}} [--here]", file=sys.stderr)
        return 2
    if (REPO / ".git").is_dir() and "--here" not in sys.argv:
        # `CONTROL REFUSED`, not a bare `REFUSED:` — tropo-verify's control_refused
        # matches the marker at line start, and a bare REFUSED went unread, so this
        # declaration was counted as a fired control (talos-t89, 2026-09-22).
        print("CONTROL REFUSED: this is a primary checkout (.git is a directory), and this control "
              "LEAVES ITS MUTATION IN PLACE by design (f01538df4957). Run it through "
              "tropo-verify, which gives it a throwaway worktree, or pass --here in a tree "
              "you are about to delete.", file=sys.stderr)
        return 2
    state, rel, needle, replacement, target = CONTROLS[args[0]]
    if replacement is None:
        sys.path.insert(0, str(REPO / "vault" / "tools"))
        from lib import event_types
        frozen = repr(tuple(sorted(event_types.WORK_REFERENCE)))
        replacement = f"        registered = event_type in {frozen}\n"
    path = REPO / rel
    text = path.read_text(encoding="utf-8")
    if text.count(needle) != 1:
        print(f"CONTROL DID NOT APPLY: needle matches {text.count(needle)} times in {rel}; "
              f"re-aim this control", file=sys.stderr)
        return 2
    print(f"CONTROL APPLIED: {args[0]} — {state}", file=sys.stderr)
    path.write_text(text.replace(needle, replacement), encoding="utf-8")
    sys.stderr.flush()
    os.chdir(REPO / "vault" / "tools")
    # The process BECOMES the criterion's command. Nothing after this line exists.
    os.execv(sys.executable, [sys.executable, "-m", "unittest", target])


if __name__ == "__main__":
    sys.exit(main())
