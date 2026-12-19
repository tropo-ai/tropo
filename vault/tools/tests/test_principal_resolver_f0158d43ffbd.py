#!/usr/bin/env python3
"""f0158d43ffbd: a Studio made from the box can name its founder as a principal.

The contract is the task's last section, "Architect's scope: a bounded repair" (Argus A214,
9 October 2026). `.tropo/scripts/lib/_identity.py` is the Studio's one answer to "is this label
an active principal, and is it a human", and three defects kept a box-made Studio's founder out
of it: the uid branch took exactly 8 hex characters, both functions opened a hand-built
`vault/files/<uid>.md`, and the label branch read `name` and `slug_aliases` only. The founder
that `tropo-mint-id.py --founder` writes has a 12-character uid, a `slug`, a `title`, and
neither of the other two fields.

THE FIXTURE IS THE TOOL'S OWN OUTPUT. A box-shaped Studio here is a scratch directory holding
this Studio's tools, scripts and capsules. Step 0b (`tropo-rebuild-index.py --apply`) gives it
an identity and an index, and the real CLI, `tropo-mint-id.py --founder "Ada Lovelace"` run
from inside it, writes the founder. There are two: one carrying the shipped skeleton's
`readable-filenames.json` as every box shipped it before v1.106 (frozen below; it mints `<uid>.md`,
because that flag has no schema_version, task f01566e2bc2a: what every EXISTING Studio holds), and one
with readable minting on (which mints
`<slug>-<uid>.md`, as this Studio does). Every other principal a case needs is derived from
the founder's minted text by named, counted edits, so no case rests on a hand-written record.

THE PAIRS. Each "must resolve" row of the contract's table runs beside its "must not" row on
the same record, and the only difference between them is the edit the row names.

THE CALLERS. The validator's `locked_by` check and close-task's Check 22 are run as
subprocesses inside the box-shaped Studio, through that Studio's own copy of the resolver, so
the founder is asked about by the callers that refused it (the task's Intent and item 4).

THE WHOLE-REGISTRY DIFF. The resolver as it stood before this repair (blob bf6ad3aa at
origin/main c28f2ae3e, read with `git show`, never retyped) and the resolver in this tree run
over every principal record in this Studio, with every label each record can be called by.
Every label that resolved before resolves to the same uid; every label that newly resolves is
printed and must be a uid or a slug, never a title; and a newly resolving slug that is also
another principal's name or alias fails the run, because a cure for a false negative must not
add a false positive (studio memory f01559d65dc0). Without the git object (a box, a shallow
clone) the diff is skipped and says why.

THE FRONT DOOR. The step `tropo-mint-id.py --type capsule-definition` prints after scaffolding
a Studio type says which form `locked_by` takes (task item 3; Argus 2863's rule: a printed
string in a tool changes in the same branch).

Built by a sub-builder for Talos T114 under Argus A214's scope, 9 October 2026.
"""
from __future__ import annotations

import contextlib
import functools
import importlib.util
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
IDENTITY = STUDIO / ".tropo" / "scripts" / "lib" / "_identity.py"
#: The flag file every box shipped before v1.106 slice 6 (the default flip), byte for byte. The live skeleton now says on,
#: so the bare box takes this frozen copy: an existing Studio that still holds the old file.
OLD_SHIPPED_FLAG = b'{\n  "enabled": true,\n  "note": "3d430852: the shipped default \\u2014 colleague boxes boot with readable filenames ON (Mike-ruled 2026-08-29)."\n}\n'

FOUNDER = "Ada Lovelace"
FOUNDER_SLUG = "ada-lovelace"
FOUNDER_TITLE = "Ada Lovelace — Founder"

#: The resolver before this repair: `.tropo/scripts/lib/_identity.py` at origin/main
#: c28f2ae3e (Talos T114's base), blob bf6ad3aa, last changed by dd8622287 (2026-07-05).
OLD_COMMIT = "c28f2ae3e6abf11b4b40c6cc34340a08089a1b7c"
OLD_BLOB = "bf6ad3aaab5606a9be7e8085dc9e12c1eac2d3cc"
OLD_PATH = ".tropo/scripts/lib/_identity.py"

#: Task item 3: the words the front door's lock step carries (vault/tools/tropo-mint-id.py,
#: front_door_next_steps, step 4).
LOCK_FORM = ("locked_by takes the slug or the uid from a human principal's record in vault/files "
             "(the founder's record is the one tropo-mint-id.py --founder wrote), never its title")


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GP = _load(TOOLS / "lib" / "governed_path.py", "f0158d43ffbd_governed_path")
ID = _load(IDENTITY, "f0158d43ffbd_identity")


def _env() -> dict:
    return {k: v for k, v in os.environ.items() if k != "PYTHONPATH" and not k.startswith("GIT_")}


def _run(cwd: Path, *argv: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", *argv], cwd=str(cwd), env=_env(), capture_output=True,
                          text=True, timeout=600, stdin=subprocess.DEVNULL)


def _replace_once(text: str, old: str, new: str, where: str) -> str:
    count = text.count(old)
    if count != 1:
        raise AssertionError(f"the edit anchor {old!r} appears {count} times in {where}, not once")
    return text.replace(old, new, 1)


class _ResolverHung(BaseException):
    """What the deadline raises. Not a TimeoutError: that is an OSError, which the resolver's
    path lookup catches and reads as "no file", so a single alarm was swallowed and the next
    call followed the cycle with no alarm left (the builder's mutant M7 hung this way). A
    BaseException passes every `except Exception` and `except OSError` in the code under test."""


@contextlib.contextmanager
def _deadline(seconds: int):
    """Fail, rather than hang, when the resolver does not return (a superseded_by cycle). The
    timer repeats every second until the block ends, so no handler can use it up."""
    if not hasattr(signal, "setitimer"):
        yield
        return

    def fire(signum, frame):
        raise _ResolverHung(f"the resolver did not return within {seconds}s: it follows a "
                            "superseded_by cycle forever")

    previous = signal.signal(signal.SIGALRM, fire)
    signal.setitimer(signal.ITIMER_REAL, seconds, 1.0)
    try:
        yield
    except _ResolverHung as hung:
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise AssertionError(str(hung)) from None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


class BoxStudio:
    """A scratch Studio shaped like one made from the box, its founder minted by the real CLI."""

    def __init__(self, base: Path, label: str, *, readable: bool):
        self.root = base / label
        self.readable = readable
        skip = shutil.ignore_patterns("__pycache__", "tests")
        shutil.copytree(TOOLS, self.root / "vault" / "tools", ignore=skip)
        shutil.copytree(STUDIO / ".tropo" / "scripts", self.root / ".tropo" / "scripts", ignore=skip)
        shutil.copytree(STUDIO / "vault" / "capsules", self.root / "vault" / "capsules",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / "vault" / "files").mkdir(parents=True)
        flag = self.root / ".tropo-studio" / "readable-filenames.json"
        flag.parent.mkdir(parents=True)
        if readable:
            flag.write_text('{"enabled": true, "schema_version": 1}\n', encoding="utf-8")
        else:
            flag.write_bytes(OLD_SHIPPED_FLAG)
        boot = _run(self.root, "vault/tools/tropo-rebuild-index.py", "--apply", "--skip-rehydrate",
                    "--vault-path", ".")
        if boot.returncode != 0 or not (self.root / ".tropo" / "studio-identity.md").is_file():
            raise AssertionError(f"step 0b failed in the {label} box-shaped Studio (exit "
                                 f"{boot.returncode}): {(boot.stderr or boot.stdout)[-1200:]}")
        minted = _run(self.root, "vault/tools/tropo-mint-id.py", "--founder", FOUNDER)
        found = re.search(r"founder principal minted: ([0-9a-f]+) \((.+)\)", minted.stdout)
        if minted.returncode != 0 or found is None:
            raise AssertionError(f"tropo-mint-id.py --founder failed in the {label} box-shaped Studio "
                                 f"(exit {minted.returncode}): {(minted.stderr or minted.stdout)[-1200:]}")
        self.uid = found.group(1)
        self.path = Path(found.group(2))
        self.text = self.path.read_text(encoding="utf-8")
        self.prefix = self.uid[:4]

    def fm(self) -> dict:
        return yaml.safe_load(GP.frontmatter_text(self.path))

    def derive(self, files: Path, *, local: str, title: str, slug, principal_class: str = "",
               extra: tuple = ()) -> tuple:
        """(uid, path): a principal derived from the founder's minted text by named edits, written
        into `files` under the name this Studio's writer entry point gives it. `slug=None` drops
        the slug line, so the record has neither a name nor a slug."""
        uid = self.prefix + local
        text = _replace_once(self.text, f"uid: '{self.uid}'", f"uid: '{uid}'", "the founder record")
        text = _replace_once(text, f'title: "{FOUNDER_TITLE}"', f'title: "{title}"', "the founder record")
        text = _replace_once(text, f'slug: "{FOUNDER_SLUG}"\n',
                             "" if slug is None else f'slug: "{slug}"\n', "the founder record")
        if principal_class:
            text = _replace_once(text, "principal_class: human", f"principal_class: {principal_class}",
                                 "the founder record")
        if extra:
            text = _replace_once(text, "\nstatus: active\n", "\nstatus: active\n" + "".join(
                line + "\n" for line in extra), "the founder record")
        path = files / GP.mint_basename(uid, title, self.root)
        path.write_text(text, encoding="utf-8")
        return uid, path


BOXES: dict = {}
BASE: list = []


def setUpModule():
    base = Path(tempfile.mkdtemp(prefix="f0158d43ffbd-")).resolve()
    BASE.append(base)
    try:
        BOXES["bare"] = BoxStudio(base, "bare", readable=False)
        BOXES["readable"] = BoxStudio(base, "readable", readable=True)
    except BaseException:
        shutil.rmtree(base, ignore_errors=True)  # tearDownModule does not run after a failed setUpModule
        raise


def tearDownModule():
    for base in BASE:
        shutil.rmtree(base, ignore_errors=True)


class Case:
    """A copy of one box-shaped Studio's vault/files that a single test may edit."""

    def __init__(self, test: unittest.TestCase, box: BoxStudio):
        self.box = box
        self.root = Path(tempfile.mkdtemp(prefix="f0158d43ffbd-case-")).resolve()
        test.addCleanup(shutil.rmtree, self.root, True)
        self.files = self.root / "vault" / "files"
        shutil.copytree(box.root / "vault" / "files", self.files)
        self.founder = self.files / box.path.name

    def resolve(self, label):
        return ID._resolve_principal_uid(label, self.root)

    def principal_class(self, uid):
        return ID._get_principal_class(uid, self.root)

    def edit(self, path: Path, old: str, new: str) -> None:
        path.write_text(_replace_once(path.read_text(encoding="utf-8"), old, new, path.name), encoding="utf-8")

    def derive(self, **kwargs) -> tuple:
        return self.box.derive(self.files, **kwargs)


def each_box(test):
    """Run `test(self, box)` once for each box-shaped Studio, each as its own subTest."""
    @functools.wraps(test)
    def run(self):
        for label, box in BOXES.items():
            with self.subTest(studio=label):
                test(self, box)
    return run


class BoxCase(unittest.TestCase):
    """A test over both box-shaped Studios (see each_box)."""


class TheFounderTheToolWrites(BoxCase):
    """The precondition: the real CLI writes exactly the shape the task names."""

    @each_box
    def test_the_minted_founder_has_a_twelve_character_uid_a_slug_and_no_name(self, box):
        fm = box.fm()
        self.assertEqual(fm.get("uid"), box.uid)
        self.assertTrue(GP.is_governed_uid_shape(box.uid) and len(box.uid) == 12, box.uid)
        self.assertEqual((fm.get("type"), fm.get("principal_class"), fm.get("status")),
                         ("principal", "human", "active"))
        self.assertEqual((fm.get("title"), fm.get("slug")), (FOUNDER_TITLE, FOUNDER_SLUG))
        self.assertNotIn("name", fm)
        self.assertNotIn("slug_aliases", fm)
        expected = f"ada-lovelace-founder-{box.uid}.md" if box.readable else f"{box.uid}.md"
        self.assertEqual(box.path.name, expected, "the writer entry point named the founder otherwise")


class TheIntentCalls(BoxCase):
    """The task's Intent measured four calls returning None: the founder's uid, title, plain name
    and slug. The uid and the slug are the two labels a customer has (task item 1)."""

    @each_box
    def test_the_founder_resolves_by_uid_and_by_slug_and_reads_human(self, box):
        case = Case(self, box)
        calls = {label: case.resolve(label) for label in (box.uid, FOUNDER_TITLE, FOUNDER, FOUNDER_SLUG)}
        self.assertEqual(calls, {box.uid: box.uid, FOUNDER_TITLE: None, FOUNDER: None,
                                 FOUNDER_SLUG: box.uid})
        self.assertEqual(case.principal_class(box.uid), "human")


class PairedCases(BoxCase):
    """The contract's table, each "must resolve" row beside its "must not" row."""

    @each_box
    def test_by_uid_and_by_slug_until_retired_and_again_once_restored(self, box):
        case = Case(self, box)
        labels = (box.uid, FOUNDER_SLUG, FOUNDER_SLUG.upper(), "Ada-Lovelace")
        self.assertEqual([case.resolve(label) for label in labels], [box.uid] * 4)
        case.edit(case.founder, "\nstatus: active\n", "\nstatus: retired\n")
        self.assertEqual([case.resolve(label) for label in labels], [None] * 4,
                         "a retired founder still resolves")
        self.assertIsNone(case.principal_class(box.uid), "a retired founder still has a class")
        case.edit(case.founder, "\nstatus: retired\n", "\nstatus: active\n")
        self.assertEqual([case.resolve(label) for label in labels], [box.uid] * 4)

    @each_box
    def test_a_superseded_founder_resolves_by_neither_label(self, box):
        """Both shapes `_is_active_principal` reads as superseded: the legacy `status: superseded`,
        and the relocated `state: archived` with `superseded_by`, here naming an ACTIVE successor."""
        for shape in ("legacy", "relocated"):
            with self.subTest(shape=shape):
                case = Case(self, box)
                successor, _ = case.derive(local="0000b001", title="Ada Lovelace — Founder (second record)",
                                           slug="ada-lovelace-second")
                self.assertEqual((case.resolve(box.uid), case.resolve(FOUNDER_SLUG)), (box.uid, box.uid))
                if shape == "legacy":
                    case.edit(case.founder, "\nstatus: active\n", "\nstatus: superseded\n")
                else:
                    case.edit(case.founder, "\nstatus: active\n",
                              f"\nstatus: active\nstate: archived\nsuperseded_by: '{successor}'\n")
                self.assertEqual((case.resolve(box.uid), case.resolve(FOUNDER_SLUG)), (None, None))
                self.assertEqual(case.resolve(successor), successor)

    @each_box
    def test_a_superseded_by_pointer_returns_its_active_twelve_character_successor(self, box):
        """A principal record that names a successor in `superseded_by` (and is not itself marked
        superseded) resolves to the successor while the successor is active, by uid and by slug.
        The pair: once the successor is retired, the chain ends at an inactive record and the
        inactive successor is never returned."""
        case = Case(self, box)
        first, _ = case.derive(local="0000a001", title="Ada Lovelace — Founder (first record)",
                               slug="ada-lovelace-first", extra=(f"superseded_by: '{box.uid}'",))
        self.assertEqual((case.resolve(first), case.resolve("ada-lovelace-first")), (box.uid, box.uid))
        case.edit(case.founder, "\nstatus: active\n", "\nstatus: retired\n")
        for label in (first, "ada-lovelace-first"):
            self.assertNotEqual(case.resolve(label), box.uid,
                                f"{label!r} resolved to a retired successor")

    @each_box
    def test_an_agent_principal_resolves_by_slug_and_is_not_human(self, box):
        case = Case(self, box)
        agent, _ = case.derive(local="0000a002", title="Zed — Studio Agent", slug="zed",
                               principal_class="agent-executive")
        self.assertEqual(case.resolve("zed"), agent)
        self.assertEqual(case.principal_class(agent), "agent-executive")
        self.assertNotEqual(case.principal_class(case.resolve("zed")), "human",
                            "an agent passes a check that requires a human")
        self.assertEqual(case.principal_class(case.resolve(FOUNDER_SLUG)), "human")

    @each_box
    def test_a_title_on_its_own_resolves_nothing(self, box):
        case = Case(self, box)
        agent, _ = case.derive(local="0000a003", title="Zed — Studio Agent", slug="zed",
                               principal_class="agent-executive")
        for title in (FOUNDER_TITLE, FOUNDER_TITLE.upper(), "Zed — Studio Agent"):
            self.assertIsNone(case.resolve(title), f"the title {title!r} resolved")
        self.assertEqual((case.resolve(FOUNDER_SLUG), case.resolve("zed")), (box.uid, agent))

    @each_box
    def test_a_label_is_exact_never_a_prefix_or_a_spelling(self, box):
        case = Case(self, box)
        for near in ("ada-lovelac", "ada-lovelace-", "ada lovelace", " ada-lovelace", box.uid[:8],
                     box.uid[:-1]):
            self.assertIsNone(case.resolve(near), f"{near!r} resolved")
        self.assertEqual(case.resolve(FOUNDER_SLUG), box.uid)

    @each_box
    def test_principals_are_read_from_vault_files_only_as_before(self, box):
        """The path resolver is asked about vault/files, the one home the resolver read before:
        a principal-shaped record in another governed home is not a principal of this Studio."""
        case = Case(self, box)
        other = case.root / "vault" / "agents"
        other.mkdir(parents=True)
        stray, path = case.derive(local="0000a006", title="Stray Principal", slug="stray")
        path.rename(other / path.name)
        self.assertEqual((case.resolve(stray), case.resolve("stray"), case.principal_class(stray)),
                         (None, None, None))
        (other / path.name).rename(path)
        self.assertEqual((case.resolve(stray), case.principal_class(stray)), (stray, "human"))

    @each_box
    def test_a_uid_is_admitted_as_minted_lowercase_only(self, box):
        """governed_path.is_governed_uid_shape is admission: a case-insensitive filesystem must
        not turn an upper-case spelling into the founder."""
        case = Case(self, box)
        self.assertIsNone(case.resolve(box.uid.upper()))
        self.assertEqual(case.resolve(box.uid), box.uid)


class EmptyLabels(BoxCase):
    """An empty label names no one (Talos T114's mutant N8). A box-made founder has no `name`
    field, so a label branch that compared an empty label with a missing name, or a missing slug,
    would hand back the founder, or any nameless principal, as a human principal."""

    @each_box
    def test_an_empty_none_or_blank_label_resolves_to_nothing(self, box):
        case = Case(self, box)
        nameless, path = case.derive(local="0000f001", title="Nameless Principal", slug=None)
        fm = yaml.safe_load(GP.frontmatter_text(path))
        self.assertTrue("name" not in fm and "slug" not in fm, "the nameless fixture carries a name or a slug")
        self.assertEqual((case.resolve(nameless), case.resolve(box.uid)), (nameless, box.uid))
        for label in ("", None, " ", "   ", "\t", "\n"):
            got = case.resolve(label)
            self.assertIsNone(got, f"the label {label!r} resolved to {got} "
                                   f"(the founder is {box.uid}, the nameless principal {nameless})")
            self.assertIsNone(case.principal_class(label), f"the label {label!r} has a principal class")


class LabelOrder(BoxCase):
    """`name`, then `slug`, then `slug_aliases`, and the first tier with a match decides across
    the registry, whatever order the files sort in. The alias record sorts first and the name
    record last, by uid and by readable filename alike, so an order decided per file fails."""

    @each_box
    def test_name_outranks_slug_outranks_alias(self, box):
        case = Case(self, box)
        alias, alias_path = case.derive(local="0000a0a1", title="Alpha Alias", slug="alpha-alias",
                                        principal_class="agent-executive", extra=("slug_aliases: ['kit']",))
        slug, slug_path = case.derive(local="0000a0b2", title="Bravo Slug", slug="kit",
                                      principal_class="agent-executive")
        name, name_path = case.derive(local="0000a0c3", title="Charlie Name", slug="charlie-name",
                                      principal_class="agent-executive", extra=("name: kit",))
        self.assertLess(alias_path.name, slug_path.name)
        self.assertLess(slug_path.name, name_path.name)
        for label in ("kit", "KIT"):
            self.assertEqual(case.resolve(label), name, "a slug or an alias outranked a name")
        name_path.unlink()
        for label in ("kit", "KIT"):
            self.assertEqual(case.resolve(label), slug, "an alias outranked a slug")
        slug_path.unlink()
        self.assertEqual(case.resolve("kit"), alias)
        alias_path.unlink()
        self.assertIsNone(case.resolve("kit"))

    @each_box
    def test_registry_order_never_decides_name_slug_alias(self, box):
        """Every order of the three owners in the registry (Talos T114's mirror cases), with an
        unrelated active principal before, between and after them: the name owner wins, then the
        slug owner, then the alias owner. A loop that stops at an earlier file's slug or alias
        match (Talos's mutant N12) fails here; the test above has no principal between owners."""
        roles = ("name", "slug", "alias")
        for p, order in enumerate(itertools.permutations(roles)):
            with self.subTest(order=" < ".join(order)):
                case = Case(self, box)
                placed = []

                def place(title, slug, extra=()):
                    i = len(placed)
                    uid, path = case.derive(local=f"00d{p}{i}000", title=f"P{i} {title}", slug=slug,
                                            principal_class="agent-executive", extra=extra)
                    placed.append(path)
                    return uid, path

                owners = {}
                place("Spacer", f"spacer-{p}-0")
                for role in order:
                    if role == "name":
                        owners[role] = place("Name Owner", f"name-owner-{p}", ("name: kit",))
                    elif role == "slug":
                        owners[role] = place("Slug Owner", "kit")
                    else:
                        owners[role] = place("Alias Owner", f"alias-owner-{p}", ("slug_aliases: ['kit']",))
                    place("Spacer", f"spacer-{p}-{len(placed)}")
                self.assertEqual([path.name for path in placed], sorted(path.name for path in placed),
                                 "the fixture does not sort in the order it names")
                for role in roles:
                    self.assertEqual(case.resolve("kit"), owners[role][0],
                                     f"with the owners in the order {order}, the {role} owner did not win")
                    owners[role][1].unlink()
                self.assertIsNone(case.resolve("kit"))

    @each_box
    def test_a_slug_never_takes_a_label_that_names_another_principal(self, box):
        """The contract's false positive: a founder's slug that is also an agent's name resolves to
        the agent, and to the founder only once no principal is named so."""
        case = Case(self, box)
        agent, agent_path = case.derive(local="0000a004", title="Ada Agent", slug="ada-agent",
                                        principal_class="agent-executive", extra=("name: ada-lovelace",))
        self.assertEqual(case.resolve(FOUNDER_SLUG), agent)
        self.assertEqual(case.resolve(box.uid), box.uid)
        agent_path.unlink()
        self.assertEqual(case.resolve(FOUNDER_SLUG), box.uid)


class SupersededCycle(BoxCase):
    """Two records naming each other in `superseded_by`: the resolver returns, one hop, as the
    rule has always been, and never follows the cycle."""

    @each_box
    def test_a_cycle_terminates_one_hop(self, box):
        case = Case(self, box)
        one = box.prefix + "0000c001"
        two = box.prefix + "0000c002"
        case.derive(local="0000c001", title="Cycle One", slug="cycle-one", principal_class="agent-executive",
                    extra=(f"superseded_by: '{two}'",))
        case.derive(local="0000c002", title="Cycle Two", slug="cycle-two", principal_class="agent-executive",
                    extra=(f"superseded_by: '{one}'",))
        with _deadline(20):
            got = (case.resolve(one), case.resolve(two), case.resolve("cycle-one"), case.resolve("cycle-two"))
        self.assertEqual(got, (two, one, two, one))


_VALIDATE = (
    "import importlib.util, sys\nfrom pathlib import Path\n"
    "root = Path(sys.argv[1])\n"
    "sys.path.insert(0, str(root / 'vault' / 'tools'))  # sys.path[0] of a script run of the validator\n"
    "spec = importlib.util.spec_from_file_location('box_validate', root / 'vault' / 'tools' / 'tropo-validate.py')\n"
    "module = importlib.util.module_from_spec(spec)\nsys.modules['box_validate'] = module\n"
    "spec.loader.exec_module(module)\n"
    "import lib._identity as identity\n"
    "assert Path(identity.__file__).resolve() == (root / '.tropo/scripts/lib/_identity.py').resolve(), identity.__file__\n"
    "print('\\n'.join(module.check_studio_authored_capsules(root)[0]))\n")

_CHECK_22 = (
    "import importlib.util, json, sys\nfrom pathlib import Path\n"
    "root = Path(sys.argv[1])\n"
    "spec = importlib.util.spec_from_file_location('box_close', root / 'vault' / 'tools' / 'tropo-close-task.py')\n"
    "module = importlib.util.module_from_spec(spec)\nsys.modules['box_close'] = module\n"
    "spec.loader.exec_module(module)\n"
    "print(json.dumps({label: module.check_22({'owner': sys.argv[2]}, label) for label in sys.argv[3:]}))\n")

_LOADS = (
    "import importlib.util, json, sys\nfrom pathlib import Path\n"
    "root, how, label = Path(sys.argv[1]), sys.argv[2], sys.argv[3]\n"
    "if how == 'package':\n"
    "    sys.path.insert(0, str(root / '.tropo' / 'scripts'))\n"
    "    from lib._identity import _resolve_principal_uid, _get_principal_class\n"
    "elif how == 'scripts-lib-only':\n"
    "    sys.path.insert(0, str(root / '.tropo' / 'scripts'))\n"
    "    import lib\n"
    "    assert not any(p.rstrip('/').endswith('vault/tools/lib') for p in lib.__path__), list(lib.__path__)\n"
    "    from lib._identity import _resolve_principal_uid, _get_principal_class\n"
    "else:\n"
    "    path = root / '.tropo' / 'scripts' / 'lib' / '_identity.py'\n"
    "    spec = importlib.util.spec_from_file_location('_by_path_identity', path)\n"
    "    module = importlib.util.module_from_spec(spec)\n"
    "    spec.loader.exec_module(module)\n"
    "    _resolve_principal_uid, _get_principal_class = module._resolve_principal_uid, module._get_principal_class\n"
    "uid = _resolve_principal_uid(label, root)\n"
    "print(json.dumps([uid, _get_principal_class(uid, root) if uid else None]))\n")


class CallersInABox(unittest.TestCase):
    """The callers that refused the founder, run in the box-shaped Studio through its own copy of
    the resolver: the validator's locked_by check (the paired case: an agent never passes it) and
    close-task's Check 22 with the founder as approver."""

    @classmethod
    def setUpClass(cls):
        # Its own box-shaped Studio, minted like the others, because this class writes into it.
        cls.box = BoxStudio(BASE[0], "callers", readable=False)
        cls.agent, _ = cls.box.derive(cls.box.root / "vault" / "files", local="0000a00f",
                                      title="Zed — Studio Agent", slug="zed", principal_class="agent-executive")
        scaffold = _run(cls.box.root, "vault/tools/tropo-mint-id.py", "--type", "capsule-definition",
                        "--title", "widget", "--author", "po", "--prefix", "acme")
        if scaffold.returncode != 0:
            raise AssertionError("the front door refused in the box-shaped Studio: " + scaffold.stderr[-1500:])
        cls.front_door = scaffold.stderr
        cls.capsule = cls.box.root / "vault" / "capsules" / "acme-widget.capsule.md"
        cls.draft = cls.capsule.read_text(encoding="utf-8")

    def lock(self, locked_by: str) -> str:
        """The principal's hand edit: status locked, with locked_by (a quoted YAML scalar) and locked_at."""
        quoted = json.dumps(locked_by, ensure_ascii=False)
        text = re.sub(r"^status: draft\b.*$", f"status: locked\nlocked_by: {quoted}\nlocked_at: '2026-10-09'",
                      self.draft, count=1, flags=re.MULTILINE)
        self.assertNotEqual(text, self.draft, "the scaffold carries no status: draft line to lock")
        self.capsule.write_text(text, encoding="utf-8")
        self.addCleanup(self.capsule.write_text, self.draft, "utf-8")
        run = _run(self.box.root, "-c", _VALIDATE, str(self.box.root))
        self.assertEqual(run.returncode, 0, run.stderr[-1500:])
        return run.stdout

    def test_the_validator_takes_the_founder_by_slug_or_uid_and_never_an_agent_or_a_title(self):
        for label, warns in ((FOUNDER_SLUG, False), (self.box.uid, False), ("zed", True), (self.agent, True),
                             (FOUNDER_TITLE, True)):
            with self.subTest(locked_by=label):
                said = self.lock(label)
                warned = f"locked_by {label!r} is not a human principal" in said
                self.assertEqual(warned, warns, said[-1500:])

    def test_the_validator_refuses_an_empty_or_blank_locked_by_and_never_names_the_founder(self):
        """Talos T114's N8 through the caller: an empty, blank or null locked_by is refused (ERROR),
        never read as the nameless founder."""
        for label in ("", "   ", None):
            with self.subTest(locked_by=label):
                said = self.lock(label)
                refused = [line for line in said.splitlines()
                           if line.startswith("[ERROR]") and f"locked_by {label!r}" in line]
                self.assertEqual(len(refused), 1, said[-1500:])
                self.assertNotIn(self.box.uid, said)

    def test_close_task_check_22_exempts_the_founder_as_approver_and_not_the_agent(self):
        run = _run(self.box.root, "-c", _CHECK_22, str(self.box.root), "zed", FOUNDER_SLUG, self.box.uid, "zed")
        self.assertEqual(run.returncode, 0, run.stderr[-1500:])
        said = json.loads(run.stdout)
        self.assertEqual(said[FOUNDER_SLUG], [], "the founder, as approver, is not read as a human principal")
        self.assertEqual(said[self.box.uid], [])
        self.assertEqual(len(said["zed"]), 1, said)
        self.assertIn("the same principal as the owner", said["zed"][0])

    def test_the_resolver_loads_in_every_way_its_callers_load_it_from_another_directory(self):
        """`lib._identity` with .tropo/scripts on sys.path (engine, validator, close-task, release
        authorization, harness receipt, candidate rehearsal); `lib` claimed by .tropo/scripts
        alone (the release build's context); and exec by path (interaction_checks, people_index).
        Each runs from a directory outside the Studio."""
        elsewhere = Path(tempfile.mkdtemp(prefix="f0158d43ffbd-cwd-")).resolve()
        self.addCleanup(shutil.rmtree, elsewhere, True)
        for how in ("package", "scripts-lib-only", "by-path"):
            with self.subTest(how=how):
                run = _run(elsewhere, "-c", _LOADS, str(self.box.root), how, FOUNDER_SLUG)
                self.assertEqual(run.returncode, 0, run.stderr[-1500:])
                self.assertEqual(json.loads(run.stdout), [self.box.uid, "human"])

    def test_the_front_door_says_which_form_locked_by_takes(self):
        step = [line for line in self.front_door.splitlines() if line.lstrip().startswith("4.")]
        self.assertEqual(len(step), 1, self.front_door[-2000:])
        self.assertIn("locked_by: <principal>", step[0])
        self.assertIn(LOCK_FORM, step[0], "the lock step does not say which form locked_by takes")


def _principal_records(root: Path) -> list:
    """(relative path, frontmatter) of every principal record in every governed home of `root`."""
    records = []
    for home in GP.GOVERNED_HOMES:
        directory = root / home
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.md")):
            try:
                block = GP.frontmatter_text(path)
                fm = yaml.safe_load(block) if block is not None else None
            except Exception:  # noqa: BLE001 -- a record that will not parse is no principal
                continue
            if isinstance(fm, dict) and fm.get("type") in ("principal", "human"):
                records.append((path.relative_to(root).as_posix(), fm))
    return records


def _aliases(fm: dict) -> list:
    aliases = fm.get("slug_aliases") or []
    return [str(a) for a in (aliases if isinstance(aliases, list) else [aliases])]


def _labels(fm: dict) -> list:
    """Every (kind, label) a principal record can be called by: uid, name, slug, each alias and
    title, and the upper-case spelling of each name, slug and alias, which match case-insensitively
    (a uid is admitted as minted; a title never matches, and each miss reads the whole registry)."""
    out = []

    def add(kind, value):
        if value is not None and str(value).strip():
            out.append((kind, str(value)))

    add("uid", fm.get("uid"))
    add("name", fm.get("name"))
    add("slug", fm.get("slug"))
    for alias in _aliases(fm):
        add("alias", alias)
    add("title", fm.get("title"))
    for kind, value in list(out):
        if kind in ("name", "slug", "alias") and value.upper() != value:
            out.append((kind + "/upper", value.upper()))
    return out


class WholeRegistryDiff(unittest.TestCase):
    """The control that keeps this a bounded repair (the contract's last paragraph but two)."""

    @classmethod
    def setUpClass(cls):
        named = subprocess.run(["git", "-C", str(STUDIO), "rev-parse", f"{OLD_COMMIT}:{OLD_PATH}"],
                               env=_env(), capture_output=True, text=True)
        if named.returncode != 0 or named.stdout.strip() != OLD_BLOB:
            raise unittest.SkipTest(f"the pre-repair resolver ({OLD_COMMIT[:9]}:{OLD_PATH}, blob "
                                    f"{OLD_BLOB[:8]}) is not in this repository's object store: "
                                    + (named.stderr.strip() or named.stdout.strip())[:200])
        shown = subprocess.run(["git", "-C", str(STUDIO), "show", f"{OLD_COMMIT}:{OLD_PATH}"],
                               env=_env(), capture_output=True)
        if shown.returncode != 0:
            raise AssertionError("git show of the pre-repair resolver failed: " + shown.stderr.decode()[-400:])
        cls.tmp = Path(tempfile.mkdtemp(prefix="f0158d43ffbd-before-")).resolve()
        before = cls.tmp / "_identity_before_f0158d43ffbd.py"
        before.write_bytes(shown.stdout)
        cls.old = _load(before, "f0158d43ffbd_identity_before")
        cls.new = _load(IDENTITY, "f0158d43ffbd_identity_after")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def diff(self, root: Path, where: str) -> list:
        records = _principal_records(root)
        self.assertTrue(records, f"no principal record found in {where}")
        rows, changed = [], []
        for rel, fm in records:
            for kind, label in _labels(fm):
                old = self.old._resolve_principal_uid(label, root)
                new = self.new._resolve_principal_uid(label, root)
                rows.append((rel, kind, label, old, new))
                if old is not None and new != old:
                    changed.append((rel, kind, label, old, new))
        newly = [row for row in rows if row[3] is None and row[4] is not None]
        sys.stderr.write(
            f"\n[f0158d43ffbd diff, {where}] {len(records)} principal records, {len(rows)} labels "
            f"({len({row[2] for row in rows})} distinct); resolving before {sum(r[3] is not None for r in rows)}, "
            f"after {sum(r[4] is not None for r in rows)}; changed {len(changed)}; newly resolving {len(newly)}\n")
        for rel, kind, label, _old, new in newly:
            sys.stderr.write(f"  newly resolving: {label!r:40} ({kind} of {rel}) -> {new}\n")
        self.assertEqual(changed, [], "a label that resolved before resolves to another uid, or to none")
        uids = {str(fm.get("uid")) for _, fm in records}
        for rel, kind, label, _old, new in newly:
            lowered = label.lower()
            as_uid = label == new and GP.is_governed_uid_shape(label) and new in uids
            owners = {str(fm.get("uid")) for _, fm in records
                      if str(fm.get("slug") or "").lower() == lowered and ID._is_active_principal(fm)
                      and new in (str(fm.get("uid")), str(fm.get("superseded_by")))}
            self.assertTrue(as_uid or owners, f"{label!r} ({kind} of {rel}) newly resolves to {new} and is "
                                              "neither that principal's uid nor a slug")
            if not as_uid:
                rivals = [rival for rival, fm in records if str(fm.get("uid")) not in owners
                          and (str(fm.get("name") or "").lower() == lowered
                               or lowered in [a.lower() for a in _aliases(fm)])]
                self.assertEqual(rivals, [], f"the slug {label!r} newly resolves to {new}, and another principal "
                                             "is called so by name or alias: a defect, not a result")
        return newly

    def test_this_studios_registry(self):
        self.diff(STUDIO, "this Studio")

    def test_a_box_shaped_studios_registry(self):
        """The founder and one derived agent: here the slug and the 12-character uid are what
        newly resolves, and nothing else."""
        box = BOXES["readable"]
        case = Case(self, box)
        agent, _ = case.derive(local="0000a005", title="Zed — Studio Agent", slug="zed",
                               principal_class="agent-executive")
        newly = self.diff(case.root, "a box-shaped Studio")
        self.assertEqual(sorted({(row[2], row[4]) for row in newly}), sorted({
            (box.uid, box.uid), (FOUNDER_SLUG, box.uid), (FOUNDER_SLUG.upper(), box.uid),
            (agent, agent), ("zed", agent), ("ZED", agent)}))


if __name__ == "__main__":
    unittest.main()
