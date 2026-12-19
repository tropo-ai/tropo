#!/usr/bin/env python3
"""Task f015f33ce70d (v1.106 item 7, due before the readable-filenames default moves): a parties draft links each
record it cites by the file that record is named TODAY, and verify reads every such link back.

A record is named by the readable-filenames switch as it stood WHEN THE RECORD WAS MINTED, not as it stands now: a
projection minted while the switch was on is `<slug>-<uid>.md` after the owner turns it off, and a bare one stays
`<uid>.md` after the owner turns it on. So the draft (lib/parties_draft.body_sections, which apply's fill writes and
plan builds in memory), verify's own reading of a task's Intent (tropo-extract-parties.py `_body_defects`) and verify's
byte-for-byte comparison all name a cited record through ONE helper, `parties_draft.SourceLinks`; verify also reads
every written link back and refuses one that could have opened and does not (the record is filed in vault/files under
another name, or the link names another uid). A record with no file in vault/files (kept in vault/playbooks or
vault/skills, or gone) is linked `<uid>.md` exactly as before and verifies exactly as before.

Every case runs the real commands in a disposable Studio (the extraction tests' ExtractionApplyStudio: this tree's
tools, lib, capsules and .tropo, the extraction corpus, one index build): the switch is set with
`tropo-readable-filenames.py enable|disable`, the cited source is a titled projection minted by
`tropo-import-walker.py create-sidecar`, and the draft is `tropo-extract-parties.py plan`, `apply` and `verify`.
After apply, every link in every drafted record is opened (Argus 4225).

Run:  PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_parties_links_f015f33ce70d.py -v
"""
from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from test_extraction_curation_f0151e47e6f6 import (  # noqa: E402
    EXTRACT_TOOL_REL, SALTMARSH, ExtractionApplyStudio, task_run_draft)

FLAG_TOOL = "vault/tools/tropo-readable-filenames.py"
WALKER = "vault/tools/tropo-import-walker.py"
TITLE = "Harbour Survey Notes"
SLUG_NAME = "harbour-survey-notes-{uid}.md"
LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\s]+)\)")
PRINCIPAL = "isolde-varga"
ARCHIVE_TOOL = "vault/tools/tropo-archive.py"
#: The draft's link helper, run in the disposable Studio from its root: prints the file name it links for argv[1].
HELPER = ("import sys; from pathlib import Path; sys.path.insert(0, 'vault/tools'); "
          "from lib import parties_draft; print(parties_draft.SourceLinks(Path('.'))(sys.argv[1]))")
#: A sentence of the task body that only the byte-for-byte comparison reads (verify's own reading checks the link).
TASK_PROSE = "This record is an unverified draft"


def header_uid(path: Path):
    raw = path.read_text(encoding="utf-8")
    end = raw.find("\n---\n", 3)
    fm = yaml.safe_load(raw[4:end]) if raw.startswith("---\n") and end > 0 else None
    return str(fm.get("uid")) if isinstance(fm, dict) and fm.get("uid") is not None else None


class LinksStudio(ExtractionApplyStudio):
    """The extraction apply Studio, plus the moves these cases need: the switch through its own tool, a titled
    projection through the import walker, and the draft through the extraction tool's three commands."""

    def tool(self, *args: str):
        proc = self.run("-B", *args)
        if proc.returncode != 0:
            raise AssertionError(f"FIXTURE DID NOT PLANT: {args[0]} exited {proc.returncode}: "
                                 f"{(proc.stdout + proc.stderr)[-1500:]}")
        return proc

    def switch(self, on: bool) -> None:
        self.tool(FLAG_TOOL, "enable" if on else "disable")

    def projection(self, title: str = TITLE, rebuild: bool = True) -> str:
        """A titled projection minted by the import walker, then the Studio's full index build (as a Studio rebuilds
        after an import). Returns its uid."""
        folder = self.root / "projects" / "Survey"
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / f"{title}.md"
        source.write_text("# Harbour survey notes\n\nSend the draft survey scope by Friday.\n", encoding="utf-8")
        self.tool(WALKER, "--studio-root", str(self.root), "create-sidecar", "--source", str(source),
                  "--executive", "talos")
        uid = header_uid(folder / ".tropo-studio" / f"{source.name}.tropo.md")
        if not uid:
            raise AssertionError("FIXTURE DID NOT PLANT: the walker's sidecar declares no uid")
        if rebuild:
            self.rebuild_index()
        return uid

    def manifest(self, source: str, run: str) -> Path:
        data = json.loads(json.dumps(task_run_draft(PRINCIPAL, run)).replace(SALTMARSH, source))
        folder = self.base / "manifests"
        folder.mkdir(exist_ok=True)
        path = folder / f"{run}.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
        return path

    def extract(self, *args: str) -> dict:
        proc = self.run("-B", EXTRACT_TOOL_REL, "--json", *args)
        try:
            return json.loads(proc.stdout)
        except ValueError:
            raise AssertionError(f"{args[0]} printed no JSON object (exit {proc.returncode}): "
                                 f"{(proc.stdout + proc.stderr)[-1500:]}") from None

    def drafted(self, source: str, run: str) -> dict:
        """apply then verify; {key: uid} of the records apply wrote, and verify's answer."""
        answer = self.extract("apply", str(self.manifest(source, run)))
        if answer.get("status") != "APPLIED":
            raise AssertionError(f"the draft was not applied: {answer.get('status')} {answer.get('refusal')} "
                                 f"{json.dumps(answer.get('entries'))[-800:]}")
        return {e["key"]: e["uid"] for e in answer["entries"]}

    def file_named(self, uid: str) -> Path:
        hits = [p for p in sorted((self.root / "vault" / "files").glob(f"*{uid}.md"))
                if p.name == f"{uid}.md" or p.name.endswith(f"-{uid}.md")]
        if len(hits) != 1:
            raise AssertionError(f"FIXTURE DID NOT PLANT: {len(hits)} files for {uid}: {[p.name for p in hits]}")
        return hits[0]

    def links_of(self, uid: str) -> list:
        """[(label, target)] of every link in the body of record `uid`."""
        raw = self.file_named(uid).read_text(encoding="utf-8")
        return LINK.findall(raw[raw.find("\n---\n", 3) + 5:])


class DraftsLinkTheFileAsItIsNamedToday(unittest.TestCase):
    """Each case: a titled projection minted under one switch state, the switch then left or moved, a parties draft
    citing it applied and verified. The link to the source is the file the source is named today, every link in every
    drafted record opens a file declaring the linked uid, and verify passes."""

    def setUp(self):
        self.s = LinksStudio("links")
        self.addCleanup(self.s.close)

    def assert_links_open(self, uids: dict) -> int:
        files = self.s.root / "vault" / "files"
        opened = 0
        for key, uid in uids.items():
            for label, target in self.s.links_of(uid):
                if not re.fullmatch(r"[0-9a-f]{8}|[0-9a-f]{12}", label):
                    continue
                path = files / target
                self.assertTrue(path.is_file(), f"record {key} links {label} to {target}, which does not exist")
                self.assertEqual(header_uid(path), label, f"record {key} links {label} to {target}, which "
                                                          f"declares {header_uid(path)}")
                opened += 1
        self.assertGreaterEqual(opened, 6, "FIXTURE DID NOT PLANT: too few links were read back")
        return opened

    def assert_source_link(self, uids: dict, source: str, name: str) -> None:
        for key in ("brennick", "harbour-office", "survey-scope-thread", "send-the-scope", "approve-the-drawings"):
            targets = {target for label, target in self.s.links_of(uids[key]) if label == source}
            self.assertEqual(targets, {name}, f"record {key} links its source {source} as {targets}, not {name}")

    def verified(self, run: str) -> None:
        answer = self.s.extract("verify", run)
        self.assertEqual(answer.get("status"), "VERIFIED",
                         f"verify refused a run whose links open: {answer.get('refusal')} "
                         f"{json.dumps(answer.get('defects'))[:1500]}")

    def run_case(self, minted_on, now_on, run: str) -> tuple:
        """Mint the projection with the switch `minted_on` (None: the shipped default, no flag file), move it to
        `now_on` (None: leave it), then draft, apply and verify."""
        if minted_on is not None:
            self.s.switch(minted_on)
        source = self.s.projection()
        if now_on is not None:
            self.s.switch(now_on)
        uids = self.s.drafted(source, run)
        return source, uids

    def test_a_bare_source_is_linked_as_it_always_was(self):
        source, uids = self.run_case(None, None, "bare")
        self.assert_source_link(uids, source, f"{source}.md")
        self.assert_links_open(uids)
        self.verified("bare")

    def test_a_slug_named_source_is_linked_by_its_name(self):
        source, uids = self.run_case(True, None, "slug")
        self.assert_source_link(uids, source, SLUG_NAME.format(uid=source))
        self.assert_links_open(uids)
        self.verified("slug")

    def test_argus_4225_a_source_minted_with_the_switch_on_is_still_linked_by_its_name_after_it_is_turned_off(self):
        source, uids = self.run_case(True, False, "on-then-off")
        self.assert_source_link(uids, source, SLUG_NAME.format(uid=source))
        self.assert_links_open(uids)
        self.verified("on-then-off")

    def test_a_bare_source_stays_linked_bare_after_the_switch_is_turned_on(self):
        source, uids = self.run_case(None, True, "off-then-on")
        self.assert_source_link(uids, source, f"{source}.md")
        self.assert_links_open(uids)       # the parties minted in this run are slug-named; their links open too
        self.verified("off-then-on")

    def test_a_stale_index_row_links_the_file_on_disk_and_verify_refuses_the_old_link(self):
        """A bare source's row names `vault/files/<uid>.md`. The file is then renamed to its title (`<slug>-<uid>.md`)
        and the index is not rebuilt, so the row is stale: it names a file that is gone. A draft applied now links the
        file on disk and verifies; the helper names that file; verify of the run
        drafted before the rename refuses its link, which could open and does not."""
        source = self.s.projection()
        uids = self.s.drafted(source, "before-the-rename")
        rows = [json.loads(line) for line in (self.s.root / "vault" / "00-index.jsonl").read_text(
            encoding="utf-8").splitlines() if line.strip()]
        row = next((r for r in rows if r.get("uid") == source), None)
        if row is None or row.get("path", f"vault/files/{source}.md") != f"vault/files/{source}.md":
            raise AssertionError(f"FIXTURE DID NOT PLANT: the bare source's row is {row}")
        bare = self.s.file_named(source)
        renamed = bare.with_name(SLUG_NAME.format(uid=source))
        bare.rename(renamed)

        after = self.s.drafted(source, "after-the-rename")
        self.assert_source_link(after, source, renamed.name)
        self.assert_links_open(after)
        self.verified("after-the-rename")
        named = self.s.run("-B", "-c", HELPER, source)
        self.assertEqual((named.returncode, named.stdout.strip()), (0, renamed.name),
                         f"the helper, with the row stale, did not name the file on disk: "
                         f"{named.stdout[-300:]} {named.stderr[-800:]}")
        answer = self.s.extract("verify", "before-the-rename")
        dead = [d for d in answer.get("defects") or [] if d.get("code") == "dead-link" and f"{source}.md" in d["said"]]
        self.assertTrue(answer.get("status") == "REFUSED" and dead,
                        f"verify passed links to {source}.md after the file was renamed: {answer.get('status')} "
                        f"{json.dumps(answer.get('defects'))[:1200]}")
        self.assertTrue(uids)


class TwoClaimantsAndAMissingSourceAreSaidNeverGuessed(unittest.TestCase):
    """Two files claiming one cited uid (a half-done rename): plan refuses by name and writes nothing, and verify of a
    run already written refuses naming both. A cited source whose file is gone from every home: verify passes, as at
    base (its link never opened from anything else)."""

    def setUp(self):
        self.s = LinksStudio("links-claims")
        self.addCleanup(self.s.close)

    def test_two_files_for_the_source_refuse_plan_and_verify_by_name(self):
        self.s.switch(True)
        source = self.s.projection()
        uids = self.s.drafted(source, "before-the-twin")
        slug = self.s.file_named(source)
        twin = slug.with_name(f"{source}.md")
        twin.write_bytes(slug.read_bytes())

        plan = self.s.extract("plan", str(self.s.manifest(source, "with-a-twin")))
        said = [r for r in plan.get("refusals") or [] if r.get("code") == "source-ambiguous"]
        self.assertTrue(said, f"plan did not refuse two files claiming the source: {plan.get('status')} "
                              f"{json.dumps(plan.get('refusals'))[:1200]}")
        for refusal in said:
            self.assertIn(slug.name, refusal["cause"], f"the refusal does not name {slug.name}: {refusal}")
            self.assertIn(twin.name, refusal["cause"], f"the refusal does not name {twin.name}: {refusal}")

        answer = self.s.extract("verify", "before-the-twin")
        self.assertEqual(answer.get("status"), "REFUSED", f"verify passed links to a uid two files claim: {answer}")
        causes = " ".join(d.get("said", "") for d in answer.get("defects") or [] if d.get("code") == "source-ambiguous")
        self.assertIn(slug.name, causes, f"verify does not name {slug.name}: {json.dumps(answer.get('defects'))[:1200]}")
        self.assertIn(twin.name, causes, f"verify does not name {twin.name}: {json.dumps(answer.get('defects'))[:1200]}")
        self.assertTrue(uids)

    def test_a_source_that_is_gone_from_every_home_verifies_as_it_did_before(self):
        """The source's file is removed after apply. Its `<uid>.md` link never opened from anything but that file, and
        no file in vault/files could open it now: verify passes as it did at base (contract point 1), and no dead-link
        is said."""
        source = self.s.projection()                      # bare: the shipped default
        self.s.drafted(source, "gone")
        self.s.file_named(source).unlink()
        answer = self.s.extract("verify", "gone")
        self.assertEqual(answer.get("status"), "VERIFIED", f"verify refused a link it passed at base: "
                                                           f"{json.dumps(answer.get('defects'))[:1500]}")


class SourcesOutsideVaultFilesAreLinkedAsBefore(unittest.TestCase):
    """Contract point 1 (the independent read's F1): a source whose file is not in vault/files is linked `<uid>.md`,
    the bytes the draft always wrote, and plan, apply and verify pass as at base. Moved to vault/playbooks and to
    vault/skills (then the index rebuilt, so its row names that home), each minted and drafted with the switch off and
    with it on. And an archived source (its state flipped by tropo-archive.py, its file left where it is): bare is
    linked bare, slug-named is linked by its name."""

    def setUp(self):
        self.s = LinksStudio("links-homes")
        self.addCleanup(self.s.close)

    def source_links(self, uids: dict, source: str) -> set:
        return {target for uid in uids.values() for label, target in self.s.links_of(uid) if label == source}

    def plan_apply_verify(self, source: str, run: str) -> dict:
        plan = self.s.extract("plan", str(self.s.manifest(source, run)))
        self.assertEqual(plan.get("status"), "PLAN", f"plan refused ({run}): {json.dumps(plan.get('refusals'))[:1200]}")
        uids = self.s.drafted(source, run)
        answer = self.s.extract("verify", run)
        self.assertEqual(answer.get("status"), "VERIFIED", f"verify refused ({run}): "
                                                           f"{json.dumps(answer.get('defects'))[:1500]}")
        return uids

    def test_a_source_kept_in_playbooks_or_skills_is_linked_and_verified_as_before_in_either_switch_state(self):
        cases = []
        for home in ("vault/playbooks", "vault/skills"):
            for on in (False, True):
                self.s.switch(on)
                uid = self.s.projection(f"Notes {home.split('/')[1]} {'on' if on else 'off'}", rebuild=False)
                filed = self.s.file_named(uid)
                (self.s.root / home).mkdir(parents=True, exist_ok=True)
                filed.rename(self.s.root / home / filed.name)
                cases.append((home, on, uid, filed.name))
        self.s.rebuild_index()
        rows = {json.loads(line)["uid"]: json.loads(line) for line in (self.s.root / "vault" / "00-index.jsonl")
                .read_text(encoding="utf-8").splitlines() if line.strip()}
        for home, on, uid, name in cases:
            with self.subTest(home=home, switch="on" if on else "off"):
                if rows.get(uid, {}).get("path") != f"{home}/{name}":
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the row of {uid} is {rows.get(uid)}")
                self.s.switch(on)
                uids = self.plan_apply_verify(uid, f"{home.split('/')[1]}-{'on' if on else 'off'}")
                self.assertEqual(self.source_links(uids, uid), {f"{uid}.md"},
                                 f"a source kept in {home} is not linked as before")

    def test_an_archived_source_is_linked_by_the_file_it_still_has(self):
        for on in (False, True):
            with self.subTest(minted="on" if on else "off"):
                self.s.switch(on)
                uid = self.s.projection(f"Archived notes {'on' if on else 'off'}")
                name = self.s.file_named(uid).name
                if name != (f"archived-notes-on-{uid}.md" if on else f"{uid}.md"):
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the source is named {name}")
                self.s.tool(ARCHIVE_TOOL, uid, "--reason", "fixture: an archived source", "--actor", "talos")
                archived = [json.loads(line) for line in (self.s.root / "vault" / "00-archive-index.jsonl")
                            .read_text(encoding="utf-8").splitlines() if line.strip()]
                if not any(row.get("uid") == uid for row in archived):
                    raise AssertionError(f"FIXTURE DID NOT PLANT: {uid} is not in the archive index")
                uids = self.plan_apply_verify(uid, f"archived-{'on' if on else 'off'}")
                self.assertEqual(self.source_links(uids, uid), {name}, "an archived source is not linked by its file")


class VerifyComparesTheBodyByteForByte(unittest.TestCase):
    """The independent read's F3: a drafted record's body edited after apply, in a sentence only the byte-for-byte
    comparison reads (the task's Intent prose; verify's own reading checks only its link), is refused naming the body,
    with a bare source and with a slug-named one."""

    def setUp(self):
        self.s = LinksStudio("links-body")
        self.addCleanup(self.s.close)

    def test_a_body_edited_after_apply_is_refused_with_a_bare_and_a_slug_named_source(self):
        for on in (False, True):
            with self.subTest(source="slug-named" if on else "bare"):
                self.s.switch(on)
                source = self.s.projection(f"Body notes {'on' if on else 'off'}")
                run = f"body-{'on' if on else 'off'}"
                uids = self.s.drafted(source, run)
                path = self.s.file_named(uids["send-the-scope"])
                text = path.read_text(encoding="utf-8")
                if text.count(TASK_PROSE) != 1:
                    raise AssertionError(f"FIXTURE DID NOT PLANT: the task body holds {TASK_PROSE!r} "
                                         f"{text.count(TASK_PROSE)} times")
                path.write_text(text.replace(TASK_PROSE, "This record is a reviewed draft"), encoding="utf-8")
                answer = self.s.extract("verify", run)
                said = [d for d in answer.get("defects") or [] if d.get("record") == uids["send-the-scope"]
                        and d.get("field") == "body" and d.get("code") == "altered-field"]
                self.assertTrue(answer.get("status") == "REFUSED" and said,
                                f"verify passed a body edited after apply: {answer.get('status')} "
                                f"{json.dumps(answer.get('defects'))[:1200]}")


if __name__ == "__main__":
    unittest.main()
