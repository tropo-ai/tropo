#!/usr/bin/env python3
"""
---
uid: bbf5afe8
name: generate-mint-registry
type: tool
title: "generate-mint-registry — derive typed mint bindings from capsules"
status: active
owner: argus
domain: "Typed mint registry generation"
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-generate-mint-registry.py"
script_path: vault/tools/tropo-generate-mint-registry.py
spawnable_by:
  - all-executives
input:
  type: object
  properties:
    check: {type: boolean, description: "refuse when the generated registry differs from disk"}
    adoption_preflight: {type: boolean, description: "read-only: for each type a Studio and a Tropo capsule both declare, name both files and which governs and list the records that would fail the other capsule (f015219a69e7)"}
    eligibility: {type: boolean, description: "read-only: two lists of the registry's disabled types, eligible to be flipped to human on evidence read from the capsule and the registry, or not, with each reason; unresolved evidence is never an eligibility (f015219a69e7 AC8)"}
output:
  type: object
  description: "deterministic disposable registry at vault/capsules/mint-registry.json"
created: 2026-08-03
created_by: argus-a144
modified: 2026-10-07
modified_by: talos-t110
version: "1.0"
governed_by: d5e1b4a3
member_of:
  - "8dd772a0"
schema_version: 2
belt: false
belt_moment: create and change records
extraction_scope: ship
trigger_description: "Regenerate the typed mint registry after capsule or companion-template changes."
belt_invocation: "python3 vault/tools/tropo-generate-mint-registry.py"
belt_example: "python3 vault/tools/tropo-generate-mint-registry.py --check"
---
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path


TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from lib import governed_path, template_leg  # noqa: E402


VAULT_ROOT = Path(__file__).resolve().parents[2]
class MintRegistryGenerationError(ValueError):
    pass


def _records_of_type(vault_root: Path, type_name: str) -> list[tuple[str, str, str]]:
    """(rel, uid, text) for every governed record declaring `type_name`, read from
    source in the governed homes (never the index, which may lag the source)."""
    import yaml

    found = []
    for home in governed_path.GOVERNED_HOMES:
        directory = vault_root / home
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.md")):
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            if not text.startswith("---\n") or text.find("\n---", 4) == -1:
                continue
            try:
                fm = yaml.safe_load(text[4:text.find("\n---", 4)])
            except yaml.YAMLError:
                continue
            if isinstance(fm, dict) and fm.get("type") == type_name:
                found.append((path.relative_to(vault_root).as_posix(), str(fm.get("uid") or ""), text))
    return found


def _enforced_enum_findings(decl, text: str) -> list[str]:
    """The capsule's own enforced_enums, applied as tropo-validate applies them
    (case-folded; an alias is normalizable, not a failure)."""
    import yaml

    enums = decl.frontmatter.get("enforced_enums")
    if not isinstance(enums, dict):
        return []
    try:
        fm = yaml.safe_load(text[4:text.find("\n---", 4)]) or {}
    except yaml.YAMLError:
        return []
    findings = []
    for field, spec in enums.items():
        if isinstance(spec, list):
            canonical, aliases = spec, {}
        elif isinstance(spec, dict):
            canonical, aliases = spec.get("canonical") or [], spec.get("aliases") or {}
        else:
            continue
        value = fm.get(field)
        if value is None:
            continue
        folded = str(value).strip().lower()
        if folded in {str(v).lower() for v in canonical} or folded in {str(k).lower() for k in aliases}:
            continue
        findings.append(f"INVALID-ENUM {field}={value!r} not in the capsule's enforced set {list(canonical)}")
    return findings


def adoption_preflight_report(vault_root: Path) -> list[str]:
    """Read-only (f015219a69e7 AC10): for each name a Studio and a Tropo capsule
    both declare, name both files and which governs, and run every existing record
    of the type through each capsule's generic checks, listing each that would
    fail. Nothing is written; adoption stays the principal's act."""
    discovery = template_leg.discover_capsules(vault_root)
    lines = ["adoption preflight (read-only; nothing is written)"]
    for name, refusal in sorted(discovery.refusals.items()):
        lines.append(f"type {name!r}: cannot preview: {refusal}")
    if not discovery.collisions:
        lines.append("no type is declared by both a Studio capsule and a Tropo capsule; "
                     "nothing to preview")
        return lines
    for collision in discovery.collisions:
        records = _records_of_type(vault_root, collision.name)
        governing = collision.effective
        lines.append(f"type {collision.name!r}: {1 + len(collision.inactive)} capsules declare it")
        lines.append(f"  governs:  {governing.rel} ({governing.origin}, status {governing.status or 'none'})")
        for other in collision.inactive:
            lines.append(f"  inactive: {other.rel} ({other.origin}, status {other.status or 'none'})")
        lines.append(f"  records of type {collision.name!r}: {len(records)}")
        for decl, role in [(d, "inactive") for d in collision.inactive] + [(governing, "governing")]:
            try:
                leg = template_leg.leg_for_declaration(vault_root, decl)
            except template_leg.TemplateLegError as exc:
                lines.append(f"  under the {role} capsule {decl.rel}: unresolved: {exc}")
                continue
            failing = 0
            lines.append(f"  under the {role} capsule {decl.rel}:")
            for rel, uid, text in records:
                reasons = (template_leg.generic_instance_findings(leg, text, entry_type=collision.name)
                           + _enforced_enum_findings(decl, text))
                if reasons:
                    failing += 1
                    lines.append(f"    WOULD FAIL {rel} ({uid}): {'; '.join(reasons)}"
                                 if role == "inactive" else f"    FAILS {rel} ({uid}): {'; '.join(reasons)}")
            lines.append(f"    {failing} of {len(records)} record(s) "
                         + ("would fail" if role == "inactive" else "fail"))
        if governing.origin == template_leg.ORIGIN_STUDIO:
            lines.append("  adopting the Tropo capsule is the Studio principal's act: retire the Studio "
                         "twin (status: retired, recorded in that capsule); its file and every record "
                         "are kept, and check-one and tropo-validate then report by name each record "
                         "listed above")
        else:
            lines.append("  the Tropo capsule already governs (the Studio twin is not locked); "
                         "check-one and tropo-validate report each record that fails it")
    return lines


# ---------------------------------------------------------------------------
# The eligibility report (f015219a69e7 AC8): which disabled types could become
# mintable, on named evidence, never guessed and never flipped.
# ---------------------------------------------------------------------------
#: Beside the capsules and the registry it reads two tables, each the tool's own
#: literal, parsed and never imported (nothing in either tool runs): the types only
#: a lifecycle tool writes (the generic door refuses them before any other check),
#: and the check families check-one runs per type. Both are the tools beside this
#: one, the ones that run in this Studio.
MINT_TOOL = TOOLS_DIR / "tropo-mint-id.py"
TOOL_WRITTEN_TABLE = "_SYSTEM_ONLY_TYPES"
CHECK_ONE_TOOL = TOOLS_DIR / "tropo-check-one.py"
CHECK_FAMILY_TABLE = "DISPATCHER"
CAPSULE_KINDS = ("instance-type", "meta", "convention")


def _tool_table(path: Path, name: str) -> tuple:
    """(the mapping a tool assigns to `name` at module level, None) or (None, why it
    cannot be read). Read with ast, never imported."""
    import ast

    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=path.name)
    except (OSError, UnicodeError, SyntaxError, ValueError) as exc:
        return None, f"{path.name} cannot be read: {exc}"
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets = [node.target]
        else:
            continue
        if any(isinstance(target, ast.Name) and target.id == name for target in targets):
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, SyntaxError, TypeError) as exc:
                return None, f"{path.name}'s {name} is not a literal: {exc}"
            if not isinstance(value, dict):
                return None, f"{path.name}'s {name} is not a mapping"
            return value, None
    return None, f"{path.name} assigns no {name}"


def _template_evidence(vault_root: Path, decl) -> tuple:
    """(scaffold text or None, the template's rel, reasons): the companion the capsule
    names, proven to exist with its declared sha256, then the rest of the binding a
    human row needs (the registry's own checks, the hash not read twice)."""
    fm = decl.frontmatter
    named = fm.get("mint_template")
    if named in (None, ""):
        return None, None, ["missing template: the capsule names no mint_template (an embedded "
                            "§Template leg is not a mint binding: the mint never falls back to it)"]
    try:
        rel = template_leg._studio_relative_path(vault_root, named, "mint_template")
        path = template_leg._strict_regular_file(
            vault_root, rel, "mint_template", home=template_leg.MINT_TEMPLATE_HOME_REL)
        raw = path.read_bytes()
    except template_leg.TemplateLegError as exc:
        return None, str(named), [f"missing template: {exc}"]
    except OSError as exc:
        return None, str(named), [f"missing template: {named} cannot be read ({exc})"]
    shown = rel.as_posix()
    declared = fm.get("mint_template_sha256")
    actual = hashlib.sha256(raw).hexdigest()
    if declared in (None, ""):
        return None, shown, [f"unresolved: mint_template_sha256 is not declared, so {shown} cannot be "
                             "matched to the capsule"]
    if str(declared) != actual:
        return None, shown, [f"drifted template: {shown} is declared sha256 {declared}, actual {actual}"]
    try:
        scaffold = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None, shown, [f"incomplete binding: {shown} is not UTF-8"]
    reasons = [f"incomplete binding: {field} is not declared"
               for field in ("mint_template_version", "mint_output_home") if fm.get(field) in (None, "")]
    try:
        template_leg._exact_mint_tokens(scaffold, shown)
    except template_leg.TemplateLegError as exc:
        reasons.append(f"incomplete binding: {exc}")
    if not scaffold.startswith("---\n") or scaffold.find("\n---", 4) == -1:
        reasons.append(f"incomplete binding: {shown} has no complete YAML frontmatter")
    home = fm.get("mint_output_home")
    if home not in (None, ""):
        try:
            template_leg._strict_directory(
                vault_root, template_leg._studio_relative_path(vault_root, home, "mint_output_home"),
                "mint_output_home")
        except template_leg.TemplateLegError as exc:
            reasons.append(f"incomplete binding: {exc}")
    return scaffold, shown, reasons


def _verifier_evidence(vault_root: Path, decl, scaffold, template_rel, families, families_gap) -> tuple:
    """(how its instances are verified, None) or (None, the reason nothing verifies
    them). A check family registered in check-one's DISPATCHER verifies them; so does
    the generic leg when it can reject an instance stamped from it on its content
    (Talos T110, builder S2; Argus A211 ruling 2): a REQUIRED placeholder check-one sees,
    a required section the leg does not grandfather away, or an enum hint, each read by
    template_leg.generic_content_checks through the calls the tier itself makes. The stamp
    checks every leg applies alike are not counted: they would make every leg a verifier.
    The leg is the proven companion, as a flip to human would read it (the leg the generic
    tier reads once the type mints), or else the leg it reads today."""
    if families_gap is None and decl.name in families:
        registered = families[decl.name]
        registered = [registered] if isinstance(registered, tuple) else list(registered)
        names = ", ".join(f"{module}.{function}" for module, function in registered)
        return f"verified by the check family {names} ({CHECK_ONE_TOOL.name} {CHECK_FAMILY_TABLE})", None
    unread = (f"unresolved: whether a check family verifies it ({families_gap}), and "
              if families_gap is not None else
              f"no verifier: {CHECK_ONE_TOOL.name} {CHECK_FAMILY_TABLE} registers no check family for it, and ")
    if scaffold is not None:
        # The companion as the generic tier reads it once the type mints: the capsule
        # flipped to human, its own enforcement dates included. A binding a flip would
        # refuse gives the tier no leg at all, so that is unresolved, never guessed. The
        # declared sha256 is compared once, in _template_evidence (the eligible-without-
        # evidence control proves that comparison load-bearing): the leg is read at the
        # bytes it proved, whose own sha256 stands in for the declared one here.
        flipped = {**decl.frontmatter, "mint_mode": "human",
                   "mint_template_sha256": hashlib.sha256(scaffold.encode("utf-8")).hexdigest()}
        try:
            leg = template_leg.leg_for_declaration(vault_root, replace(decl, frontmatter=flipped))
        except (template_leg.TemplateLegError, OSError, UnicodeError) as exc:
            gap = f"; nor whether a check family verifies it ({families_gap})" if families_gap is not None else ""
            return None, (f"unresolved: whether the generic leg verifies it: {template_rel} cannot be read as a "
                          f"flip to human would read it ({exc}){gap}")
        source = template_rel
    else:
        try:
            leg = template_leg.load_verifier_template(vault_root, decl.name)
        except (template_leg.TemplateLegError, OSError, UnicodeError) as exc:
            return None, unread + f"the generic leg loads nothing for it ({exc})"
        source = (leg.template_path or leg.capsule_path).name
    checks = template_leg.generic_content_checks(leg)
    applied = []
    if checks.placeholders:
        applied.append(f"{len(checks.placeholders)} REQUIRED placeholder(s) an instance must fill")
    if checks.sections and checks.sections_judged:
        applied.append("required section(s) " + ", ".join(repr(title) for title in checks.sections))
    if checks.enum_hints:
        applied.append("enum hint(s) " + "; ".join(f"{field} one of {' | '.join(str(value) for value in allowed)}"
                                                   for field, allowed in checks.enum_hints.items()))
    if applied:
        return (f"verified by the generic leg ({'; '.join(applied)}: {source}, checked by check-one's generic "
                "tier on an instance stamped from it)"), None
    lacks = [
        "no REQUIRED placeholder survives into an instance where check-one looks"
        + (f" ({checks.unseen_markers} marker(s) sit in a code span or fence, which it does not scan)"
           if checks.unseen_markers else ""),
        (f"its required section(s) {', '.join(repr(title) for title in checks.sections)} are never checked: "
         "the leg grandfathers every instance from the section check (template_enforced_from "
         f"{leg.enforced_from or 'not declared'}, template_enforced_from_version "
         f"{leg.enforced_from_version or 'not declared'})") if checks.sections else "no required section",
        "no enum hint",
    ]
    return None, unread + (f"the generic leg {source} has no content check to apply to an instance stamped from "
                           f"it: {'; '.join(lacks)} (the stamp checks every leg applies alike are not counted)")


def _eligibility_verdict(vault_root: Path, decl, tool_written, tool_written_gap, families, families_gap) -> tuple:
    """(reasons, evidence) for one disabled type; it is eligible when reasons is empty.
    Every fact is read from the capsule or a table named above, never inferred."""
    fm = decl.frontmatter
    reasons = []
    if tool_written_gap is not None:
        reasons.append(f"unresolved: the tool-written list ({tool_written_gap})")
    elif decl.name in tool_written:
        reasons.append(f"tool-written: {MINT_TOOL.name} {TOOL_WRITTEN_TABLE} names it, so the generic door "
                       f"refuses it before any other check; its own lifecycle tool writes it "
                       f"({tool_written[decl.name]})")
    if fm.get("mint_mode") == "system-only":
        reasons.append("tool-written: its capsule declares mint_mode system-only, so only its lifecycle "
                       "tool writes it, never the generic door")
    # The status, through the registry's own gate: what a flip to human would meet.
    gate = template_leg.mint_blocked_reason(decl)
    if gate is not None:
        if decl.status in ("draft", "retired"):
            reasons.append(f"{decl.status}: {gate}")
        else:
            reasons.append(f"not locked: {gate} (a capsule's mode holds only at status locked, or active for "
                           "a tropo- capsule, and a Studio capsule's lock records locked_by and locked_at)")
    kind = fm.get("capsule_kind")
    if kind is None:
        reasons.append("unresolved: capsule_kind is not declared (the capsule of capsules' default for an "
                       "un-kinded capsule is an inference from index records, and eligibility is read, "
                       "never inferred)")
    elif kind == "meta":
        reasons.append("meta capsule: capsule_kind meta governs OS structure, not instances")
    elif kind == "convention":
        reasons.append("convention capsule: capsule_kind convention, whose instances live outside the "
                       "index by design")
    elif kind not in CAPSULE_KINDS:
        reasons.append(f"unresolved: capsule_kind {kind!r} is not one of {', '.join(CAPSULE_KINDS)}")
    scaffold, template_rel, template_reasons = _template_evidence(vault_root, decl)
    reasons += template_reasons
    verified, unverified = _verifier_evidence(vault_root, decl, scaffold, template_rel, families, families_gap)
    if unverified is not None:
        reasons.append(unverified)
    evidence = (f"status {decl.status}, capsule_kind {kind}; template {template_rel}, its declared sha256 "
                f"matches; {verified}")
    return reasons, evidence


def eligibility_report(vault_root: Path) -> list[str]:
    """Read-only (f015219a69e7 AC8): two lists of the types the mint REGISTRY says are
    disabled. Eligible: the capsule's status holds by the registry's own gate (locked,
    or active for a tropo- capsule), capsule_kind instance-type, a mint_template that
    exists with its declared sha256 (and the rest of a human row's binding), and
    instances verified by a DISPATCHER check family or the generic leg. Every other
    disabled type is listed with each reason; evidence that cannot be resolved is
    'unresolved: <what>', never an eligibility. Nothing is written; flipping a capsule
    to human is a separate batch its principal locks."""
    lines = ["eligibility report (read-only; nothing is written): each type the mint registry says is "
             "disabled, judged on evidence read from its capsule and the registry; flipping a capsule to "
             "human is a separate batch its principal locks, never this report"]
    try:
        rows = template_leg.load_mint_registry(vault_root)
    except template_leg.TemplateLegError as exc:
        lines += [f"unresolved: the mint registry is not current ({exc}); no type is judged until it is "
                  "regenerated",
                  "eligible (0): none",
                  "not eligible: every type, unresolved until the registry is current"]
        return lines
    discovery = template_leg.discover_capsules(vault_root)
    tool_written, tool_written_gap = _tool_table(MINT_TOOL, TOOL_WRITTEN_TABLE)
    families, families_gap = _tool_table(CHECK_ONE_TOOL, CHECK_FAMILY_TABLE)
    disabled = [row for row in rows if row.get("mint_mode") == "disabled"]
    eligible, refused = [], []
    for row in disabled:
        name, rel = row["type"], row.get("capsule_path")
        decl = discovery.effective.get(name)
        if decl is None or decl.rel != rel or decl.sha256 != row.get("capsule_sha256"):
            refused.append((name, rel, [f"unresolved: the registry row names {rel}, which is not the "
                                        f"capsule that governs {name!r} here"]))
            continue
        try:
            reasons, evidence = _eligibility_verdict(
                vault_root, decl, tool_written, tool_written_gap, families, families_gap)
        except Exception as exc:  # noqa: BLE001 -- unreadable evidence is unresolved, never eligible
            reasons, evidence = [f"unresolved: its evidence cannot be read ({type(exc).__name__}: {exc})"], ""
        if reasons:
            refused.append((name, rel, reasons))
        else:
            eligible.append((name, rel, evidence))
    # Capsules with no row at all: never eligible, and said, so nothing goes unjudged.
    for rel, name, reason in template_leg.studio_registry_skips(vault_root):
        refused.append((name, rel, [f"unresolved: no registry row: {rel} is left out of the mint registry "
                                    f"({reason})"]))
    for rel, reason in discovery.malformed:
        refused.append((Path(rel).name, rel, [f"unresolved: the capsule declares no type the registry can "
                                              f"read ({reason})"]))
    lines.append(f"registry {template_leg.MINT_REGISTRY_REL.as_posix()} is current: {len(rows)} type(s); "
                 f"{len(rows) - len(disabled)} mint (human or system-only) and are not judged; "
                 f"{len(disabled)} disabled, judged below")
    lines.append(f"eligible ({len(eligible)}):" + (" none" if not eligible else
                 " status locked (or active, for a tropo- capsule), capsule_kind instance-type, a "
                 "mint_template that exists with its declared sha256, and instances verified"))
    lines += [f"  {name} ({rel}): {evidence}" for name, rel, evidence in sorted(eligible)]
    lines.append(f"not eligible ({len(refused)}):" + (" none" if not refused else ""))
    for name, rel, reasons in sorted(refused, key=lambda item: (item[0], item[1])):
        lines.append(f"  {name} ({rel})")
        lines += [f"    - {reason}" for reason in reasons]
    return lines


def build_registry_bytes(vault_root: Path) -> bytes:
    """Return byte-stable schema-v2 content from the shared registry builder."""
    try:
        return template_leg.build_mint_registry_bytes(vault_root)
    except template_leg.TemplateLegError as exc:
        raise MintRegistryGenerationError(str(exc)) from exc


def _atomic_write(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        tmp_path.unlink(missing_ok=True)


def generate_registry(
    vault_root: Path,
    output_path: Path | None = None,
    *,
    check: bool = False,
) -> Path:
    raw = build_registry_bytes(vault_root)
    path = output_path or (vault_root / template_leg.MINT_REGISTRY_REL)
    if check:
        try:
            current = path.read_bytes()
        except OSError as exc:
            raise MintRegistryGenerationError(
                f"mint registry check failed: {path} is missing or unreadable"
            ) from exc
        if current != raw:
            raise MintRegistryGenerationError(
                f"mint registry check failed: {path} is stale; regenerate it"
            )
        return path
    _atomic_write(path, raw)
    return path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Derive the disposable typed mint registry from capsule bindings."
    )
    parser.add_argument("--check", action="store_true", help="refuse if the registry is stale")
    parser.add_argument(
        "--vault-path",
        type=Path,
        default=VAULT_ROOT,
        help="Studio root (default: root containing this tool)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="test-only alternate output path",
    )
    reports = parser.add_mutually_exclusive_group()
    reports.add_argument(
        "--adoption-preflight",
        action="store_true",
        help="read-only: for each type a Studio and a Tropo capsule both declare, name "
             "both files and which governs, and list every record that would fail the "
             "other capsule's generic checks (writes nothing; exits 0)",
    )
    reports.add_argument(
        "--eligibility",
        action="store_true",
        help="read-only: two lists of the registry's disabled types, eligible to become "
             "human on evidence read from the capsule and the registry, or not, with each "
             "reason; unresolved evidence is never an eligibility (writes nothing; exits 0)",
    )
    args = parser.parse_args()
    root = args.vault_path.resolve()
    if args.adoption_preflight:
        for line in adoption_preflight_report(root):
            print(line)
        return 0
    if args.eligibility:
        for line in eligibility_report(root):
            print(line)
        return 0
    try:
        path = generate_registry(root, args.output, check=args.check)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    # A Studio/Tropo collision never stops the run, and a malformed Studio capsule
    # never stops it either: both are said loudly, by file (f015219a69e7).
    for line in template_leg.discovery_report_lines(root):
        print(line, file=sys.stderr)
    print(path)
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        raise SystemExit(main())
