"""Item 7, slice 1 (task f01566e2bc2a): readers accept `<slug>-<uid>.md` beside `<uid>.md`.

Every test builds a disposable Studio, copies the tools into it (hard links where the file
system allows, so `Path(__file__).resolve().parents[2]` is the disposable root), and puts a
bare record and a slug-named record side by side. Each reader is driven through its real
command line where it has one; where it has none, through the function the command line calls.

The `studio` fixture runs every test twice: with no readable-filenames flag (the shipped
default, so whatever works on a bare record today must still work) and with the flag on.
Resolvers never consult the flag, so both runs must agree.

Two files claiming one uid is a real state (a half-done rename). Each cured reader either
refuses by name or degrades with a note, and none writes into either file.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

WORKTREE = Path(__file__).resolve().parents[3]
TOOLS = WORKTREE / "vault" / "tools"


def _link_tree(source: Path, target: Path) -> None:
    def ignore(_directory, names):
        return [name for name in names if name in ("tests", "__pycache__")]

    def place(src, dst):
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)

    shutil.copytree(source, target, ignore=ignore, copy_function=place)


class Studio:
    def __init__(self, root: Path, flag_on: bool) -> None:
        self.root = root.resolve()
        for rel in ("vault/files", "vault/agents", ".tropo", "agents"):
            (self.root / rel).mkdir(parents=True, exist_ok=True)
        _link_tree(TOOLS, self.root / "vault" / "tools")
        _link_tree(WORKTREE / ".tropo" / "scripts", self.root / ".tropo" / "scripts")
        if flag_on:
            flag = self.root / ".tropo-studio" / "readable-filenames.json"
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.write_text(json.dumps({"schema_version": 1, "enabled": True}))
        self._modules: dict = {}

    def put(self, uid: str, fields: dict, *, name: str | None = None,
            home: str = "vault/files", body: str = "Body.\n") -> Path:
        path = self.root / home / (name or f"{uid}.md")
        lines = [f"uid: {uid}"] + [f"{key}: {json.dumps(value) if isinstance(value, (list, dict)) else value}"
                                    for key, value in fields.items()]
        path.write_text("---\n" + "\n".join(lines) + "\n---\n\n" + body, encoding="utf-8")
        return path

    def twin(self, path: Path, name: str) -> Path:
        """A second file claiming the same uid: a half-done rename."""
        other = path.parent / name
        other.write_bytes(path.read_bytes())
        return other

    def index(self, rows: list) -> None:
        (self.root / "vault" / "00-index.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    def run(self, tool: str, *args: str, stdin=subprocess.DEVNULL) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(self.root / "vault" / "tools" / tool), *args],
                              cwd=self.root, capture_output=True, text=True, timeout=120, stdin=stdin)

    def load(self, tool: str):
        """The disposable Studio's copy, so every root it derives from `__file__` is this one."""
        if tool not in self._modules:
            tools = str(self.root / "vault" / "tools")
            if tools not in sys.path:
                sys.path.insert(0, tools)
            if tool.startswith("lib/"):
                module = importlib.import_module("lib." + tool[4:-3])
                assert Path(module.__file__).resolve().is_relative_to(self.root) if hasattr(Path, "is_relative_to") \
                    else str(Path(module.__file__).resolve()).startswith(str(self.root))
            else:
                alias = "slice1_" + tool.replace("-", "_").replace(".py", "") + "_" + str(id(self))
                spec = importlib.util.spec_from_file_location(alias, self.root / "vault" / "tools" / tool)
                module = importlib.util.module_from_spec(spec)
                sys.modules[alias] = module  # dataclasses look their module up by name
                spec.loader.exec_module(module)
            self._modules[tool] = module
        return self._modules[tool]

    def snapshot(self) -> dict:
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for home in ("vault/files", "vault/agents") for p in sorted((self.root / home).glob("*.md"))}


@pytest.fixture(params=["flag-off", "flag-on"])
def studio(request, tmp_path):
    tools = None
    built = Studio(tmp_path / "studio", request.param == "flag-on")
    tools = str(built.root / "vault" / "tools")
    saved = {name: module for name, module in sys.modules.items() if name == "lib" or name.startswith("lib.")}
    for name in saved:
        del sys.modules[name]
    try:
        yield built
    finally:
        for name in [n for n in sys.modules if n == "lib" or n.startswith("lib.")]:
            del sys.modules[name]
        sys.modules.update(saved)
        while tools in sys.path:
            sys.path.remove(tools)


def project(title: str) -> dict:
    return {"type": "project", "title": f'"{title}"', "status": "active", "state": "active"}


# ── Item 1: project navigation board (81e168d6.py) ──────────────────────────────────────

def _nav(studio: Studio, slug: str) -> Path:
    return studio.root / "00-tropo-nav" / "00-tropo-active" / slug / "board.md"


def test_item1_board_renders_for_bare_and_slug_named_project_with_a_stale_index(studio):
    studio.put("aaaa0001", project("Bare Garden"))
    studio.put("aaaa0002", project("Slug Garden"), name="slug-garden-aaaa0002.md")
    # The index row still names the bare file: it was built before the rename.
    studio.index([
        {"uid": "aaaa0001", "type": "project", "title": "Bare Garden", "path": "vault/files/aaaa0001.md"},
        {"uid": "aaaa0002", "type": "project", "title": "Slug Garden", "path": "vault/files/aaaa0002.md"},
    ])
    result = studio.run("81e168d6.py", "--apply")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _nav(studio, "bare-garden").is_file(), result.stdout + result.stderr
    assert _nav(studio, "slug-garden").is_file(), result.stdout + result.stderr
    assert "aaaa0002" in _nav(studio, "slug-garden").read_text()


def test_item1_board_two_files_for_one_project_render_no_board_and_say_so(studio):
    studio.put("aaaa0001", project("Bare Garden"))
    first = studio.put("aaaa0003", project("Twin Garden"), name="twin-garden-aaaa0003.md")
    studio.twin(first, "aaaa0003.md")
    studio.index([{"uid": u, "type": "project", "title": t} for u, t in
                  (("aaaa0001", "Bare Garden"), ("aaaa0003", "Twin Garden"))])
    before = studio.snapshot()
    result = studio.run("81e168d6.py", "--apply")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _nav(studio, "bare-garden").is_file()
    assert not _nav(studio, "twin-garden").exists()
    assert "aaaa0003" in result.stderr and "claim" in result.stderr
    assert studio.snapshot() == before


# ── Item 2: pipeline activation (e337f1dd.py) ───────────────────────────────────────────

def _pipeline_studio(studio: Studio) -> None:
    minted = studio.run("tropo-mint-id.py", "--kind", "studio")
    assert minted.returncode == 0, minted.stdout + minted.stderr


def _activations(studio: Studio) -> list:
    found = []
    for path in (studio.root / "vault" / "files").glob("*.md"):
        text = path.read_text()
        if "type: activation" in text:
            found.append(text)
    return found


def test_item2_activate_against_slug_named_dev_spec_and_bare_pipeline(studio):
    _pipeline_studio(studio)
    studio.put("aaaa1111", {"type": "pipeline", "name": "test-pipe", "title": "Test pipe", "status": "active"})
    studio.put("bbbb2222", {"type": "dev-spec", "title": "Spec", "stage": "active", "status": "locked"},
               name="readable-spec-bbbb2222.md")
    result = studio.run("e337f1dd.py", "--pipeline-uid", "aaaa1111", "--activated-by", "user",
                        "--dev-spec-uid", "bbbb2222")
    assert "does not resolve" not in result.stderr, result.stderr
    assert result.returncode == 0, result.stdout + result.stderr
    assert any("dev_spec_uid: \"bbbb2222\"" in text for text in _activations(studio))


def test_item2_activate_slug_named_pipeline_with_bare_dev_spec(studio):
    _pipeline_studio(studio)
    studio.put("aaaa3333", {"type": "pipeline", "name": "test-pipe", "title": "Test pipe", "status": "active"},
               name="test-pipe-aaaa3333.md")
    studio.put("bbbb4444", {"type": "dev-spec", "title": "Spec", "stage": "active", "status": "locked"})
    result = studio.run("e337f1dd.py", "--pipeline-uid", "aaaa3333", "--activated-by", "user",
                        "--dev-spec-uid", "bbbb4444")
    assert "does not resolve" not in result.stderr, result.stderr
    assert result.returncode == 0, result.stdout + result.stderr
    assert any("pipeline_uid: aaaa3333" in text or 'pipeline_uid: "aaaa3333"' in text
               for text in _activations(studio))


def test_item2_activate_without_dev_spec_reads_slug_named_pipeline_for_its_warning(studio):
    _pipeline_studio(studio)
    studio.put("aaaa5555", {"type": "pipeline", "name": "dev-pipeline", "title": "Dev", "status": "active"},
               name="dev-pipeline-aaaa5555.md")
    result = studio.run("e337f1dd.py", "--pipeline-uid", "aaaa5555", "--activated-by", "user")
    assert "without --dev-spec-uid" in result.stderr, result.stdout + result.stderr


def test_item2_two_files_for_the_dev_spec_refuse_and_write_nothing(studio):
    _pipeline_studio(studio)
    studio.put("aaaa1111", {"type": "pipeline", "name": "test-pipe", "title": "Test pipe", "status": "active"})
    spec = studio.put("bbbb2222", {"type": "dev-spec", "title": "Spec", "stage": "active", "status": "locked"},
                      name="readable-spec-bbbb2222.md")
    studio.twin(spec, "bbbb2222.md")
    before = studio.snapshot()
    result = studio.run("e337f1dd.py", "--pipeline-uid", "aaaa1111", "--activated-by", "user",
                        "--dev-spec-uid", "bbbb2222")
    assert result.returncode != 0
    assert "claim" in result.stderr and "bbbb2222" in result.stderr, result.stderr
    assert studio.snapshot() == before


def test_item2_two_files_for_the_pipeline_refuse_and_write_nothing(studio):
    _pipeline_studio(studio)
    pipe = studio.put("aaaa3333", {"type": "pipeline", "name": "test-pipe", "title": "Test pipe", "status": "active"},
                      name="test-pipe-aaaa3333.md")
    studio.twin(pipe, "aaaa3333.md")
    studio.put("bbbb4444", {"type": "dev-spec", "title": "Spec", "stage": "active", "status": "locked"})
    before = studio.snapshot()
    result = studio.run("e337f1dd.py", "--pipeline-uid", "aaaa3333", "--activated-by", "user",
                        "--dev-spec-uid", "bbbb4444")
    assert result.returncode != 0
    assert "claim" in result.stderr and "aaaa3333" in result.stderr, result.stdout + result.stderr
    assert studio.snapshot() == before


# ── Item 3: boot, compact recovery, retirement ──────────────────────────────────────────

SOUL = "## §Soul\n\nI keep the garden and I write down what I see in it, every day.\n"


def _agent(studio: Studio, slug: str, agent_uid: str, *, entry_name: str | None = None,
           charter_uid: str | None = None, charter_name: str | None = None) -> Path:
    pointer = studio.root / "agents" / slug / f"{slug}-activation.md"
    pointer.parent.mkdir(parents=True, exist_ok=True)
    extra = f"charter_uid: {charter_uid}\n" if charter_uid else ""
    pointer.write_text(f"---\nagent: {slug}\nagent_uid: {agent_uid}\n{extra}---\n\n# {slug}\n")
    entry = studio.put(agent_uid, {"type": "agent", "agent": slug, "party_uid": "cccc0001",
                                   "agent_root_uid": "cccc0002", "generation": "X1", "status": "ACTIVE"},
                       name=entry_name, home="vault/agents",
                       body=SOUL + '\n## Boot-Extension\n\n<!-- tropo-boot-read {"id": "readme", "path": "README.md", "applicability": "if-present"} -->\n'
                            "\n## §Status-Notes\n\n- X0 RETIRED\n")
    if charter_uid:
        studio.put(charter_uid, {"type": "charter", "title": "Charter"}, name=charter_name,
                   body="## §Soul\n\nThe charter soul, long enough to count as a soul for the boot.\n")
    return entry


def test_item3_boot_identity_soul_reads_slug_named_entry(studio):
    _agent(studio, "bare", "dddd0001")
    _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    for slug in ("bare", "named"):
        result = studio.run("tropo-boot-identity.py", "--vault-root", str(studio.root), "soul",
                            "--agent", slug, "--json", "--no-journal")
        assert result.returncode == 0, result.stdout + result.stderr
        payload = json.loads(result.stdout)
        assert payload["shape"] == "A", (slug, payload)
        assert "garden" in payload["soul_text"], (slug, payload)
    named = json.loads(studio.run("tropo-boot-identity.py", "--vault-root", str(studio.root), "soul",
                                  "--agent", "named", "--json", "--no-journal").stdout)
    assert named["source"] == "vault/agents/named-agent-dddd0002.md"


def test_item3_boot_identity_charter_uid_reads_slug_named_charter(studio):
    pointer = studio.root / "agents" / "silas" / "silas-activation.md"
    pointer.parent.mkdir(parents=True)
    pointer.write_text("---\nagent: silas\ncharter_uid: eeee0001\n---\n")
    studio.put("eeee0001", {"type": "charter", "title": "Charter"}, name="silas-charter-eeee0001.md",
               body="## §Soul\n\nThe charter soul, long enough to count as a soul for the boot, and then some more.\n")
    result = studio.run("tropo-boot-identity.py", "--vault-root", str(studio.root), "soul",
                        "--agent", "silas", "--json", "--no-journal")
    payload = json.loads(result.stdout)
    assert payload["shape"] == "D", payload
    assert payload["source"] == "vault/files/silas-charter-eeee0001.md", payload


def test_item3_boot_identity_two_files_name_both_and_resolve_neither(studio):
    entry = _agent(studio, "twin", "dddd0003", entry_name="twin-agent-dddd0003.md")
    studio.twin(entry, "dddd0003.md")
    result = studio.run("tropo-boot-identity.py", "--vault-root", str(studio.root), "soul",
                        "--agent", "twin", "--json", "--no-journal")
    payload = json.loads(result.stdout)
    assert payload["shape"] != "A", payload
    assert any("claim" in why for why in payload["tried"]), payload


def test_item3_boot_reads_manifest_finds_slug_named_entry_and_charter(studio):
    _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    boot_reads = studio.load("lib/boot_reads.py")
    binding, items = boot_reads.manifest_for(studio.root, agent="named")
    assert any(item.get("path") == "README.md" for item in items), (binding, items)
    pointer = studio.root / "agents" / "silas" / "silas-activation.md"
    pointer.parent.mkdir(parents=True)
    pointer.write_text("---\nagent: silas\ncharter_uid: eeee0001\n---\n")
    studio.put("eeee0001", {"type": "charter"}, name="silas-charter-eeee0001.md",
               body='## Boot-Extension\n\n<!-- tropo-boot-read {"id": "charter", "path": "CHARTER.md", "applicability": "if-present"} -->\n')
    binding, items = boot_reads.manifest_for(studio.root, agent="silas")
    assert any(item.get("path") == "CHARTER.md" for item in items), (binding, items)


def test_item3_boot_reads_two_files_refuse_by_name(studio):
    entry = _agent(studio, "twin", "dddd0003", entry_name="twin-agent-dddd0003.md")
    studio.twin(entry, "dddd0003.md")
    boot_reads = studio.load("lib/boot_reads.py")
    with pytest.raises(ValueError, match="claim"):
        boot_reads.manifest_for(studio.root, agent="twin")


def test_item3_compact_continue_card_reads_slug_named_entry(studio):
    _agent(studio, "bare", "dddd0001")
    _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    tool = studio.load("tropo-compact-continue.py")
    for slug, rel in (("bare", "vault/agents/dddd0001.md"), ("named", "vault/agents/named-agent-dddd0002.md")):
        card = tool.identity_card(studio.root, slug, {"gen": "X1"})
        assert card["party_uid"] == "cccc0001", (slug, card)
        assert card["agent_root_uid"] == "cccc0002", (slug, card)
        assert card["unified_entry"] == rel, (slug, card)
        assert (studio.root / card["unified_entry"]).is_file()


def test_item3_compact_continue_card_two_files_degrade_with_a_note(studio):
    entry = _agent(studio, "twin", "dddd0003", entry_name="twin-agent-dddd0003.md")
    studio.twin(entry, "dddd0003.md")
    card = studio.load("tropo-compact-continue.py").identity_card(studio.root, "twin", {"gen": "X1"})
    assert card["party_uid"] is None and card["unified_entry"] is None, card
    assert "claim" in (card.get("unified_entry_problem") or ""), card


def test_item3_lineage_resolve_entry_finds_slug_named_entry(studio):
    _agent(studio, "bare", "dddd0001")
    named = _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    lineage = studio.load("tropo-lineage.py")
    assert lineage.resolve_entry(studio.root, "bare") == studio.root / "vault/agents/dddd0001.md"
    assert lineage.resolve_entry(studio.root, "named").resolve() == named.resolve()


def test_item3_lineage_two_files_resolve_none_and_sync_writes_neither(studio, capsys):
    entry = _agent(studio, "twin", "dddd0003", entry_name="twin-agent-dddd0003.md")
    studio.twin(entry, "dddd0003.md")
    lineage = studio.load("tropo-lineage.py")
    before = studio.snapshot()
    assert lineage.resolve_entry(studio.root, "twin") is None
    assert lineage.sync_entry(studio.root, "twin", {"status": "RETIRED"}) is False
    assert "claim" in capsys.readouterr().err
    assert studio.snapshot() == before


def _activation(studio: Studio, uid: str, slug: str, *, name: str | None = None, status: str = "active") -> Path:
    return studio.put(uid, {"type": "activation", "agent": slug, "generation": "X1", "status": status,
                            "activated_by": "user", "activated_at": "2026-12-01", "agent_class": "executive"},
                      name=name)


def test_item3_activation_entry_update_writes_into_slug_named_entry(studio):
    bare = _activation(studio, "ffff0001", "bare")
    named = _activation(studio, "ffff0002", "named", name="named-x1-activation-ffff0002.md")
    for uid, path in (("ffff0001", bare), ("ffff0002", named)):
        result = studio.run("40b2f455.py", "update", "--activation-uid", uid, "--field", "note", "--value", "seen")
        assert result.returncode == 0, result.stdout + result.stderr
        assert 'note: "seen"' in path.read_text() or "note: seen" in path.read_text(), path.read_text()
    assert not (studio.root / "vault/files/ffff0002.md").exists()


def test_item3_activation_entry_close_dry_run_reads_slug_named_entry(studio):
    _activation(studio, "ffff0002", "named", name="named-x1-activation-ffff0002.md")
    result = studio.run("40b2f455.py", "close", "--activation-uid", "ffff0002", "--target-status", "stale",
                        "--dry-run")
    assert "not found" not in result.stderr, result.stderr
    assert "DRY RUN OK: ffff0002" in result.stdout, result.stdout + result.stderr


def test_item3_activation_entry_two_files_refuse_update_and_close(studio):
    first = _activation(studio, "ffff0003", "twin", name="twin-x1-activation-ffff0003.md")
    studio.twin(first, "ffff0003.md")
    before = studio.snapshot()
    for args in (("update", "--activation-uid", "ffff0003", "--field", "note", "--value", "seen"),
                 ("close", "--activation-uid", "ffff0003", "--target-status", "stale", "--dry-run")):
        result = studio.run("40b2f455.py", *args)
        assert result.returncode != 0, (args, result.stdout, result.stderr)
        assert "claim" in result.stderr, (args, result.stderr)
    assert studio.snapshot() == before


def test_item3_activation_unified_entry_lookup_reads_slug_named_entry(studio):
    named = _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    tool = studio.load("40b2f455.py")
    assert Path(tool._resolve_agent_identity_path("named")).resolve() == named.resolve()


def test_item3_retire_flips_slug_named_activation(studio):
    path = _activation(studio, "ffff0004", "named", name="named-x1-activation-ffff0004.md")
    card = _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    result = studio.run("tropo-retire.py", "--activation-uid", "ffff0004", "--no-transfer",
                        "--vault-root", str(studio.root))
    assert "does not resolve" not in result.stderr, result.stderr
    assert result.returncode == 0, result.stdout + result.stderr
    assert "status: retired" in path.read_text(), path.read_text()
    assert not (studio.root / "vault/files/ffff0004.md").exists()
    # The card sync skips the record being retired under its slug name too, so it does not
    # read that record as a second live generation and leave the card ACTIVE.
    assert "still live" not in result.stderr, result.stderr
    assert "status: RETIRED" in card.read_text(), card.read_text()


def test_item3_retire_two_files_refuse_and_write_nothing(studio):
    path = _activation(studio, "ffff0005", "twin", name="twin-x1-activation-ffff0005.md")
    studio.twin(path, "ffff0005.md")
    before = studio.snapshot()
    result = studio.run("tropo-retire.py", "--activation-uid", "ffff0005", "--no-transfer",
                        "--vault-root", str(studio.root))
    assert result.returncode != 0
    assert "claim" in result.stderr, result.stderr
    assert studio.snapshot() == before


def test_item3_retire_driver_status_notes_reads_slug_named_entry(studio):
    _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    driver = studio.load("tropo-retire-driver.py")
    ok, why = driver.observe_status_notes(studio.root, "named", "X0", "dddd0002")
    assert "does not exist" not in why, why
    assert ok is True, why
    entry = _agent(studio, "twin", "dddd0003", entry_name="twin-agent-dddd0003.md")
    studio.twin(entry, "dddd0003.md")
    ok, why = driver.observe_status_notes(studio.root, "twin", "X0", "dddd0003")
    assert ok is False and "claim" in why, why


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=root, check=True,
                   capture_output=True, text=True)


def test_item3_retire_driver_one_commit_counts_slug_named_entry(studio):
    _agent(studio, "named", "dddd0002", entry_name="named-agent-dddd0002.md")
    letter = studio.root / "agents/named/transfers/X1.md"
    letter.parent.mkdir(parents=True)
    letter.write_text("letter\n")
    memories = studio.root / "agents/named/.tropo-capsule/memory/agent-memories.jsonl"
    memories.parent.mkdir(parents=True)
    memories.write_text("{}\n")
    log = studio.root / "library/captains-log.md"
    log.parent.mkdir(parents=True)
    log.write_text("log\n")
    _git(studio.root, "init", "-q")
    _git(studio.root, "add", "agents/named", "library", "vault/agents")
    _git(studio.root, "commit", "-q", "-m", "retire X1")
    driver = studio.load("tropo-retire-driver.py")
    ok, why = driver.observe_one_commit(studio.root, "named", "X1", "dddd0002")
    assert ok is True, why


# ── Item 6: the validate pass ───────────────────────────────────────────────────────────

@pytest.fixture(scope="module", params=["flag-off", "flag-on"])
def validated(request, tmp_path_factory):
    """One run of the validate command line over every item-6 case, per flag state.

    A validate run costs about thirty seconds, so the cases share one disposable Studio and
    each test reads its own lines out of the one output. Every slug-named case has a bare
    twin under a different uid, which must report exactly what it reported before.

    The index is stale for every slug-named record: its row names `vault/files/<uid>.md`,
    where the record lived before it was renamed, and `abab0008` has no row at all.
    """
    studio = Studio(tmp_path_factory.mktemp("validated") / "studio", request.param == "flag-on")
    # governed_by_version (validate :2959): the target's version is read.
    studio.put("abab0001", {"type": "capsule", "title": "Rules", "version": '"2.0"'}, name="rules-abab0001.md")
    studio.put("abab0002", {"type": "note", "title": "Cites", "governed_by": "abab0001",
                            "governed_by_version": '"1.0"'})
    studio.put("abae0001", {"type": "capsule", "title": "Bare rules", "version": '"2.0"'})
    studio.put("abae0002", {"type": "note", "title": "Cites bare", "governed_by": "abae0001",
                            "governed_by_version": '"1.0"'})
    # tier check (validate :5187): a tier-1 sidecar's projection.
    for uid, name in (("abab0005", "report-abab0005.md"), ("abae0005", None)):
        sidecar = studio.root / "docs" / ".tropo-studio" / f"report-{uid}.docx.tropo.md"
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(f"---\nuid: {uid}\ngovernance: tier-1-sidecar\n---\n")
        studio.put(uid, {"type": "external-artifact", "title": "Report"}, name=name)
    # working-copy lineage and sidecar equivalence (validate :5430, :5477).
    studio.put("abab0006", {"type": "external-artifact", "title": "Deck"}, name="deck-abab0006.md")
    studio.put("abab0007", {"type": "working-copy", "title": "Copy", "derived_from": ["abab0006"]})
    studio.put("abae0006", {"type": "external-artifact", "title": "Bare deck"})
    studio.put("abae0007", {"type": "working-copy", "title": "Bare copy", "derived_from": ["abae0006"]})
    # stale-index triage (validate :1917): a reference to a record the index has no row for.
    studio.put("abab0008", {"type": "note", "title": "Target"}, name="target-abab0008.md")
    studio.put("abab0009", {"type": "note", "title": "Source", "relates_to": ["abab0008"]})
    # two files for one uid: a governed_by target caught mid-rename.
    twin = studio.put("abac0001", {"type": "capsule", "title": "Twin rules", "version": '"2.0"'},
                      name="twin-rules-abac0001.md")
    studio.twin(twin, "abac0001.md")
    studio.put("abac0002", {"type": "note", "title": "Cites twin", "governed_by": "abac0001",
                            "governed_by_version": '"1.0"'})
    rows = []
    for path in sorted((studio.root / "vault" / "files").glob("*.md")):
        uid = next(line[5:].strip() for line in path.read_text().splitlines() if line.startswith("uid: "))
        if uid != "abab0008" and not any(row["uid"] == uid for row in rows):
            rows.append({"uid": uid, "path": f"vault/files/{uid}.md"})
    studio.index(rows)
    before = studio.snapshot()
    result = studio.run("tropo-validate.py", "--vault-path", str(studio.root), "--no-emit", "-v")
    out = result.stdout + result.stderr
    assert "Summary:" in out, out[-2000:]
    return out, before, studio.snapshot()


def test_item6_validate_governed_by_version_reads_slug_named_target(validated):
    out = validated[0]
    assert "governed_by_version '1.0' does not match abae0001" in out
    assert "governed_by_version '1.0' does not match abab0001" in out


def test_item6_validate_tier_check_accepts_slug_named_projection(validated):
    out = validated[0]
    assert "uid abae0005 has no vault projection" not in out
    assert "uid abab0005 has no vault projection" not in out


def test_item6_validate_working_copy_lineage_reads_slug_named_projection(validated):
    out = validated[0]
    for uid in ("abae0006", "abab0006"):
        assert f"derived_from: '{uid}' does not resolve" not in out
        # The sidecar-equivalence check reaches the projection, and names its missing field.
        assert f"projection '{uid}' has no source_sidecar field" in out, uid


def test_item6_validate_stale_index_triage_finds_slug_named_file(validated):
    out = validated[0]
    assert "references abab0008 which exists on disk but is not in" in out


def test_item6_validate_two_files_are_named_not_chosen(validated):
    out, before, after = validated
    assert "does not match abac0001" not in out
    assert any("abac0001" in line and "claim" in line for line in out.splitlines())
    assert before == after


def test_item6_capability_catalog_keeps_trigger_fields_of_slug_named_tool(studio):
    studio.put("acac0001", {"type": "tool", "title": "Bare tool", "trigger_description": '"bare trigger"'})
    studio.put("acac0002", {"type": "tool", "title": "Named tool", "trigger_description": '"named trigger"'},
               name="named-tool-acac0002.md")
    studio.index([{"uid": "acac0001", "type": "tool", "title": "Bare tool", "path": "vault/files/acac0001.md"},
                  {"uid": "acac0002", "type": "tool", "title": "Named tool", "path": "vault/files/acac0002.md"}])
    catalogs = studio.load("tropo-generate-capability-catalogs.py")
    catalogs.ships_in_box = lambda resolver, rec: True
    rows = {row["uid"]: row for row in catalogs.collect_tools(studio.root)}
    assert rows["acac0001"]["trigger_description"] == "bare trigger"
    assert rows["acac0002"]["trigger_description"] == "named trigger", rows


def test_item6_capability_membership_reads_slug_named_pipeline(studio):
    membership = studio.load("tropo-validate-capability-membership.py")
    hub = sorted(membership.SUBSYSTEM_HUBS)[0]
    studio.put("adad0001", {"type": "pipeline", "subsystem_hub": hub}, name="the-pipe-adad0001.md")
    assert membership.derive_pipeline_type_hubs(["adad0001"]) == {hub}


def test_item6_canonical_l0_classifies_slug_named_source_as_stale_not_absent(studio):
    studio.put("aeae0001", {"type": "subsystem-hub", "title": "Hub"}, name="the-hub-aeae0001.md")
    studio.put("aeae0002", {"type": "subsystem-hub", "title": "Hub two"})
    l0 = studio.load("tropo-validate-canonical-l0.py")
    result = l0.classify_missing(studio.root, [{"uid": "aeae0001"}, {"uid": "aeae0002"}])
    assert [row["uid"] for row in result["stale_derived_surface"]] == ["aeae0001", "aeae0002"], result
    assert result["stale_derived_surface"][0]["source_path"] == "vault/files/the-hub-aeae0001.md"
    assert result["source_absent"] == []


# ── Loop activation (2e5c81d3.py) ───────────────────────────────────────────────────────

LOOP = {"type": "loop", "name": "garden-loop", "version": 1, "goal": {"authored_by": "mike"}}


def test_loop_activate_finds_bare_and_slug_named_loop(studio):
    studio.put("afaf0001", LOOP)
    studio.put("afaf0002", LOOP, name="garden-loop-afaf0002.md")
    for uid in ("afaf0001", "afaf0002"):
        result = studio.run("2e5c81d3.py", uid)
        assert "not found" not in result.stdout, result.stdout
        assert "LOOP ACTIVATION: garden-loop" in result.stdout, result.stdout + result.stderr


def test_loop_activate_does_not_bind_a_longer_uid_that_starts_with_the_one_asked_for(studio):
    studio.put("afaf0003abcd", LOOP)
    result = studio.run("2e5c81d3.py", "afaf0003")
    assert "not found" in result.stdout, result.stdout + result.stderr
    assert "LOOP ACTIVATION" not in result.stdout


def test_loop_activate_two_files_refuse(studio):
    path = studio.put("afaf0004", LOOP, name="garden-loop-afaf0004.md")
    studio.twin(path, "afaf0004.md")
    result = studio.run("2e5c81d3.py", "afaf0004")
    assert result.returncode != 0
    assert "claim" in result.stdout + result.stderr, result.stdout + result.stderr
    assert "LOOP ACTIVATION" not in result.stdout


# ── Found by the independent read, talos-t137 and Argus 4196 ────────────────────────────

def test_a_bare_record_whose_header_names_no_uid_is_still_read(studio):
    """The resolver checks headers, so it returns nothing for a hand-written file without a uid line. The bare name is what
    keeps such a charter or entry booting, as it did before."""
    studio.put("aaaa0001", {"type": "agent"}, home="vault/agents")
    path = studio.root / "vault" / "agents" / "aaaa0009.md"
    path.write_text("---\ntype: agent\n---\n\n## Soul\nsteady\n", encoding="utf-8")
    identity = studio.load("lib/boot_identity.py")
    found, rel, problem = identity.governed_record(studio.root, "aaaa0009", "vault/agents")
    assert (found, rel, problem) == (studio.root / "vault" / "agents" / "aaaa0009.md", "vault/agents/aaaa0009.md", None)


def test_a_stray_file_with_an_endless_header_does_not_stop_a_boot_read(studio):
    studio.put("aaaa0001", {"type": "agent"}, home="vault/agents")
    (studio.root / "vault" / "agents" / "junk-aaaa0001.md").write_text("---\n" + "x: y\n" * 250_000, encoding="utf-8")
    identity = studio.load("lib/boot_identity.py")
    found, _rel, problem = identity.governed_record(studio.root, "aaaa0001", "vault/agents")
    assert found is not None and found.name == "aaaa0001.md" and problem is None


def test_a_team_segment_activation_still_knows_itself_at_retirement(studio):
    """`abcd-12345678` is a valid uid whose name also reads as slug + uid. Retiring it must not find itself as
    'another live activation' and leave the card active."""
    studio.put("abcd-12345678", {"type": "activation", "agent": "zed", "status": "active"})
    retire = studio.load("tropo-retire.py")
    assert retire.other_live_activation_exists(studio.root, "abcd-12345678", "zed") is None
    studio.put("aaaa0007", {"type": "activation", "agent": "zed", "status": "active"}, name="zed-run-aaaa0007.md")
    assert retire.other_live_activation_exists(studio.root, "abcd-12345678", "zed") == "aaaa0007"


def test_a_slug_named_project_board_links_to_the_files_as_they_are_named(studio):
    """Argus 4196: the slug record gets the same single board, with links that work."""
    studio.put("aaaa0002", project("Slug Garden"), name="slug-garden-aaaa0002.md")
    child = project("Slug Bed")
    child["member_of"] = ["aaaa0002"]
    studio.put("aaaa0004", child, name="slug-bed-aaaa0004.md")
    studio.index([{"uid": "aaaa0002", "type": "project", "title": "Slug Garden"},
                  {"uid": "aaaa0004", "type": "project", "title": "Slug Bed", "member_of": ["aaaa0002"]}])
    result = studio.run("81e168d6.py", "--apply")
    assert result.returncode == 0, result.stdout + result.stderr
    board = _nav(studio, "slug-garden")
    text = board.read_text()
    assert "vault/files/slug-garden-aaaa0002.md" in text and "vault/files/slug-bed-aaaa0004.md" in text, text
    assert "vault/files/aaaa0002.md" not in text and "vault/files/aaaa0004.md" not in text, text
