#!/usr/bin/env python3
"""
---
uid: f015d828bb31
title: evidence-bridge — Tool
name: evidence-bridge
type: tool
status: active
owner: metis
domain: "Turn a release member's real tropo-verify receipts into the one typed record the release lock reads (a verification-report), judged against the bar Mike ruled for the release — never a rollup of the weakest criterion, never a smoothed pass. Dry-run by default."
spawnable_by:
  - all-executives
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-evidence-bridge.py --plan <plan-uid> [--member <uid> ...] [--evidence <uid>:<AC>=<path-or-uid> ...] [--as <slug>] [--apply] [--json] | --self-test"
script_path: vault/tools/tropo-evidence-bridge.py
destructive: false
audit_required: false
governance_category: lifecycle
created: 2026-09-22
created_by: metis-g144
refs:
  - f015a59ed5ca
  - f015f5b02200
  - f0152a002bcc
---

THE GAP THIS CLOSES, measured 2026-09-21/22. The release lock refuses any dev-spec
whose `acceptance_evidence` is empty, and every v1.100 member's is empty. The
verification WORK happened — non-authors ran every criterion through tropo-verify
and the receipts sit in run journals — but the lock reads governed records, never
run journals. One fact, two stores, and the reader that judges read the other one
(argus-a192, f015a59ed5ca).

WHY THIS IS NOT SELF-CERTIFYING. The refused shortcut was writing a spec's own
completion report back as its acceptance evidence: the close certifying itself.
This reads receipts produced by NON-AUTHORS running each criterion's locked
command, and refuses any receipt whose verifier is the author's line.

THE BAR, and why it is not the receipt's own verdict. A receipt's top-level
`verdict` is a ROLLUP that takes the weakest criterion, so it reads `unverified`
whenever any criterion lacks a control. argus-a192 counted 0 passing receipts
(rollup) and metis-g144 counted 11 (per-criterion) over the same receipts; both
were right. Mike ruled the bar on 2026-09-19 — "one control per member's central
claim, not a retrofit of all criteria" ("I approve the change. do it.") — and
confirmed it applies at the lock on 2026-09-22 ("proceed."). Recorded on the plan
f015f5b02200 beside the ratchet. So this reads `per_criterion`, and a member
PASSES only when ALL of these hold:

  (a) every criterion carrying a declared `control:` is a control-backed `pass`
      — the controls were placed on the central claims under that ruling;
  (b) every other AUTOMATED criterion ran and passed: `pass`, or `unverified`
      (command passed, no control). Anything else — fail, partial, blind,
      vacuous, not-run, prose only, no receipt — blocks;
  (c) every receipt is by a NON-author, on a CLEAN tree;
  (d) every MANUAL or PEER-REVIEW criterion cites recorded evidence that
      resolves (a file under the Studio, or a vault uid). tropo-verify never
      receipts these, so they are CITED and labelled not-machine-verified, and
      never counted as a machine pass;
  (e) at least one criterion carries a control. all([]) is True, so a member
      with no controls would otherwise pass (a) vacuously (f01537fce4f1).

A failing member is REPORTED, never written: this tool writes a passing record
or nothing, so a stale failing record cannot outlive the fix that clears it.

Self-test (--self-test) runs the bar over synthetic cases, including every way
it must say no. A gate that has never been shown to refuse proves nothing.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import glob
import json
import os
import re
import subprocess
import sys

from lib import criterion_controls
from lib.governed_path import is_governed_uid_shape, new_uid_is_valid_shape

TOOLS = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.dirname(os.path.dirname(TOOLS))
FILES = os.path.join(STUDIO, "vault", "files")

AUTOMATED_OK = {"pass", "unverified"}
CITED_METHODS = {"manual", "peer-review"}
BAR_CITATION = ("Mike-ruled bar: 'one control per member's central claim, not a retrofit "
                "of all criteria' (2026-09-19, \"I approve the change. do it.\", run "
                "f0152a002bcc); applied at the lock 2026-09-22 (\"proceed.\"); recorded on "
                "plan f015f5b02200.")


# ---------------------------------------------------------------- reading ----

def _entry(uid: str) -> str | None:
    hits = sorted(glob.glob(os.path.join(FILES, f"*{uid}.md")))
    return hits[0] if hits else None


def _frontmatter(path: str) -> dict:
    import yaml
    text = open(path, encoding="utf-8").read()
    parts = text.split("\n---", 1)
    if not text.startswith("---") or len(parts) < 2:
        raise ValueError(f"{os.path.basename(path)} has no front matter")
    return yaml.safe_load(text[3:].split("\n---", 1)[0]) or {}


def plan_members(plan_uid: str) -> list[str]:
    path = _entry(plan_uid)
    if not path:
        raise SystemExit(f"evidence-bridge: no plan record for {plan_uid}")
    uids = [str(u) for u in (_frontmatter(path).get("dev_spec_uids") or [])]
    if not uids:
        raise SystemExit(f"evidence-bridge: plan {plan_uid} names no dev_spec_uids — "
                         "REFUSING; an empty member list is an unreadable plan.")
    return uids


def _read_record(uid: str) -> dict:
    """A paired record from the live vault, for lib.criterion_controls."""
    path = _entry(uid)
    if not path:
        raise LookupError("no record in this vault")
    return _frontmatter(path)


def criteria(spec_uid: str) -> list[dict]:
    """Each criterion, and whether a control decides it.

    Controls resolve through lib.criterion_controls, the resolver tropo-verify uses
    too (f0155a6cf829): the criterion's own `verify.control`, else every paired
    test-spec control naming it. Reading `verify.control` alone made every C6
    criterion read uncontrolled while its test-spec declares six controls."""
    path = _entry(spec_uid)
    if not path:
        raise SystemExit(f"evidence-bridge: no record for {spec_uid}")
    fm = _frontmatter(path)
    out = []
    for c in (fm.get("acceptance_criteria") or []):
        if not isinstance(c, dict) or "id" not in c:
            continue
        v = c.get("verify") or {}
        found = criterion_controls.resolve(c, fm, spec_uid, _read_record)
        out.append({"id": str(c["id"]),
                    "method": str(v.get("method") or "automated").strip().lower(),
                    "controlled": bool(found.controls),
                    "control_source": found.describe(),
                    "unresolved": list(found.unresolved)})
    return out


def receipts(spec_uid: str) -> dict:
    """tropo-verify's own per-criterion view, as JSON — the direct read, never a
    regex over its rendered text."""
    proc = subprocess.run([sys.executable, os.path.join(TOOLS, "tropo-verify.py"),
                           spec_uid, "--show", "--json"],
                          capture_output=True, text=True, cwd=STUDIO)
    if proc.returncode != 0:
        raise RuntimeError(f"tropo-verify --show failed for {spec_uid}: "
                           f"{(proc.stderr or proc.stdout).strip()[:160]}")
    return json.loads(proc.stdout)


def _resolves(pointer: str) -> bool:
    if is_governed_uid_shape(pointer):
        return _entry(pointer) is not None
    p = pointer if os.path.isabs(pointer) else os.path.join(STUDIO, pointer)
    return os.path.isfile(os.path.realpath(p)) and os.path.realpath(p).startswith(STUDIO)


# ------------------------------------------------------------------ the bar ---

def judge(crits: list[dict], by_criterion: dict, cited: dict) -> dict:
    """Apply the ruled bar. Pure: no IO, so --self-test exercises exactly this."""
    rows, blockers = [], []
    controlled = [c["id"] for c in crits if c["controlled"]]
    if not controlled:
        blockers.append("no criterion carries a control — cannot pass vacuously (all([]) is True)")
    for c in crits:
        ac, r = c["id"], (by_criterion or {}).get(c["id"])
        if c["method"] in CITED_METHODS:
            ptr = cited.get(ac)
            if not ptr:
                rows.append((ac, c["method"], "NO EVIDENCE CITED", "", ""))
                blockers.append(f"{ac} is {c['method']}: no recorded evidence cited")
            elif not _resolves(ptr):
                rows.append((ac, c["method"], "CITED, DOES NOT RESOLVE", ptr, ""))
                blockers.append(f"{ac}: cited evidence {ptr!r} does not resolve")
            else:
                rows.append((ac, c["method"], "recorded (not machine-verified)", ptr, ""))
            continue
        if c.get("unresolved"):
            # Named, never read as "no controls anywhere" (f0155a6cf829): a declared
            # source nobody could read is missing evidence, not an absent claim.
            blockers.append(f"{ac}: declared control source(s) could not be read: "
                            f"{'; '.join(c['unresolved'])}")
        if not r:
            rows.append((ac, "automated", "NO RECEIPT", "", ""))
            blockers.append(f"{ac}: no receipt")
            continue
        v = str(r.get("verdict"))
        who = f"{r.get('verifier')} (author {r.get('author')})"
        where = f"{str(r.get('commit'))[:12]} {r.get('tested_tree_state')} {r.get('at')}"
        rows.append((ac, "automated" + (" · CONTROL" if c["controlled"] else ""), v, who, where))
        if r.get("verifier_is_author_line"):
            blockers.append(f"{ac}: verified by the author's own line")
        if r.get("tested_tree_state") != "clean":
            blockers.append(f"{ac}: tested on a {r.get('tested_tree_state')!r} tree")
        if c["controlled"] and v != "pass":
            blockers.append(f"{ac}: carries a control but is {v!r}, not a control-backed pass")
        elif not c["controlled"] and v not in AUTOMATED_OK:
            blockers.append(f"{ac}: {v!r}")
    return {"verdict": "pass" if not blockers else "fail", "blockers": blockers,
            "rows": rows, "controlled": controlled}


# ----------------------------------------------------------------- writing ----

def _mint() -> str:
    proc = subprocess.run([sys.executable, os.path.join(TOOLS, "tropo-mint-id.py")],
                          capture_output=True, text=True, cwd=STUDIO)
    uid = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    if proc.returncode != 0 or not new_uid_is_valid_shape(uid):
        raise SystemExit(f"evidence-bridge: could not mint a uid: {proc.stderr.strip()[:160]}")
    return uid


def existing_report(spec_uid: str) -> str | None:
    """A passing report this tool already wrote for this spec, if any.

    IDEMPOTENCE, found by argus-a192 verifying this tool as non-author: `attach`
    had no duplicate check, and `--apply` is re-run precisely after a partial
    failure. Without this, the second run mints a SECOND report and lists it
    beside the first, so the spec cites two records for one judgement and the
    reader cannot tell which the lock bound. Checked at the source (a report
    naming this spec and this tool), not at the destination, because the uid
    minted by a re-run is new and would never match the one already listed.
    """
    for path in sorted(glob.glob(os.path.join(FILES, "*.md"))):
        try:
            fm = _frontmatter(path)
        except Exception:
            continue
        if (str(fm.get("type")) == "verification-report"
                and str(fm.get("reports_on_dev_spec")) == spec_uid
                and str(fm.get("generated_by")) == "f015d828bb31"
                and str(fm.get("verdict")).lower() in ("pass", "passed")):
            return str(fm.get("uid"))
    return None


def _home(spec_uid: str) -> list[str]:
    """The report lives where the spec it verifies lives.

    Until 2026-09-23 every report was written into the studio inbox (2d5f9b04). A
    verification-report is born terminal (status: done), and a terminal record in the
    inbox is a HARD validator violation, so the bridge put five ERRORs on the
    substrate in one run (metis-g145, found through deletion AC5's set diff). The inbox
    stays only as the D7 fallback for a spec that declares no home.
    """
    path = _entry(spec_uid)
    try:
        homes = [str(h) for h in ((_frontmatter(path) if path else {}).get("member_of") or [])]
    except Exception:
        homes = []
    return homes or ["2d5f9b04"]


def write_report(spec_uid: str, title: str, run_uid: str, result: dict, actor: str) -> str:
    uid = _mint()
    member_of = "\n".join(f'  - "{h}"' for h in _home(spec_uid))
    today = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    slug = re.sub(r"[^a-z0-9]+", "-", f"acceptance evidence {title}".lower()).strip("-")[:60].rstrip("-")
    path = os.path.join(FILES, f"{slug}-{uid}.md")
    table = "\n".join(f"| {a} | {m} | {v} | {w} | {x} |" for a, m, v, w, x in result["rows"])
    body = f"""---
uid: '{uid}'
type: verification-report
title: "Acceptance evidence — {title.replace('"', "'")}"
status: done
verdict: pass
state: active
owner: {actor.split('-')[0]}
author: "{actor}"
reports_on_dev_spec: {spec_uid}
pipeline_run_uid: {run_uid}
generated_by: f015d828bb31
created: '{today}'
created_by: "{actor}"
modified: '{today}'
modified_by: "{actor}"
schema_version: 2
governed_by: 8dd772a0
member_of:
{member_of}
refs:
  - {spec_uid}
  - f015f5b02200
  - f015a59ed5ca
---

# Acceptance evidence — {title}

**Verdict: pass, against the release's ruled bar — not against every criterion.** {BAR_CITATION}

Generated by `tropo-evidence-bridge.py` from `tropo-verify --show --json` for `{spec_uid}`.
Every criterion's real result is listed; nothing is rolled up or hidden. `unverified` means
the criterion's command ran and passed but it declares no control, which the ruled bar permits
for criteria that are not the central claim. Manual and peer-review criteria are **cited, not
machine-verified**.

| criterion | kind | result | verifier / evidence | commit · tree · receipt |
|---|---|---|---|---|
{table}

Central claim(s), by declared control: {', '.join(result['controlled'])}.
"""
    with open(path, "x", encoding="utf-8") as fh:
        fh.write(body)
    return uid


def attach(spec_uid: str, report_uid: str) -> None:
    """Add the report to the spec's acceptance_evidence WITHOUT re-serialising
    the front matter: the lock pins digests over canonical blocks, and a
    whole-front-matter rewrite is how an unrelated field gets reformatted."""
    path = _entry(spec_uid)
    text = open(path, encoding="utf-8").read()
    head, sep, rest = text[3:].partition("\n---")
    if not sep:
        raise SystemExit(f"evidence-bridge: {spec_uid} front matter has no closing fence")
    if re.search(rf"^\s*-\s*'?{re.escape(report_uid)}'?\b", head, re.M):
        return  # already listed — a second --apply must not cite one judgement twice
    line = f"  - {report_uid}   # tropo-evidence-bridge, judged against the ruled bar"
    if re.search(r"^acceptance_evidence:\s*$", head, re.M):
        head = re.sub(r"(^acceptance_evidence:\s*$)", r"\1\n" + line, head, count=1, flags=re.M)
    elif re.search(r"^acceptance_evidence:", head, re.M):
        raise SystemExit(f"evidence-bridge: {spec_uid} has an inline acceptance_evidence value; "
                         "refusing to rewrite it — edit by hand.")
    else:
        # `sep` begins with the newline, so no trailing newline here: a blank
        # line inside front matter is harmless to YAML and noise in every diff.
        head = head.rstrip("\n") + f"\nacceptance_evidence:\n{line}"
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("---" + head + sep + rest)


# -------------------------------------------------------------- self-test ----

def self_test() -> int:
    ok = lambda: {"verdict": "pass", "verifier": "metis", "author": "argus-a1",
                  "verifier_is_author_line": False, "tested_tree_state": "clean",
                  "commit": "0" * 40, "at": "run.jsonl:1"}
    def rec(**kw):
        r = ok(); r.update(kw); return r
    C = lambda i, ctl=False, m="automated": {"id": i, "method": m, "controlled": ctl}
    cases = [
        ("meets the bar", [C("AC1", True), C("AC2")], {"AC1": rec(), "AC2": rec(verdict="unverified")}, {}, "pass"),
        ("no controls anywhere (vacuous)", [C("AC1")], {"AC1": rec()}, {}, "fail"),
        ("central claim only unverified", [C("AC1", True)], {"AC1": rec(verdict="unverified")}, {}, "fail"),
        ("a partial elsewhere", [C("AC1", True), C("AC2")], {"AC1": rec(), "AC2": rec(verdict="partial")}, {}, "fail"),
        # f015f5a2b4bf (Metis 878): an unmeasured run is not "command passed, no control".
        ("an unmeasured elsewhere", [C("AC1", True), C("AC2")], {"AC1": rec(), "AC2": rec(verdict="unmeasured")}, {}, "fail"),
        # f0155a6cf829: an unreadable declared control source blocks, even beside a
        # controlled pass (so the no-controls guard cannot be what refuses it).
        ("an unreadable control source elsewhere", [C("AC1", True), dict(C("AC2"), unresolved=["f015deadbeef: absent"])],
         {"AC1": rec(), "AC2": rec(verdict="unverified")}, {}, "fail"),
        ("a fail elsewhere", [C("AC1", True), C("AC2")], {"AC1": rec(), "AC2": rec(verdict="fail")}, {}, "fail"),
        ("a missing receipt", [C("AC1", True), C("AC2")], {"AC1": rec()}, {}, "fail"),
        ("author-line verifier", [C("AC1", True)], {"AC1": rec(verifier_is_author_line=True)}, {}, "fail"),
        ("dirty tree", [C("AC1", True)], {"AC1": rec(tested_tree_state="dirty")}, {}, "fail"),
        ("manual, nothing cited", [C("AC1", True), C("AC2", m="manual")], {"AC1": rec()}, {}, "fail"),
        ("manual, cited path missing", [C("AC1", True), C("AC2", m="manual")], {"AC1": rec()}, {"AC2": "no/such/file.md"}, "fail"),
        ("manual, cited and resolves", [C("AC1", True), C("AC2", m="peer-review")], {"AC1": rec()},
         {"AC2": "vault/tools/tropo-evidence-bridge.py"}, "pass"),
    ]
    bad = 0
    for name, crits, bc, cited, want in cases:
        got = judge(crits, bc, cited)["verdict"]
        mark = "ok " if got == want else "BAD"
        bad += got != want
        print(f"  [{mark}] {name:<34} want {want:<4} got {got}")
    refusals = sum(1 for c in cases if c[-1] == "fail")
    print(f"self-test: {len(cases) - bad}/{len(cases)} correct; {refusals} of them are refusals the bar must make")
    return 1 if bad else 0


# ------------------------------------------------------------------- main -----

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("---", 2)[-1].strip().splitlines()[0])
    ap.add_argument("--plan")
    ap.add_argument("--member", action="append", default=[])
    ap.add_argument("--evidence", action="append", default=[],
                    help="<spec-uid>:<AC>=<path-or-uid> for a manual or peer-review criterion")
    ap.add_argument("--as", dest="actor", default="")
    ap.add_argument("--apply", action="store_true", help="write passing reports and attach them")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.plan:
        ap.error("--plan is required (or --self-test)")
    if a.apply and not a.actor:
        ap.error("--apply needs --as <agent-generation>, e.g. metis-g144")

    cited: dict = {}
    for e in a.evidence:
        m = re.fullmatch(r"([0-9a-f]+):(AC\w+)=(.+)", e)
        if not m:
            ap.error(f"--evidence {e!r}: expected <spec-uid>:<AC>=<path-or-uid>")
        cited.setdefault(m.group(1), {})[m.group(2)] = m.group(3)

    members = plan_members(a.plan)
    if a.member:
        unknown = [u for u in a.member if u not in members]
        if unknown:
            ap.error(f"not members of {a.plan}: {unknown}")
        members = a.member

    out, written = [], []
    for uid in members:
        title = str(_frontmatter(_entry(uid)).get("title") or uid)
        try:
            view = receipts(uid)
        except Exception as exc:  # could-not-read is its own state, never a pass
            out.append({"uid": uid, "title": title, "verdict": "unreadable", "blockers": [str(exc)], "rows": []})
            continue
        res = judge(criteria(uid), view.get("by_criterion") or {}, cited.get(uid, {}))
        res.update(uid=uid, title=title, run=view.get("run"))
        if a.apply and res["verdict"] == "pass":
            prior = existing_report(uid)
            if prior:
                res["report_uid"], res["already"] = prior, True
            else:
                res["report_uid"] = write_report(uid, title, str(view.get("run") or ""), res, a.actor)
                written.append(res["report_uid"])
            attach(uid, res["report_uid"])
        out.append(res)

    if a.json:
        print(json.dumps(out, indent=1, default=str))
    else:
        for r in out:
            mark = ""
            if r.get("report_uid"):
                mark = (f"  -> already attached {r['report_uid']}" if r.get("already")
                        else f"  -> wrote {r['report_uid']}")
            print(f"\n{r['uid']}  {r['title'][:60]}\n  VERDICT: {r['verdict'].upper()}{mark}")
            for b in r["blockers"]:
                print(f"    blocker: {b}")
        passing = sum(r["verdict"] == "pass" for r in out)
        print(f"\n{passing} of {len(out)} members meet the ruled bar"
              + (f"; wrote {len(written)} report(s)" if a.apply else "; DRY RUN, nothing written"))
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
