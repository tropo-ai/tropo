"""v1.95 Spine A AC8 (f015de6b3a18) — the Studio Map ships as a HUMAN surface.

Mike, 2026-09-05: "Po rendered an html version of the tropo-studio-map, which
was nice, but it does not have any visual representation of the studio. I think
this is a missed opportunity." And: "on these shipped HTML artifacts, it's a
perfect location to put links to resources that would be valuable."

So this file pins the four things the render gained and the one thing it must
never do quietly:

  (a) the visual is GENERATED — nine labeled subsystem boxes, read from the
      governed files at render time, not written down in the generator;
  (b) --box carries no path from the building machine and no customer studio;
  (c) --overlay names this studio's own agents;
  (d) staleness covers EVERY input: the pass/fail/pass pair around an edit to
      the resources file, which the old Map-only fingerprint could not see;
  (e) a missing resources file REFUSES and names the file — the failure mode
      Mike's ask has is a Resources section that silently isn't there.

Fixtures are temp studios built from THIS studio's real Map, the real governed
files the render projects from, and real resources file, so (d) can mutate the
resources file without touching the governed original. (a) runs against the studio itself, because "render on this
studio" is the criterion's own wording and the artifact it leaves behind is
the fresh render the criterion wants anyway.

Wave 2 (f0151b4347af) — the render grew five DERIVED sections (subsystems,
types, rules, work, figures), each read from a substrate source at render
time and each fingerprinted (except the crew table, which is live state).
The classes from DerivedSectionsArePresent down pin, per section: it lands
with its derived-caption when its source exists, it is ABSENT when its source
is not, a --box render carries no crew and no path, and every new fingerprint
label is the ONLY label that sees an edit to its own source.

f015bd6183c8 (2026-09-12) — the subsystem, count and capsule sections are a
projection of the governed source files (render_map.build_projection), never a
read of vault/00-index.jsonl. So the fixtures copy the governed files that feed
the projection instead of an index, the census helpers read the fixture's
governed records, an edit is made to a source FILE rather than to an index row,
and the tests that used to prove the index was read now prove it is ignored.
The new contract's own tests live in test_studio_map_projection_f015bd6183c8.py.

v6 (dev-spec f01513370a02, 2026-10-06) — the Review moved to its stable path,
docs/architecture-review/, which carries no edition number. Both renderers read
it there. The Review renderer kept a CAPTIONS and a PLACEMENT table of its own,
keyed to v5: a second reader of each caption and of each figure's place. The
classes from TheReviewRendersFromItsOwnDocument down pin the one source: a
caption is Appendix A's cell (read whole when it holds a `|`), a figure sits
where the body links it, and a Review the renderer cannot render whole is
refused by name. They use figures the Studio Map itself embeds (Metis, review
334).
"""
from __future__ import annotations

import html
import importlib.util as _ilu
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "vault" / "tools" / "tropo-render-studio-map.py"
OUTPUT_REL = Path("boards") / "po" / "studio-map.html"
RESOURCES_REL = Path("vault") / "templates" / "root-docs" / "studio-map-resources.md"


def _load(name: str, path: Path):
    spec = _ilu.spec_from_file_location(name, path)
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


render_map = _load("v195_render_studio_map", TOOL)

#: Every link the ONE declared resources file promises. Read from the file
#: itself rather than restated here: a list restated in the test is a list that
#: drifts, and the point of the declared file is that it is the only place.
DECLARED_LINKS = re.findall(
    r"^- \[[^\]]+\]\(([^)]+)\)",
    (ROOT / RESOURCES_REL).read_text(encoding="utf-8"),
    re.MULTILINE,
)


def run_tool(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        capture_output=True,
        text=True,
        timeout=180,
    )


#: Wave 2 (f0151b4347af) — the sources the DERIVED sections read. Copied from
#: this studio into a fixture by make_studio(..., with_derived=True), so a test
#: can delete or edit any one of them without touching a governed original.
INDEX_REL = Path("vault") / "00-index.jsonl"
CONTROL_REL = Path(".tropo") / "TROPO-CONTROL.md"
DIGEST_REL = Path(".tropo") / "boot-digest.md"
VERSION_REL = Path(".tropo") / "version.md"
REGISTRY_REL = Path(".tropo-studio") / "registries" / "subsystem-registry.jsonl"
CREW_BRIEF_REL = Path("00-crew-brief.md")
#: The Review's stable path (f01513370a02): no edition number, kept across editions.
REVIEW_REL = Path("docs") / "architecture-review" / "tropo-l1-architecture-review.md"
REVIEW_SVG_REL = Path("docs") / "architecture-review" / "svg"
DERIVED_FILES = (CONTROL_REL, DIGEST_REL, VERSION_REL, REGISTRY_REL, CREW_BRIEF_REL)

#: The five derived sections, by the `map-<name>` class each carries.
DERIVED_SECTIONS = ("subsystems", "types", "rules", "work", "figures")

#: The counts line every subsystem box gains (middle dot U+00B7).
COUNTS_RE = re.compile(r"\d+ tools · \d+ capsules · \d+ playbooks · \d+ skills")

#: The fingerprint labels the derived sections add, as PREFIXES: the capsules
#: label carries a `[N]` count suffix the way the subsystems label already does.
#: f015bd6183c8: the three projection labels name the governed sources the
#: render projects from, never vault/00-index.jsonl (a per-machine product).
LABEL_SUBSYSTEMS = f"subsystems@{render_map.PROJECTION_LABEL}["
LABEL_HUB_COUNTS = f"hub-counts@{render_map.PROJECTION_LABEL}"
LABEL_CAPSULES = f"capsules@{render_map.PROJECTION_LABEL}["
LABEL_REGISTRY = REGISTRY_REL.as_posix()
LABEL_CONTROL = CONTROL_REL.as_posix()
LABEL_DIGEST = DIGEST_REL.as_posix()
LABEL_VERSION = VERSION_REL.as_posix()
LABEL_FIGURES = f"review-figures@{REVIEW_REL.as_posix()}"
DERIVED_LABELS = (
    LABEL_HUB_COUNTS,
    LABEL_CAPSULES,
    LABEL_REGISTRY,
    LABEL_CONTROL,
    LABEL_DIGEST,
    LABEL_VERSION,
    LABEL_FIGURES,
)


_PROJECTION_SOURCES: "list[str] | None" = None


def projection_sources() -> "list[str]":
    """Every governed file whose record feeds THIS studio's projection: the
    subsystem hubs, every counted record tagging one of them, every capsule
    definition. Read once per process (one full pass over the tree), then
    copied into each fixture, so a fixture carries the real nine hubs, their
    real counts and the real capsules without the ~6,000 files that feed
    nothing on the Map (f015bd6183c8)."""
    global _PROJECTION_SOURCES
    if _PROJECTION_SOURCES is None:
        records = render_map.governed_records(ROOT)
        hubs = {s["uid"] for s in render_map.subsystems_of(records)}
        keep: "set[str]" = set()
        for row in records:
            is_hub = row.get("type") == "project" and row.get("uid") in hubs
            counted = row.get("type") in render_map.COUNT_TYPES and bool(set(_hubs(row)) & hubs)
            if is_hub or counted or row.get("type") == "capsule-definition":
                keep.add(str(row["path"]))
        _PROJECTION_SOURCES = sorted(keep)
    return _PROJECTION_SOURCES


def make_studio(
    tmp: Path,
    with_resources: bool = True,
    with_agents: bool = True,
    with_derived: bool = False,
) -> Path:
    """A temp studio carrying the real inputs: the Map, the governed files the
    projection reads (so the nine hubs, their counts and the capsules are the
    real ones — no index is copied, because the render no longer reads one,
    f015bd6183c8), and the resources file. `with_derived` adds the sources the
    derived sections read (kernel control, boot digest, version, subsystem
    registry, crew brief, the architecture review and its SVGs)."""
    studio = tmp / "studio"
    (studio / "docs").mkdir(parents=True)
    (studio / "vault").mkdir(parents=True)
    shutil.copy2(ROOT / "docs" / "tropo-studio-map.md", studio / "docs" / "tropo-studio-map.md")
    for rel in projection_sources():
        target = studio / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, target)
    if with_resources:
        (studio / RESOURCES_REL).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / RESOURCES_REL, studio / RESOURCES_REL)
    # f01513370a02 item 4: the Review is a required input, as the resources file is.
    (studio / REVIEW_REL).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / REVIEW_REL, studio / REVIEW_REL)
    shutil.copytree(ROOT / REVIEW_SVG_REL, studio / REVIEW_SVG_REL)
    if with_agents:
        for slug in ("po", "metis"):
            home = studio / "agents" / slug
            home.mkdir(parents=True, exist_ok=True)
            (home / f"{slug}-activation.md").write_text(
                f'---\ncharter_uid: "0000{slug[:4]}"\n---\n\n# {slug}\n',
                encoding="utf-8",
            )
    if with_derived:
        for rel in DERIVED_FILES:
            (studio / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, studio / rel)
    return studio


# --- Wave 2 helpers: read the fixture's sources INDEPENDENTLY of the tool, so
# --- an expectation never comes from the code under test.


def render_of(studio: Path, *args: str) -> str:
    """Render the studio (exit 0 or raise with stderr) and return the html."""
    result = run_tool("--vault-path", str(studio), *args)
    if result.returncode != 0:
        raise AssertionError(f"render failed ({result.returncode}): {result.stderr}")
    return (studio / OUTPUT_REL).read_text(encoding="utf-8")


def section_of(html_text: str, name: str) -> "str | None":
    """The inner html of `<section class="map-derived map-<name>">`, or None."""
    m = re.search(
        rf'<section class="map-derived map-{name}"[^>]*>(.*?)</section>',
        html_text,
        re.DOTALL,
    )
    return m.group(1) if m else None


def has_section_class(html_text: str, name: str) -> bool:
    """Whether any element carries the `map-<name>` class. A class ATTRIBUTE,
    not a bare substring: a stylesheet rule for `.map-<name>` in the head is
    not a rendered section."""
    return re.search(rf'class="[^"]*\bmap-{name}\b[^"]*"', html_text) is not None


def derived_caption(section: str) -> "str | None":
    """Plain text of the section's `<p class="derived-caption">`, or None."""
    m = re.search(r'<p class="derived-caption">(.*?)</p>', section, re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))) if m else None


def _row(line: str) -> "dict | None":
    try:
        row = json.loads(line)
    except ValueError:
        return None
    return row if isinstance(row, dict) else None


def _hubs(row: dict) -> "list[str]":
    value = row.get("subsystem_hub")
    if isinstance(value, str):
        return [value]
    return [str(v) for v in value] if isinstance(value, list) else []


def source_records(studio: Path) -> "list[dict]":
    """The fixture's current governed records, through the indexer's own
    readers (f015bd6183c8). The index rows these helpers read before were that
    same indexer's output, so the census below keeps its footing: it is
    recomputed here from the fixture, never taken from the renderer's
    hub_counts or capsule_rows."""
    return render_map.governed_records(studio)


def remove_sources(studio: Path, drop) -> int:
    """Delete every fixture source file whose record `drop` accepts; returns the
    number deleted. The file goes, so the record goes, as in a real tree."""
    dropped = 0
    for row in source_records(studio):
        if drop(row):
            (studio / row["path"]).unlink()
            dropped += 1
    return dropped


def retitle(path: Path, new_title: str) -> bool:
    """Rewrite the one-line `title:` of a governed file's FRONTMATTER as a YAML
    double-quoted scalar; True when it did. Never a body line (capsules carry
    `title:` lines in their schema examples) and never a block-scalar title,
    whose continuation lines a one-line rewrite would orphan."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return False
    end = text.find("\n---\n", 4)
    if end == -1:
        return False
    front, count = re.subn(
        r"^title:(?![ \t]*[|>]).*$",
        lambda _m: "title: " + json.dumps(new_title, ensure_ascii=False),
        text[:end],
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        return False
    path.write_text(front + text[end:], encoding="utf-8")
    return True


#: The per-hub census the subsystems table and the boxes carry, in the
#: contract's column order.
COUNT_TYPES = (
    "tool",
    "capsule-definition",
    "playbook",
    "how-to",
    "session-agent",
    "action",
    "loop",
    "pipeline",
)


def hub_census(studio: Path, hub_uid: str) -> "list[str]":
    """How many governed records of each COUNT_TYPES type tag `hub_uid` as a
    subsystem_hub — computed here, from the fixture's records, never from the
    tool's hub_counts."""
    counts = {t: 0 for t in COUNT_TYPES}
    for row in source_records(studio):
        if row.get("type") in counts and hub_uid in _hubs(row):
            counts[row["type"]] += 1
    return [str(counts[t]) for t in COUNT_TYPES]


def cell_texts(row_html: str) -> "list[str]":
    """The plain text of every <td> in one table row."""
    return [
        html.unescape(re.sub(r"<[^>]+>", "", cell)).strip()
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.DOTALL)
    ]


def capsule_titles(studio: Path) -> "list[str]":
    return [
        str(row.get("title") or row.get("uid"))
        for row in source_records(studio)
        if row.get("type") == "capsule-definition"
    ]


def hubs_with_capsules(studio: Path) -> "set[str]":
    records = source_records(studio)
    hub_uids = {s["uid"] for s in render_map.subsystems_of(records)}
    found: "set[str]" = set()
    for row in records:
        if row.get("type") == "capsule-definition":
            found.update(h for h in _hubs(row) if h in hub_uids)
    return found


def capsules_without_a_hub(studio: Path) -> int:
    return sum(
        1
        for row in source_records(studio)
        if row.get("type") == "capsule-definition" and not _hubs(row)
    )


def registry_last_releases(studio: Path) -> "dict[str, str]":
    """Highest release_version per subsystem_uid, version-tuple compared."""
    best: "dict[str, tuple[tuple[int, ...], str]]" = {}
    for line in (studio / REGISTRY_REL).read_text(encoding="utf-8").splitlines():
        row = _row(line) if line.strip() else None
        if row is None:
            continue
        uid, version = row.get("subsystem_uid"), row.get("release_version")
        if not uid or not version:
            continue
        key = tuple(int(p) for p in re.findall(r"\d+", str(version)))
        if uid not in best or key > best[uid][0]:
            best[uid] = (key, str(version))
    return {uid: version for uid, (_key, version) in best.items()}


def invariant_titles(studio: Path) -> "list[str]":
    """Titles of the numbered items under '## 3. OS-Level Invariants', with the
    period the bold carries stripped so the check is the same whether the
    renderer keeps it or not."""
    text = (studio / CONTROL_REL).read_text(encoding="utf-8")
    section = text.split("\n## 3. OS-Level Invariants", 1)[1].split("\n## ", 1)[0]
    return [t.rstrip(".") for t in re.findall(r"^\d+\. \*\*(.+?)\*\*", section, re.MULTILINE)]


def op_titles(studio: Path) -> "list[str]":
    text = (studio / DIGEST_REL).read_text(encoding="utf-8")
    section = text.split("\n## The 15 Operating Principles", 1)[1].split("\n## ", 1)[0]
    return re.findall(r"^\d+\. \*\*(.+?)\*\*", section, re.MULTILINE)


def version_text(studio: Path) -> str:
    for line in (studio / VERSION_REL).read_text(encoding="utf-8").splitlines():
        if line.strip():
            return line.strip()
    raise AssertionError("fixture version.md is empty")


def crew_first_table(studio: Path) -> "tuple[list[str], list[list[str]]]":
    """Header cells and rows of the FIRST pipe table between the crew-table
    markers of the fixture's crew brief."""
    text = (studio / CREW_BRIEF_REL).read_text(encoding="utf-8")
    block = text.split("<!-- crew-table:start -->", 1)[1].split("<!-- crew-table:end -->", 1)[0]
    table: "list[str]" = []
    for line in block.splitlines():
        if line.strip().startswith("|"):
            table.append(line.strip())
        elif table:
            break
    cells = lambda line: [c.strip() for c in line.strip("|").split("|")]  # noqa: E731
    return cells(table[0]), [cells(line) for line in table[2:]]


def review_caption(studio: Path, svg_name: str) -> str:
    """The View cell Appendix A gives `svg/<svg_name>`."""
    text = (studio / REVIEW_REL).read_text(encoding="utf-8")
    m = re.search(
        rf"^\| `svg/{re.escape(svg_name)}` \| (.+?) \|[ \t]*$", text, re.MULTILINE
    )
    if not m:
        raise AssertionError(f"Appendix A has no row for svg/{svg_name}")
    return m.group(1).strip()


def _text(fragment: str) -> str:
    """The plain text of an html fragment, entities decoded, whitespace collapsed."""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", fragment))).strip()


def map_figure_captions(section: str) -> "dict[str, str]":
    """{svg file name: its figcaption's text} for every <figure> on the Map that
    holds an <img> naming a figure file. Read from the page, never the tool."""
    out: "dict[str, str]" = {}
    for block in re.findall(r"<figure\b[^>]*>(.*?)</figure>", section, re.DOTALL):
        img = re.search(r'<img\b[^>]*\bsrc="([^"]+)"', block)
        cap = re.search(r"<figcaption\b[^>]*>(.*?)</figcaption>", block, re.DOTALL)
        if img:
            out[img.group(1).rsplit("/", 1)[-1]] = _text(cap.group(1)) if cap else ""
    return out


def set_appendix_caption(studio: Path, svg_name: str, caption: str) -> None:
    """Rewrite the View cell of svg/<svg_name>'s Appendix A row in the fixture's
    Review. The whole cell goes, even one already holding a `|`; exactly one row."""
    path = studio / REVIEW_REL
    text, count = re.subn(
        rf"^(\| `svg/{re.escape(svg_name)}` \| ).+( \|[ \t]*)$",
        lambda m: m.group(1) + caption + m.group(2),
        path.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    if count != 1:
        raise AssertionError(f"expected one Appendix A row for svg/{svg_name}, found {count}")
    path.write_text(text, encoding="utf-8")


def derived_inputs(studio: Path) -> "list[tuple[str, str]]":
    """fingerprint_inputs(...) over the fixture's projection, as the render
    calls it."""
    return render_map.fingerprint_inputs(
        studio / render_map.SOURCE_REL,
        studio / RESOURCES_REL,
        render_map.build_projection(studio),
        root=studio,
    )


class TheVisualAndTheResources(unittest.TestCase):
    """(a) — rendered on this studio: the generated visual and the declared
    resources both land, and the visual names every hub the governed files
    declare."""

    @classmethod
    def setUpClass(cls) -> None:
        result = run_tool("--vault-path", str(ROOT))
        assert result.returncode == 0, result.stderr
        cls.html = (ROOT / OUTPUT_REL).read_text(encoding="utf-8")
        cls.subsystems = render_map.read_subsystems(ROOT)

    def test_the_visual_is_inline_svg_with_a_labeled_box_per_subsystem(self) -> None:
        self.assertEqual(
            len(self.subsystems),
            9,
            "AC8 names nine subsystem hubs; the index now declares a different "
            "number, so either the substrate moved or the reader is wrong",
        )
        self.assertIn("<svg class=\"studio-viz\"", self.html)
        boxes = self.html.count('class="viz-box"')
        self.assertEqual(
            boxes,
            len(self.subsystems),
            "one box per subsystem, generated -- not a hand-drawn picture that "
            "keeps its old shape after a tenth hub arrives",
        )
        for sub in self.subsystems:
            self.assertIn(
                sub["title"][:25],
                self.html,
                f"{sub['uid']} has no label in the visual",
            )
            self.assertIn(
                f"{sub['uid']}.md",
                self.html,
                f"{sub['uid']}'s box links nowhere",
            )

    def test_the_three_bands_are_the_location_contract_s_layers(self) -> None:
        for label in ("Kernel", "Primitives", "Apps"):
            self.assertIn(f">{label}<", self.html)
        for folder in (".tropo/", "vault/", "agents/"):
            self.assertIn(folder, self.html)

    def test_the_resources_section_carries_every_declared_link(self) -> None:
        self.assertIn("<h2>Resources</h2>", self.html)
        self.assertTrue(DECLARED_LINKS, "the declared resources file has no links")
        for href in DECLARED_LINKS:
            if href.startswith("http"):
                needle = href
            else:  # rewritten from Studio-root-relative to boards/po/-relative
                needle = Path(href).name
            self.assertIn(
                needle,
                self.html,
                f"declared resource {href} did not reach the render",
            )


class BoxRender(unittest.TestCase):
    """(b) — a box carries no path from the machine that built it, and no
    overlay: it has no customer studio yet."""

    def test_box_output_has_no_absolute_path_and_no_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            self.assertEqual(
                run_tool("--vault-path", str(studio), "--box", "--overlay").returncode,
                0,
            )
            html = (studio / OUTPUT_REL).read_text(encoding="utf-8")
            self.assertNotIn("/Users/", html)
            self.assertNotIn(str(studio), html)
            self.assertNotIn("This studio</h2>", html)
            self.assertIn("<h2>Resources</h2>", html, "a box still ships the resources")
            self.assertIn('class="viz-box"', html, "a box still ships the visual")

    def test_a_box_render_links_only_what_the_box_carries(self) -> None:
        """AC8 'every link resolves' (Vela's read of the sealed candidate #2,
        f0152975b448: nine of 114 links dead in the box). A --box render turns a
        link whose target the box lacks into text; a link whose target ships keeps
        its anchor; the studio's own render (no --box) keeps every anchor."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            src = studio / "docs" / "tropo-studio-map.md"
            src.write_text(
                src.read_text(encoding="utf-8")
                + "\n\nSee [Gone](../vault/files/zzzzzzzz-not-in-this-box.md) and [Here](tropo-studio-map.md).\n",
                encoding="utf-8",
            )
            self.assertEqual(run_tool("--vault-path", str(studio), "--box").returncode, 0)
            html = (studio / OUTPUT_REL).read_text(encoding="utf-8")
            self.assertIn('<span class="unshipped" title="not in this box">Gone</span>', html)
            self.assertNotIn("zzzzzzzz-not-in-this-box", html)
            self.assertRegex(html, r'<a href="[^"]*tropo-studio-map\.md">Here</a>')
            # negative control: the studio's own render links what it names
            self.assertEqual(run_tool("--vault-path", str(studio)).returncode, 0)
            html = (studio / OUTPUT_REL).read_text(encoding="utf-8")
            self.assertRegex(html, r'<a href="[^"]*zzzzzzzz-not-in-this-box\.md">Gone</a>')

    def test_a_box_without_an_identity_manifest_reads_neutrally(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))  # no .tropo/studio-identity.md
            self.assertEqual(
                run_tool("--vault-path", str(studio), "--box").returncode, 0
            )
            html = (studio / OUTPUT_REL).read_text(encoding="utf-8")
            self.assertIn("This is the Studio Map for this studio.", html)


class OverlayRender(unittest.TestCase):
    """(c) — --overlay names this studio's own agents."""

    def test_overlay_lists_the_agents_of_the_studio_it_points_at(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            self.assertEqual(
                run_tool("--vault-path", str(studio), "--overlay").returncode, 0
            )
            html = (studio / OUTPUT_REL).read_text(encoding="utf-8")
            self.assertIn("This studio</h2>", html)
            self.assertIn("<h3>Agents</h3>", html)
            for slug in ("po", "metis"):
                self.assertIn(f"{slug}-activation.md", html)


class StalenessCoversEveryInput(unittest.TestCase):
    """(d) — the pair. The old fingerprint watched the Map alone; an edit to
    the resources file changed the render and nothing said so."""

    def test_check_stale_passes_fails_on_a_resources_edit_then_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            self.assertEqual(run_tool("--vault-path", str(studio)).returncode, 0)

            first = run_tool("--vault-path", str(studio), "--check-stale")
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("FRESH", first.stdout)

            resources = studio / RESOURCES_REL
            resources.write_text(
                resources.read_text(encoding="utf-8")
                + "- [A late arrival](CHANGELOG.md) — added after the render.\n",
                encoding="utf-8",
            )
            second = run_tool("--vault-path", str(studio), "--check-stale")
            self.assertEqual(
                second.returncode,
                1,
                "an edit to the resources file must make the render stale",
            )
            self.assertIn("STALE", second.stderr)

            self.assertEqual(run_tool("--vault-path", str(studio)).returncode, 0)
            third = run_tool("--vault-path", str(studio), "--check-stale")
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertIn("FRESH", third.stdout)
            self.assertIn("A late arrival", (studio / OUTPUT_REL).read_text(encoding="utf-8"))

    def test_a_subsystem_rename_in_its_hub_file_makes_it_stale_and_an_index_edit_does_not(self) -> None:
        """f015bd6183c8: the hub FILE is the input. The same rename written only
        into a (per-machine) index leaves the render FRESH; written into the
        hub file, it makes the render STALE."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            self.assertEqual(run_tool("--vault-path", str(studio)).returncode, 0)
            before = render_map.read_subsystems(studio)
            hub = next(s for s in before if s["title"] == "Tropo Rendering")
            (studio / INDEX_REL).write_text(
                json.dumps(
                    dict(hub, type="project", title="Tropo Renderings",
                         member_of=[render_map.SUBSYSTEMS_ROOT_UID])
                ) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(
                run_tool("--vault-path", str(studio), "--check-stale").returncode,
                0,
                "a rename that exists only in the index must not make the render stale",
            )
            self.assertTrue(retitle(studio / hub["path"], "Tropo Renderings"), "the hub file declares no title")
            self.assertNotEqual(
                render_map.subsystems_fingerprint(before),
                render_map.subsystems_fingerprint(render_map.read_subsystems(studio)),
                "the rename did not reach the subsystem list the render reads",
            )
            self.assertEqual(
                run_tool("--vault-path", str(studio), "--check-stale").returncode, 1
            )

    def test_the_map_s_own_body_fingerprint_is_still_published(self) -> None:
        """tropo-validate.py Check 37 reads this exact comment. Extending the
        fingerprint must not take the validator's instrument away."""
        html = (ROOT / OUTPUT_REL).read_text(encoding="utf-8")
        self.assertIn("<!-- tropo:derived-render", html)
        self.assertRegex(html, r"tropo:source-body-sha256:[0-9a-f]{64}")
        self.assertRegex(html, r"tropo:render-fingerprint:[0-9a-f]{64}")
        self.assertIn("tropo:render-inputs:", html)
        self.assertIn(RESOURCES_REL.as_posix(), html)


class MissingResourcesIsLoud(unittest.TestCase):
    """(e) — the declared file is required. Mike asked for links on the shipped
    HTML; a render that drops them without a word is the defect."""

    def test_render_refuses_and_names_the_missing_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_resources=False)
            result = run_tool("--vault-path", str(studio))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("studio-map-resources.md", result.stderr)
            self.assertFalse(
                (studio / OUTPUT_REL).exists(),
                "a refused render must leave no half-built artifact behind",
            )


# ---------------------------------------------------------------------------
# Wave 2 (f0151b4347af): the derived sections.
# ---------------------------------------------------------------------------


class DerivedSectionsArePresent(unittest.TestCase):
    """Rendered once on a fixture that carries every source: each derived
    section lands, says it is derived, and shows one fact only its source
    could have supplied. The defect class: a section that is hand-written
    in the generator (and so cannot move when the substrate does), or one
    that renders as an empty heading because the reader silently found
    nothing."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.studio = make_studio(Path(cls._tmp.name), with_derived=True)
        cls.html = render_of(cls.studio)
        cls.subsystems = render_map.read_subsystems(cls.studio)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _section(self, name: str) -> str:
        section = section_of(self.html, name)
        self.assertIsNotNone(section, f"no <section class=\"map-derived map-{name}\"> in the render")
        return section  # type: ignore[return-value]

    def test_every_derived_section_says_it_is_derived_at_render(self) -> None:
        """Catches a derived section shipped without its provenance line — a
        reader must be told the block is read from the substrate at render,
        not hand-maintained in the Map."""
        for name in DERIVED_SECTIONS:
            with self.subTest(section=name):
                caption = derived_caption(self._section(name))
                self.assertIsNotNone(caption, f"map-{name} has no <p class=\"derived-caption\">")
                self.assertIn("derived from", caption.lower(), f"map-{name}: {caption!r}")
                self.assertIn("at render", caption.lower(), f"map-{name}: {caption!r}")

    def test_map_subsystems_lists_the_nine_hubs_with_their_counts(self) -> None:
        """Catches a subsystems section that is not read from the index: every
        one of the nine hubs the index declares must have a row, and that
        row's counts must be the per-hub census (COUNT_TYPES, in order) of
        the rows tagging it — recomputed here from the fixture, so a count
        the tool hard-codes, mislabels, or keys on the wrong tag fails."""
        self.assertEqual(len(self.subsystems), 9)
        section = self._section("subsystems")
        for sub in self.subsystems:
            row = re.search(
                rf"<tr[^>]*>(?:(?!</tr>).)*{re.escape(sub['uid'])}\.md.*?</tr>",
                section,
                re.DOTALL,
            )
            self.assertIsNotNone(row, f"hub {sub['uid']} ({sub['title']}) has no row")
            cells = cell_texts(row.group(0))
            expected = hub_census(self.studio, sub["uid"])
            width = len(expected)
            windows = [cells[i : i + width] for i in range(len(cells) - width + 1)]
            self.assertIn(
                expected,
                windows,
                f"{sub['title']}: census {expected} is not a run of that row's cells {cells}",
            )

    def test_map_subsystems_shows_the_registry_s_last_release_per_hub(self) -> None:
        """Catches a subsystems section that never reads the subsystem
        registry: the highest release_version the registry records for a hub
        must reach the render."""
        last = registry_last_releases(self.studio)
        self.assertTrue(last, "the fixture registry records no releases")
        section = html.unescape(self._section("subsystems"))
        for uid, version in sorted(last.items()):
            self.assertIn(version, section, f"hub {uid}'s last release {version} is not in map-subsystems")

    def test_the_visual_s_boxes_carry_a_counts_line_each(self) -> None:
        """Catches the visual keeping its pre-Wave-2 shape: each of the nine
        boxes gains one `N tools · N capsules · N playbooks · N skills` line."""
        svg = re.search(r'<svg class="studio-viz".*?</svg>', self.html, re.DOTALL)
        self.assertIsNotNone(svg, "no generated visual in the render")
        lines = COUNTS_RE.findall(html.unescape(svg.group(0)))
        self.assertEqual(
            len(lines),
            len(self.subsystems),
            f"expected one counts line per box, found {len(lines)}: {lines}",
        )

    def test_map_types_groups_capsules_per_hub_in_details_blocks(self) -> None:
        """Catches a types section that is not the index's capsule-definition
        rows: a <details> per hub that has capsules, the capsule titles from
        the index, and an unassigned group for the rows that name no hub."""
        section = self._section("types")
        self.assertGreaterEqual(
            section.count("<details"),
            len(hubs_with_capsules(self.studio)),
            "fewer <details> blocks than hubs that have capsules",
        )
        titles = capsule_titles(self.studio)
        self.assertTrue(titles, "the fixture index has no capsule-definition rows")
        unescaped = html.unescape(section)
        for title in titles:
            if len(title) <= 40:  # long titles may be shortened for display
                self.assertIn(title, unescaped, f"capsule {title!r} is not in map-types")
        if capsules_without_a_hub(self.studio):
            self.assertIn("unassigned", unescaped.lower(), "capsules without a hub have no group")

    def test_map_rules_lists_the_invariants_and_op_titles_with_links_home(self) -> None:
        """Catches a rules section that restates the invariants rather than
        reading TROPO-CONTROL.md: every numbered invariant title, in an <ol>,
        each linking home by a relative href; and the fifteen OP titles."""
        section = self._section("rules")
        unescaped = html.unescape(section)
        invariants = invariant_titles(self.studio)
        self.assertIn("UID requirement", invariants)
        for title in invariants:
            self.assertIn(title, unescaped, f"invariant {title!r} is not in map-rules")
        ordered = re.search(r"<ol[^>]*>(.*?)</ol>", section, re.DOTALL)
        self.assertIsNotNone(ordered, "the invariants are an <ol>")
        items = re.findall(r"<li[^>]*>(.*?)</li>", ordered.group(1), re.DOTALL)
        self.assertEqual(len(items), len(invariants), "one <li> per invariant")
        home = f'href="../../{CONTROL_REL.as_posix()}'
        for number, item in enumerate(items, 1):
            self.assertIn(
                home, item, f"invariant {number} does not link to TROPO-CONTROL.md relative to boards/po/"
            )
        principles = op_titles(self.studio)
        self.assertEqual(len(principles), 15)
        for title in principles:
            self.assertIn(title, unescaped, f"operating principle {title!r} is not in map-rules")

    def test_map_work_carries_the_version_and_the_crew_table(self) -> None:
        """Catches a work section that hand-writes the release: the line must
        carry version.md's text, and (studio mode) the crew brief's first
        table with its agents."""
        section = self._section("work")
        unescaped = html.unescape(section)
        self.assertIn(version_text(self.studio), unescaped)
        header, rows = crew_first_table(self.studio)
        self.assertTrue(rows, "the fixture crew brief's first table has no rows")
        self.assertIn("<table", section, "studio mode renders the crew table")
        for cell in header:
            self.assertIn(cell, unescaped, f"crew table header {cell!r} missing")
        for row in rows:
            self.assertIn(row[0], unescaped, f"crew member {row[0]!r} missing from map-work")

    def test_map_figures_embeds_the_four_review_diagrams_with_their_captions(self) -> None:
        """Catches figures that point at docs/ from the wrong directory (a
        broken <img> in boards/po/) or that lose Appendix A's caption."""
        section = self._section("figures")
        images = re.findall(r"<img[^>]+>", section)
        self.assertEqual(len(images), 4, f"expected the four selected figures, got {images}")
        wanted = f"../../{REVIEW_SVG_REL.as_posix()}/01-system-map.svg"
        self.assertTrue(
            any(f'="{wanted}"' in img for img in images),
            f"no <img> points at {wanted}; images: {images}",
        )
        for name in ("02-capsule-type-system", "12-two-pipeline-dag", "17-genesis-arrival"):
            self.assertIn(f"../../{REVIEW_SVG_REL.as_posix()}/{name}.svg", section)
        self.assertIn("<figcaption", section)
        self.assertIn(review_caption(self.studio, "01-system-map.svg"), html.unescape(section))
        # v6: each of the four is its own <figure>, its <img> naming the file and its own
        # <figcaption> opening with that figure's Appendix A cell (not a caption elsewhere).
        captions = map_figure_captions(section)
        for name in ("01-system-map", "02-capsule-type-system", "12-two-pipeline-dag", "17-genesis-arrival"):
            with self.subTest(figure=name):
                self.assertIn(f"{name}.svg", captions, f"no <figure> holds an <img> of {name}.svg")
                self.assertTrue(
                    captions[f"{name}.svg"].startswith(review_caption(self.studio, f"{name}.svg") + " · "),
                    f"{name}.svg's figcaption is not its Appendix A cell: {captions[f'{name}.svg']!r}",
                )


class DerivedSectionsAreAbsentWithoutTheirSource(unittest.TestCase):
    """Each section is ABSENT — no class, no empty heading — when its source
    is not there, and the render still exits 0. The defect: a box whose Map
    shows 'Rules' over nothing because the box has no boot digest, or a
    render that dies on a pre-genesis studio with no version file."""

    def _assert_absent(self, studio: Path, name: str, *args: str) -> str:
        html_text = render_of(studio, *args)
        self.assertFalse(
            has_section_class(html_text, name),
            f"map-{name} rendered although its source is absent",
        )
        return html_text

    def test_no_subsystem_hub_files_means_no_map_subsystems(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            root = render_map.SUBSYSTEMS_ROOT_UID
            dropped = remove_sources(
                studio,
                lambda r: r.get("type") == "project" and root in (r.get("member_of") or []),
            )
            self.assertEqual(dropped, 9, "the nine hub projects, and only those")
            self.assertEqual(render_map.read_subsystems(studio), [])
            self._assert_absent(studio, "subsystems")

    def test_no_capsule_definition_files_means_no_map_types(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            self.assertGreater(
                remove_sources(studio, lambda r: r.get("type") == "capsule-definition"), 0
            )
            html_text = self._assert_absent(studio, "types")
            self.assertTrue(has_section_class(html_text, "rules"), "only map-types should go")

    def test_no_control_file_and_no_boot_digest_means_no_map_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            (studio / CONTROL_REL).unlink()
            (studio / DIGEST_REL).unlink()
            html_text = self._assert_absent(studio, "rules")
            self.assertTrue(has_section_class(html_text, "work"), "only map-rules should go")

    def test_no_version_and_no_crew_brief_means_no_map_work(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            (studio / VERSION_REL).unlink()
            (studio / CREW_BRIEF_REL).unlink()
            html_text = self._assert_absent(studio, "work")
            self.assertTrue(has_section_class(html_text, "rules"), "only map-work should go")

    def test_no_version_in_box_mode_means_no_map_work_even_with_a_crew_brief(self) -> None:
        """A box never renders the crew table, so with no version file there
        is nothing left for map-work to say."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            (studio / VERSION_REL).unlink()
            self.assertTrue((studio / CREW_BRIEF_REL).is_file())
            self._assert_absent(studio, "work", "--box")

    def test_no_architecture_review_is_refused_and_named(self) -> None:
        """f01513370a02 item 4: the one source that is not optional. Before v6 the
        Map rendered without its figures when the Review was gone, so a Review
        moved without its readers left a Map that said nothing."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            render_of(studio)
            (studio / REVIEW_REL).unlink()
            self.assertTrue((studio / REVIEW_SVG_REL).is_dir(), "the SVGs alone are not a source")
            stale = run_tool("--vault-path", str(studio), "--check-stale")
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn(REVIEW_REL.as_posix(), stale.stderr)
            (studio / OUTPUT_REL).unlink()
            result = run_tool("--vault-path", str(studio))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(REVIEW_REL.as_posix(), result.stderr)
            self.assertFalse((studio / OUTPUT_REL).exists(), "a refused render must write no page")


class BoxHonestyWithDerivedSources(unittest.TestCase):
    """--box with every derived source present: the version ships, the crew
    does not, and no path from the building machine or its studio leaks.
    The defect: a customer's first Map naming the vendor's agents, or the
    vendor's disk."""

    def test_a_box_carries_the_version_but_no_crew_table_and_no_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            html_text = render_of(studio, "--box")
            self.assertNotIn("/Users/", html_text)
            self.assertNotIn("argo-os", html_text)
            self.assertNotIn(str(studio), html_text)
            self.assertNotIn("<h3>Crew", html_text)
            _header, rows = crew_first_table(studio)
            slugs = [row[0] for row in rows]
            self.assertTrue(slugs)
            for slug in slugs:
                self.assertNotIn(f"<td>{slug}</td>", html_text, f"crew cell for {slug} in a box")
            work = section_of(html_text, "work")
            self.assertIsNotNone(work, "a box still carries map-work: the version is box content")
            self.assertIn(version_text(studio), html.unescape(work))
            self.assertNotIn("<table", work, "a box's map-work must not carry the crew table")
            for slug in slugs:
                self.assertNotIn(slug, html.unescape(work), f"{slug} named in a box's map-work")


class DerivedFingerprintLabels(unittest.TestCase):
    """The composite lists one label per derived source when it exists, and
    drops it when the source is gone — the crew brief being the one input
    deliberately left out. The defect: a label that is always there (so a
    missing source hashes as something and the render never goes stale when
    it arrives) or one that is never there (an unfingerprinted input)."""

    def test_every_derived_label_is_listed_when_its_source_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            inputs = derived_inputs(studio)
            labels = [label for label, _digest in inputs]
            for prefix in DERIVED_LABELS:
                matches = [label for label in labels if label.startswith(prefix)]
                self.assertEqual(len(matches), 1, f"{prefix}: expected one label, found {matches} in {labels}")
            for label, digest in inputs:
                self.assertRegex(digest, r"^[0-9a-f]{64}$", f"{label}: not a sha256")
            # The three Wave-1 labels are still first in line.
            self.assertEqual(labels[0], render_map.SOURCE_REL.as_posix())
            self.assertEqual(labels[1], RESOURCES_REL.as_posix())
            self.assertTrue(labels[2].startswith(LABEL_SUBSYSTEMS), labels)
            self.assertFalse(
                [label for label in labels if "crew-brief" in label],
                "the crew brief is live state and must not be fingerprinted",
            )
            capsules = [label for label in labels if label.startswith(LABEL_CAPSULES)][0]
            self.assertEqual(
                capsules, f"{LABEL_CAPSULES}{len(capsule_titles(studio))}]",
                "the capsules label carries the capsule-row count",
            )

    def test_a_label_is_omitted_when_its_source_is_removed(self) -> None:
        def unlink(rel: Path):
            return lambda studio: (studio / rel).unlink()

        def an_index_appears(studio: Path) -> None:
            # f015bd6183c8: an operator index is never an input, so one showing
            # up (stale, here) may not add or drop a single label.
            (studio / INDEX_REL).write_text(
                '{"uid": "99ed55fd", "type": "project", "title": "stale"}\n', encoding="utf-8"
            )

        removals = (
            ("a stale vault/00-index.jsonl appearing", an_index_appears, set()),
            (
                "every capsule-definition file",
                lambda studio: remove_sources(studio, lambda r: r.get("type") == "capsule-definition"),
                {LABEL_CAPSULES},
            ),
            (REGISTRY_REL.as_posix(), unlink(REGISTRY_REL), {LABEL_REGISTRY}),
            (CONTROL_REL.as_posix(), unlink(CONTROL_REL), {LABEL_CONTROL}),
            (DIGEST_REL.as_posix(), unlink(DIGEST_REL), {LABEL_DIGEST}),
            (VERSION_REL.as_posix(), unlink(VERSION_REL), {LABEL_VERSION}),
        )
        for name, remove, gone in removals:
            with self.subTest(removed=name), tempfile.TemporaryDirectory() as tmp_str:
                studio = make_studio(Path(tmp_str), with_derived=True)
                remove(studio)
                labels = [label for label, _digest in derived_inputs(studio)]
                for prefix in DERIVED_LABELS:
                    present = any(label.startswith(prefix) for label in labels)
                    if prefix in gone:
                        self.assertFalse(present, f"{prefix} listed although {name} is gone: {labels}")
                    else:
                        self.assertTrue(present, f"{prefix} dropped although only {name} changed: {labels}")
        # f01513370a02 item 4: the Review is the one derived source that is not optional. Its
        # label is never silently dropped from the composite; the inputs are refused by name.
        with self.subTest(removed=REVIEW_REL.as_posix()), tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            (studio / REVIEW_REL).unlink()
            with self.assertRaises(render_map.RenderInputError) as caught:
                derived_inputs(studio)
            self.assertIn(REVIEW_REL.as_posix(), str(caught.exception))

    def test_the_crew_brief_is_live_state_and_never_makes_the_render_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            render_of(studio)
            brief = studio / CREW_BRIEF_REL
            brief.write_text(brief.read_text(encoding="utf-8") + "x", encoding="utf-8")
            result = run_tool("--vault-path", str(studio), "--check-stale")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("FRESH", result.stdout)


def _append_a_character(rel: Path):
    """A byte body_sha256 cannot normalize away (a trailing newline would be)."""

    def edit(studio: Path) -> None:
        path = studio / rel
        path.write_text(path.read_text(encoding="utf-8") + "x", encoding="utf-8")

    return edit


def _move_one_tool_to_another_hub(studio: Path) -> None:
    """Re-tag ONE tool's source file from its hub to another hub. Only a file
    that names its single hub uid exactly once is used, so nothing else in it
    moves (f015bd6183c8: the file is the input; there is no index row to edit)."""
    records = source_records(studio)
    hub_uids = [s["uid"] for s in render_map.subsystems_of(records)]
    for row in sorted(records, key=lambda r: str(r.get("path"))):
        hubs = _hubs(row)
        if row.get("type") != "tool" or len(hubs) != 1 or hubs[0] not in hub_uids:
            continue
        path = studio / row["path"]
        text = path.read_text(encoding="utf-8")
        if text.count(hubs[0]) != 1:
            continue
        other = next(uid for uid in hub_uids if uid != hubs[0])
        path.write_text(text.replace(hubs[0], other), encoding="utf-8")
        return
    raise AssertionError("no tool source file names exactly one hub uid exactly once")


def _rename_one_capsule(studio: Path) -> None:
    """Retitle ONE capsule-definition source file whose frontmatter declares a
    one-line `title:` (some capsules carry none and take a derived title), and
    confirm the projection now shows the new title."""
    for row in sorted(source_records(studio), key=lambda r: str(r.get("path"))):
        if row.get("type") != "capsule-definition":
            continue
        new_title = f"{row.get('title', '')} (renamed)"
        if not retitle(studio / row["path"], new_title):
            continue
        if new_title not in [r.get("title") for r in source_records(studio)]:
            raise AssertionError(f"{row['path']} was retitled but the projection still shows the old title")
        return
    raise AssertionError("the fixture has no capsule-definition file with a frontmatter title: line")


def _edit_one_figure_caption(studio: Path) -> None:
    path = studio / REVIEW_REL
    text, count = re.subn(
        r"^(\| `svg/01-system-map\.svg` \| .+?)( \|[ \t]*)$",
        r"\1 (caption edited)\2",
        path.read_text(encoding="utf-8"),
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise AssertionError("Appendix A row for 01-system-map.svg not found")
    path.write_text(text, encoding="utf-8")


class EachDerivedLabelSeesOnlyItsOwnEdit(unittest.TestCase):
    """Per new label: a render is FRESH, an edit to that label's source makes
    --check-stale exit 1 (positive), and — the mutation — with that one label
    filtered out of the inputs the composite is UNCHANGED across the edit, so
    the label is the only thing that saw it. The defect on the positive side
    is an input the composite cannot see; on the mutation side, a label that
    passes the positive only because a sibling (say, a whole-file hash of the
    index) happens to move too, which would leave the label itself dead."""

    def _assert_label_sees_only_its_edit(self, prefix: str, edit) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            render_of(studio)
            fresh = run_tool("--vault-path", str(studio), "--check-stale")
            self.assertEqual(fresh.returncode, 0, f"{prefix}: {fresh.stderr}")
            self.assertIn("FRESH", fresh.stdout, prefix)

            before = derived_inputs(studio)
            edit(studio)
            after = derived_inputs(studio)

            stale = run_tool("--vault-path", str(studio), "--check-stale")
            self.assertEqual(
                stale.returncode, 1, f"{prefix}: an edit to this input must make the render stale"
            )
            self.assertIn("STALE", stale.stderr, prefix)

            digest_before = [d for label, d in before if label.startswith(prefix)]
            digest_after = [d for label, d in after if label.startswith(prefix)]
            self.assertEqual(len(digest_before), 1, f"{prefix}: not listed exactly once before the edit: {before}")
            self.assertEqual(len(digest_after), 1, f"{prefix}: not listed exactly once after the edit: {after}")
            self.assertNotEqual(
                digest_before[0], digest_after[0], f"{prefix}: this label did not see its own edit"
            )
            without = lambda inputs: [e for e in inputs if not e[0].startswith(prefix)]  # noqa: E731
            self.assertEqual(
                render_map.composite_fingerprint(without(before)),
                render_map.composite_fingerprint(without(after)),
                f"{prefix}: with this label filtered out the composite still moved, so another "
                f"input saw the edit too and this label is not what carries it",
            )

    def test_hub_counts_label_sees_a_tool_changing_hub(self) -> None:
        self._assert_label_sees_only_its_edit(LABEL_HUB_COUNTS, _move_one_tool_to_another_hub)

    def test_capsules_label_sees_a_capsule_rename(self) -> None:
        self._assert_label_sees_only_its_edit(LABEL_CAPSULES, _rename_one_capsule)

    def test_registry_label_sees_a_registry_edit(self) -> None:
        self._assert_label_sees_only_its_edit(LABEL_REGISTRY, _append_a_character(REGISTRY_REL))

    def test_control_label_sees_a_tropo_control_edit(self) -> None:
        self._assert_label_sees_only_its_edit(LABEL_CONTROL, _append_a_character(CONTROL_REL))

    def test_digest_label_sees_a_boot_digest_edit(self) -> None:
        self._assert_label_sees_only_its_edit(LABEL_DIGEST, _append_a_character(DIGEST_REL))

    def test_version_label_sees_a_version_edit(self) -> None:
        self._assert_label_sees_only_its_edit(LABEL_VERSION, _append_a_character(VERSION_REL))

    def test_review_figures_label_sees_a_caption_edit(self) -> None:
        self._assert_label_sees_only_its_edit(LABEL_FIGURES, _edit_one_figure_caption)


def _write_agents_hub(studio: Path, home: "str | None") -> None:
    """Replace the fixture's Tropo Agents hub file with a minimal one declaring
    `home` (or no home key at all)."""
    hub = next(s for s in render_map.read_subsystems(studio) if s["uid"] == "99ed55fd")
    home_line = f"subsystem_home: {home}   # the folder this subsystem lives in\n" if home else ""
    (studio / hub["path"]).write_text(
        "---\nuid: 99ed55fd\ntype: project\ntitle: Tropo Agents\nmember_of:\n- "
        f"{render_map.SUBSYSTEMS_ROOT_UID}\n{home_line}---\n\n# Tropo Agents\n",
        encoding="utf-8",
    )


def _write_stale_agents_row(studio: Path, home: str) -> None:
    """An operator index whose Tropo Agents row claims `home`."""
    (studio / INDEX_REL).write_text(
        json.dumps(
            {"uid": "99ed55fd", "type": "project", "title": "Tropo Agents",
             "member_of": [render_map.SUBSYSTEMS_ROOT_UID], "subsystem_home": home}
        ) + "\n",
        encoding="utf-8",
    )


class TheFileWinsOverAStaleRow(unittest.TestCase):
    """Metis G121, 2026-09-05, measured on her own clone: the hub file said
    `vault/` (the default) and the --only-written index row still said `boards/`;
    the first cut used the default as its absent-sentinel and took the row. The
    file was made the source then; since f015bd6183c8 the row is not read at
    all, so a stale row can neither win a tie-break nor fill a gap."""

    def test_file_home_equal_to_default_beats_a_stale_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            _write_agents_hub(studio, "vault/")
            _write_stale_agents_row(studio, "boards/")
            subs = {s["uid"]: s for s in render_map.read_subsystems(studio)}
            self.assertEqual(subs["99ed55fd"]["home"], "vault/", "the file's vault/ must win over the row's boards/")
            self.assertEqual(render_map.band_of(subs["99ed55fd"]["home"]), "primitives")

    def test_a_stale_row_never_fills_in_for_a_file_without_the_key(self) -> None:
        """Before f015bd6183c8 the row was the fallback for a file with no key;
        a row is per-machine, so that fallback made the band depend on the
        clone. A file without the key now takes the contract's default."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            _write_agents_hub(studio, None)
            _write_stale_agents_row(studio, "agents/")
            subs = {s["uid"]: s for s in render_map.read_subsystems(studio)}
            self.assertEqual(
                subs["99ed55fd"]["home"], render_map.DEFAULT_HOME, "no key in the file: the default, never the row"
            )


class TheHomeComesFromTheHubFile(unittest.TestCase):
    """Metis G121, 2026-09-05, measured: a full index rebuild did not carry
    `subsystem_home` into every row, so a renderer reading rows shipped a
    picture with every hub collapsed into the vault band. The governed truth is
    the hub file's frontmatter, and since f015bd6183c8 it is the only thing
    read."""

    def test_a_hub_file_s_declared_home_places_its_box(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str))
            _write_agents_hub(studio, "agents/")
            subs = {s["uid"]: s for s in render_map.read_subsystems(studio)}
            self.assertEqual(subs["99ed55fd"]["home"], "agents/", "home must come from the hub file, not the row")
            self.assertEqual(render_map.band_of(subs["99ed55fd"]["home"]), "apps")
            self.assertEqual(run_tool("--vault-path", str(studio), "--box").returncode, 0)
            html_text = (studio / OUTPUT_REL).read_text(encoding="utf-8")
            box = re.search(r'<a href="[^"]*99ed55fd\.md"[^>]*>(.*?)</a>', html_text, re.DOTALL)
            self.assertIsNotNone(box, "the Agents hub has a box")
            self.assertIn(">agents/<", box.group(1), "the box shows the home read from the hub file")
            # and the fingerprint sees a re-homing: the same hub at a different home hashes differently
            moved = [dict(s, home="vault/") if s["uid"] == "99ed55fd" else s for s in subs.values()]
            self.assertNotEqual(
                render_map.subsystems_fingerprint(list(subs.values())),
                render_map.subsystems_fingerprint(moved),
                "a hub changing band must move the subsystems fingerprint",
            )


# ---------------------------------------------------------------------------
# v6 (dev-spec f01513370a02): the Review at its stable path, with one source for
# each figure's caption (Appendix A) and one for its place (the body's own link).
# ---------------------------------------------------------------------------

REVIEW_TOOL = ROOT / "vault" / "tools" / "tropo-render-architecture-review.py"
REVIEW_PAGE = "rendered-review.html"  # written inside the fixture with --output, never the tree's page
FIGURE_LINK_RE = re.compile(r"\]\(svg/([0-9]{2}-[a-z0-9-]+)\.svg\)")


def run_review(studio: Path, *args: str) -> subprocess.CompletedProcess:
    """The Review renderer, run from inside `studio`: it finds its Studio root from
    the working directory, as it does in a real Studio."""
    return subprocess.run(
        [sys.executable, str(REVIEW_TOOL), *args],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(studio),
    )


def review_studio(tmp: Path, with_review: bool = True) -> Path:
    """A temp Studio root (.tropo/ and vault/ mark it) carrying a copy of this
    Studio's Review at the stable path and its svg/ folder, so a test can edit a
    caption, move a link or delete a figure without touching the original."""
    studio = tmp / "review-studio"
    (studio / ".tropo").mkdir(parents=True)
    (studio / "vault").mkdir(parents=True)
    if with_review:
        (studio / REVIEW_REL).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / REVIEW_REL, studio / REVIEW_REL)
        shutil.copytree(ROOT / REVIEW_SVG_REL, studio / REVIEW_SVG_REL)
    return studio


def render_review(studio: Path) -> str:
    """Render the fixture's Review to REVIEW_PAGE (exit 0 or raise) and return the page."""
    result = run_review(studio, "--output", str(studio / REVIEW_PAGE))
    if result.returncode != 0:
        raise AssertionError(f"Review render failed ({result.returncode}): {result.stdout}{result.stderr}")
    return (studio / REVIEW_PAGE).read_text(encoding="utf-8")


def body_figure_links(md_text: str) -> "list[tuple[str, int | None]]":
    """(figure, number of the `## N.` section it sits in) for each figure, in the
    order the body FIRST links it. Read from the markdown here, independently of
    the renderer."""
    out: "list[tuple[str, int | None]]" = []
    seen: "set[str]" = set()
    section = None
    for line in md_text.splitlines():
        if line.startswith("## "):
            m = re.match(r"##\s+(\d+)\.", line)
            section = int(m.group(1)) if m else None
        for name in FIGURE_LINK_RE.findall(line):
            if name not in seen:
                seen.add(name)
                out.append((name, section))
    return out


def _svg_inner(svg_text: str) -> "str | None":
    m = re.search(r"<svg\b[^>]*>(.*)</svg>", svg_text, re.DOTALL)
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else None


def review_figure_nodes(page: str, svg_dir: Path) -> "list[tuple[str | None, str, int | None]]":
    """Every <figure> element on a Review page, in page order: (the figure file
    whose markup its inline <svg> carries, or None; its figcaption's text; the
    number of the nearest <h2> above it, or None). A file name or a caption in
    running text is not a figure."""
    by_inner = {_svg_inner(p.read_text(encoding="utf-8")): p.stem for p in svg_dir.glob("*.svg")}
    heads = [(m.start(), _text(m.group(1))) for m in re.finditer(r"<h2\b[^>]*>(.*?)</h2>", page, re.DOTALL)]
    nodes: "list[tuple[str | None, str, int | None]]" = []
    for m in re.finditer(r"<figure\b[^>]*>(.*?)</figure>", page, re.DOTALL):
        block = m.group(1)
        cap = re.search(r"<figcaption\b[^>]*>(.*?)</figcaption>", block, re.DOTALL)
        above = [text for pos, text in heads if pos < m.start()]
        num = re.match(r"(\d+)\.", above[-1]) if above else None
        nodes.append(
            (by_inner.get(_svg_inner(block)), _text(cap.group(1)) if cap else "", int(num.group(1)) if num else None)
        )
    return nodes


def _review_lines(studio: Path) -> "list[str]":
    return (studio / REVIEW_REL).read_text(encoding="utf-8").split("\n")


def _the_one_line(lines: "list[str]", predicate, what: str) -> int:
    hits = [i for i, line in enumerate(lines) if predicate(line)]
    if len(hits) != 1:
        raise AssertionError(f"expected exactly one {what}, found {len(hits)}")
    return hits[0]


def _diagram_line(svg_name: str):
    return lambda line: line.startswith("**Diagram:**") and f"](svg/{svg_name})" in line


def move_body_link(studio: Path, svg_name: str, after: str) -> None:
    """Move the body's one `**Diagram:**` line for svg_name to just after the one
    for `after`, as a paragraph of its own. Nothing else in the file changes."""
    lines = _review_lines(studio)
    moving = lines.pop(_the_one_line(lines, _diagram_line(svg_name), f"body link to {svg_name}"))
    at = _the_one_line(lines, _diagram_line(after), f"body link to {after}") + 1
    lines[at:at] = ["", moving]
    (studio / REVIEW_REL).write_text("\n".join(lines), encoding="utf-8")


def drop_review_line(studio: Path, predicate, what: str) -> None:
    lines = _review_lines(studio)
    del lines[_the_one_line(lines, predicate, what)]
    (studio / REVIEW_REL).write_text("\n".join(lines), encoding="utf-8")


class TheReviewRendersFromItsOwnDocument(unittest.TestCase):
    """v6 (f01513370a02, AC4 and Implementation Contract item 3), on a copy of this
    Studio's Review: every figure the body links is a real <figure> on the page, in
    the body's order, under the section that links it, captioned with its Appendix A
    cell. The defect: a caption or a place the tool keeps for itself, which a later
    edition's document cannot move."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.studio = review_studio(Path(cls._tmp.name))
        cls.md = (cls.studio / REVIEW_REL).read_text(encoding="utf-8")
        cls.page = render_review(cls.studio)
        cls.nodes = review_figure_nodes(cls.page, cls.studio / REVIEW_SVG_REL)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_every_body_linked_figure_is_a_real_figure_in_the_body_s_order_and_section(self) -> None:
        links = body_figure_links(self.md)
        self.assertEqual(len(links), 15, "the v6 body links fifteen figures")
        self.assertEqual(len(self.nodes), 15, f"expected fifteen <figure> elements, found {len(self.nodes)}")
        self.assertNotIn(None, [n for n, _c, _s in self.nodes], "a <figure> whose svg is none of the figure files")
        self.assertEqual([(n, s) for n, _c, s in self.nodes], links)

    def test_every_figcaption_is_the_figure_s_appendix_a_cell(self) -> None:
        for name, caption, _section in self.nodes:
            with self.subTest(figure=name):
                self.assertEqual(caption, review_caption(self.studio, f"{name}.svg"))

    def test_the_page_header_carries_this_edition_s_own_stamp(self) -> None:
        """The header is read from the document's frontmatter. Before v6 it was
        written in the tool for v5 ('Supersedes the v4 review', a measured_at_commit
        that v6 does not carry)."""
        meta = re.search(r'<div class="docmeta">(.*?)</div>', self.page, re.DOTALL)
        self.assertIsNotNone(meta, "the page has no docmeta block")
        meta_text = _text(meta.group(1))
        frontmatter = self.md.split("\n---\n", 1)[0]
        supersedes = re.search(r"^supersedes:\s*'?([0-9a-f]+)'?\s*$", frontmatter, re.MULTILINE)
        tag = re.search(r"^measured_at_box_tag:\s*'?([^'\s]+)'?\s*$", frontmatter, re.MULTILINE)
        self.assertIsNotNone(supersedes, "the fixture's Review declares no supersedes")
        self.assertIsNotNone(tag, "the fixture's Review declares no measured_at_box_tag")
        self.assertIn(supersedes.group(1), meta_text)
        self.assertIn(tag.group(1), meta_text)
        self.assertIn(REVIEW_REL.as_posix(), meta_text)
        self.assertNotIn("v4 review", meta_text)
        self.assertNotIn("unknown", meta_text)

    def test_the_tool_names_no_figure_file_of_its_own(self) -> None:
        """A table of captions or placements has to name the figures; the tool names
        none. (The behaviour tests below are the proof; this is the cheap guard.)"""
        source = REVIEW_TOOL.read_text(encoding="utf-8")
        named = sorted(p.stem for p in (ROOT / REVIEW_SVG_REL).glob("*.svg") if p.stem in source)
        self.assertEqual(named, [], "the renderer names figure files itself: a second reader of caption or place")


class TheReviewFollowsItsDocument(unittest.TestCase):
    """Edit the document, render, and the page moves with it: a caption edited in
    Appendix A, a link moved to another section, a caption holding a `|`. Each
    uses a figure the Studio Map embeds."""

    def test_a_caption_edited_in_appendix_a_is_the_figure_s_caption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            old = review_caption(studio, "01-system-map.svg")
            new = "Edited in Appendix A alone: the nine subsystems, three layers and the lane outside."
            set_appendix_caption(studio, "01-system-map.svg", new)
            nodes = review_figure_nodes(render_review(studio), studio / REVIEW_SVG_REL)
            captions = {n: c for n, c, _s in nodes}
            self.assertEqual(captions.get("01-system-map"), new)
            self.assertNotIn(old, [c for _n, c, _s in nodes], "the old caption is still on a figure")

    def test_moving_the_body_s_link_moves_the_figure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            before = dict(body_figure_links((studio / REVIEW_REL).read_text(encoding="utf-8")))
            self.assertEqual(before["12-two-pipeline-dag"], 11, "the fixture's starting point moved")
            move_body_link(studio, "12-two-pipeline-dag.svg", after="01-system-map.svg")
            links = body_figure_links((studio / REVIEW_REL).read_text(encoding="utf-8"))
            self.assertEqual(dict(links)["12-two-pipeline-dag"], 2, "the edit did not move the link")
            nodes = review_figure_nodes(render_review(studio), studio / REVIEW_SVG_REL)
            self.assertEqual({n: s for n, _c, s in nodes}.get("12-two-pipeline-dag"), 2)
            self.assertEqual([(n, s) for n, _c, s in nodes], links, "the page does not follow the body's order")

    def test_a_caption_containing_a_pipe_is_read_whole(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            new = "Nine subsystems | three layers | one CI lane outside them"
            set_appendix_caption(studio, "01-system-map.svg", new)
            self.assertEqual(review_caption(studio, "01-system-map.svg"), new, "the fixture edit did not take")
            nodes = review_figure_nodes(render_review(studio), studio / REVIEW_SVG_REL)
            self.assertEqual({n: c for n, c, _s in nodes}.get("01-system-map"), new)

    def test_check_stale_sees_a_caption_edit_and_a_moved_link(self) -> None:
        """AC5's (a), (b) and (c) in a fixture: FRESH, an edit goes STALE, a re-render is FRESH."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            page = str(studio / REVIEW_PAGE)

            def check() -> subprocess.CompletedProcess:
                return run_review(studio, "--output", page, "--check-stale")

            render_review(studio)
            first = check()
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            self.assertIn("FRESH", first.stdout)
            set_appendix_caption(studio, "01-system-map.svg", "A caption the page has not seen.")
            second = check()
            self.assertNotEqual(second.returncode, 0, "a caption edit must make the page stale")
            self.assertIn("STALE", second.stdout)
            render_review(studio)
            third = check()
            self.assertEqual(third.returncode, 0, third.stdout + third.stderr)
            move_body_link(studio, "17-genesis-arrival.svg", after="01-system-map.svg")
            fourth = check()
            self.assertNotEqual(fourth.returncode, 0, "a moved link must make the page stale")
            self.assertIn("STALE", fourth.stdout)

    def test_check_stale_sees_a_page_this_tool_would_not_write(self) -> None:
        """The fingerprint covers the inputs, not the tool. A tool change with no
        re-render, or a hand edit, left the page FRESH: measured 2026-10-07 (task
        f015e6b3378f), when a changed stylesheet read FRESH against the old page.
        One byte outside the fingerprint block stands in for both."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            page_path = studio / REVIEW_PAGE

            def check() -> subprocess.CompletedProcess:
                return run_review(studio, "--output", str(page_path), "--check-stale")

            rendered = render_review(studio)
            first = check()
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            self.assertEqual(rendered.count("</footer>"), 1, "the fixture's page has no single footer to edit")
            page_path.write_text(rendered.replace("</footer>", " </footer>"), encoding="utf-8")
            second = check()
            self.assertNotEqual(second.returncode, 0, "a page the tool would not write must read stale")
            self.assertIn("STALE", second.stdout)
            self.assertNotIn("inputs moved", second.stdout, "no input moved; the message must not say one did")
            render_review(studio)
            third = check()
            self.assertEqual(third.returncode, 0, third.stdout + third.stderr)


class TheReviewRefusesWhatItCannotRenderWhole(unittest.TestCase):
    """Implementation Contract item 9 and the one-source rule's failure side: a
    Review that is not at the stable path, a linked figure with no caption, a
    caption whose figure has no place, a linked figure with no file. Each is
    refused by name, and no page is written. The defect: a page that quietly
    drops a figure or prints it with an empty caption."""

    def _assert_refused(self, studio: Path, *names: str) -> None:
        for args in ((), ("--check-stale",)):
            with self.subTest(mode=args or "render"):
                result = run_review(studio, "--output", str(studio / REVIEW_PAGE), *args)
                self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                for name in names:
                    self.assertIn(name, result.stderr, f"the refusal does not name {name}")
                self.assertFalse((studio / REVIEW_PAGE).exists(), "a refused render must write no page")

    def test_a_missing_review_is_an_error_that_names_the_stable_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            self._assert_refused(review_studio(Path(tmp_str), with_review=False), REVIEW_REL.as_posix())

    def test_a_linked_figure_with_no_appendix_a_row_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            drop_review_line(
                studio, lambda line: line.startswith("| `svg/17-genesis-arrival.svg` |"), "Appendix A row for 17"
            )
            self._assert_refused(studio, "17-genesis-arrival")

    def test_an_appendix_a_row_the_body_never_links_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            drop_review_line(studio, _diagram_line("17-genesis-arrival.svg"), "body link to 17")
            self._assert_refused(studio, "17-genesis-arrival")

    def test_a_linked_figure_whose_file_is_missing_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            (studio / REVIEW_SVG_REL / "17-genesis-arrival.svg").unlink()
            self._assert_refused(studio, "17-genesis-arrival")


class TheReviewParsesALineThatOpensNoBlock(unittest.TestCase):
    """v6's own text wraps a code span onto a line that begins with `|` (section 10,
    "`ls ... | wc -l`"). The renderer's paragraph pass stopped at any line beginning
    with `|`, and its table pass opened no table there, so that line was never
    consumed and the render of v6 never ended. A `|` line opens a block only when a
    table's separator row follows it; otherwise it is the text it continues."""

    def test_a_wrapped_line_beginning_with_a_pipe_stays_in_its_paragraph_and_its_list_item(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            lines = _review_lines(studio)
            at = _the_one_line(lines, _diagram_line("01-system-map.svg"), "body link to 01")
            lines[at:at] = [
                "Count them (`ls svg/*.svg",
                "| wc -l`) before you trust a total.",
                "",
                "- Or count the rows (`grep -c svg/ index.md",
                "  | sort -u`) by hand.",
                "",
            ]
            (studio / REVIEW_REL).write_text("\n".join(lines), encoding="utf-8")
            page = render_review(studio)  # run_review's timeout turns a hang into an error
            self.assertIn("<p>Count them (<code>ls svg/*.svg | wc -l</code>) before you trust a total.</p>", page)
            self.assertIn("<li>Or count the rows (<code>grep -c svg/ index.md | sort -u</code>) by hand.</li>", page)


class TheReviewPagePrintsItsTitleOnceAndFitsAPhone(unittest.TestCase):
    """Task f015e6b3378f, measured in a browser at 390 px on 2026-10-07. The
    document's own `# title` line, first in the body, showed as a literal paragraph
    under the page's <h1>, in v5's page too. The page was 558 px wider than the
    screen, because 37 inline code spans could not wrap. Four screens of contents
    came before the title. A unit test cannot lay a page out: the two layout cases
    read the stylesheet the page carries, and the measurement is on the task."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        cls.studio = review_studio(Path(cls._tmp.name))
        cls.page = render_review(cls.studio)
        style = re.search(r"<style>(.*?)</style>", cls.page, re.DOTALL)
        cls.css = style.group(1) if style else ""

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def test_the_document_s_own_title_line_is_not_printed_as_text(self) -> None:
        body = (self.studio / REVIEW_REL).read_text(encoding="utf-8").split("\n---\n", 1)[1]
        first = next(line for line in body.splitlines() if line.strip())
        self.assertTrue(first.startswith("# "), "the fixture's Review no longer opens with a level-1 title line")
        self.assertNotIn(f"<p>{html.escape(first)}</p>", self.page)
        self.assertNotIn("<p># ", self.page)
        self.assertEqual(len(re.findall(r"<h1\b", self.page)), 1, "the page must carry exactly one <h1>")

    def test_a_level_one_line_later_in_the_body_is_still_shown(self) -> None:
        """Only the title line, first in the body, repeats the page's <h1>. Any
        other text is the document's and is never dropped silently."""
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = review_studio(Path(tmp_str))
            lines = _review_lines(studio)
            at = _the_one_line(lines, _diagram_line("01-system-map.svg"), "body link to 01")
            lines[at:at] = ["# A later line that is not the title", ""]
            (studio / REVIEW_REL).write_text("\n".join(lines), encoding="utf-8")
            self.assertIn("<p># A later line that is not the title</p>", render_review(studio))

    def test_inline_code_may_wrap_and_a_code_block_may_not(self) -> None:
        self.assertRegex(self.css, r"(?m)^code\{[^}]*overflow-wrap:anywhere[^}]*\}")
        self.assertRegex(self.css, r"(?m)^pre code\{[^}]*overflow-wrap:normal[^}]*\}")

    def test_on_a_narrow_screen_the_contents_are_capped_and_top_level_only(self) -> None:
        narrow = re.search(r"@media\(max-width:1080px\)\{(.*?\})\}", self.css, re.DOTALL)
        self.assertIsNotNone(narrow, "the page carries no narrow-screen rules")
        self.assertRegex(narrow.group(1), r"nav\{[^}]*max-height:44vh[^}]*\}")
        self.assertIn("nav a.l3{display:none}", narrow.group(1))
        self.assertRegex(self.css, r"(?m)^nav\{[^}]*overflow-y:auto", "a capped list must scroll inside its box")


class TheMapReadsACaptionWhole(unittest.TestCase):
    """f01513370a02 Implementation Contract item 4: the Map renderer split an
    Appendix A row at every `|`, so a caption holding one reached the Map cut."""

    def test_a_caption_containing_a_pipe_reaches_the_map_whole(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_str:
            studio = make_studio(Path(tmp_str), with_derived=True)
            new = "Nine subsystems | three layers | one CI lane outside them"
            set_appendix_caption(studio, "01-system-map.svg", new)
            self.assertEqual(review_caption(studio, "01-system-map.svg"), new, "the fixture edit did not take")
            section = section_of(render_of(studio), "figures")
            self.assertIsNotNone(section, "no map-figures section")
            captions = map_figure_captions(section)
            self.assertIn("01-system-map.svg", captions)
            self.assertTrue(
                captions["01-system-map.svg"].startswith(new + " · "),
                f"the Map's caption is not the whole cell: {captions['01-system-map.svg']!r}",
            )


if __name__ == "__main__":
    unittest.main()
