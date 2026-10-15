#!/usr/bin/env python3
"""Render the Architecture Review to a single self-contained HTML page.

WHY THIS EXISTS AS A TOOL AND NOT A HAND-WRITTEN FILE
    The v4 review's HTML was hand-authored. Nothing regenerated it, so it could
    not drift-check against its own markdown, and the two could disagree
    silently -- one fact, two readers, which is the studio's dominant defect
    family. v5's HTML is generated from the markdown, inlines its diagrams, and
    carries a fingerprint over every input so `--check-stale` fails loud.

WHAT IT DOES
    Markdown -> one HTML file: a sticky table of contents built from the
    headings, the SVG diagrams inlined where the body links them (no external
    files, so the page travels as a single artifact), and the document's own
    measurement stamp carried onto the page.

    The markdown remains canonical. This is a rendering, and it says so.

ONE SOURCE FOR EACH FIGURE'S CAPTION AND PLACE (v6, dev-spec f01513370a02)
    The Review lives at docs/architecture-review/, a path with no edition number
    that every edition keeps. The tool keeps no table of captions and none of
    placements. A figure's caption is its row in the document's Appendix A, read
    whole even when it holds a `|`. A figure sits directly after the block that
    first links it (a markdown link to svg/<file>.svg). Until v6 the tool held
    both as tables keyed to v5: a second reader of each, Family A of the Review's
    own failure record. A document the tool cannot render whole (a linked figure
    with no caption or no file, a caption with no link) is refused by name, and
    a Review missing at the stable path is an error naming it, never an empty page
    and never a fall-back to an older edition's folder.

USAGE
    python3 vault/tools/tropo-render-architecture-review.py
    python3 vault/tools/tropo-render-architecture-review.py --check-stale

THE PAGE ON A PHONE, AND WHAT --check-stale COMPARES (2026-10-07, task f015e6b3378f)
    Measured in a browser at 390 px: the page was 558 px wider than the screen
    (inline code could not wrap), four screens of contents came before the
    title, and the document's own `# title` line showed as text under the <h1>.
    Inline code now wraps, the contents are capped and top-level only on a
    narrow screen, and the title line is printed once. --check-stale used to
    compare the inputs' fingerprint alone, so a change to this tool with no
    re-render read FRESH. It now also compares the page with what the tool
    writes from the same inputs.

Written by orpheus-o39, 2026-09-08. Sibling of tropo-render-systems-explorer.py
and tropo-render-studio-map.py, whose fingerprint contract it follows. Captions
and placement moved into the document by the argus-a210 builder, 2026-10-06.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import subprocess
import sys
from pathlib import Path

#: The stable path (f01513370a02): no edition number, kept across editions. The next
#: edition replaces these files in place; nothing here moves.
SRC = "docs/architecture-review/tropo-l1-architecture-review.md"
SVG_DIR = "docs/architecture-review/svg"
OUT = "docs/architecture-review/tropo-l1-architecture-review.html"
MARKER = "<!-- fingerprints:"

#: A figure link as the page renders it: an anchor whose href is svg/<file>.svg
#: beside the Review. Read from the rendered block, so a link inside a code span
#: or a code fence (which renders no anchor) places nothing.
FIGURE_HREF = re.compile(r'<a href="svg/([0-9]{2}-[a-z0-9-]+\.svg)">')
#: The figure an Appendix A row is about: its first cell names svg/<file>.svg.
APPENDIX_FIGURE = re.compile(r"svg/([0-9]{2}-[a-z0-9-]+\.svg)")


class ReviewInputError(Exception):
    """The document cannot be rendered whole. Refused by name, never rendered
    around: a page that drops a figure, or prints one with no caption, is the
    defect this tool exists to prevent."""


def appendix_captions(body: str) -> dict[str, str]:
    """{figure file: caption} from Appendix A's table, the rows whose first cell
    names svg/<file>.svg. The caption is the rest of the row, read whole: a `|`
    inside it is caption text, never a column break (f01513370a02, item 3)."""
    caps: dict[str, str] = {}
    inside = False
    for line in body.splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().startswith("Appendix A")
            continue
        stripped = line.strip()
        if not inside or not stripped.startswith("|"):
            continue
        first, sep, rest = stripped[1:].partition("|")
        m = APPENDIX_FIGURE.search(first)
        if not sep or not m:
            continue  # the header row, the separator row, or a row about no figure
        caption = rest.strip()
        if caption.endswith("|"):
            caption = caption[:-1].rstrip()  # the row's closing pipe, not the caption's
        name = m.group(1)
        if name in caps:
            raise ReviewInputError(f"Appendix A has two rows for svg/{name}")
        if not caption:
            raise ReviewInputError(f"Appendix A gives svg/{name} an empty caption")
        caps[name] = caption
    return caps


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def repo_root(start: Path) -> Path:
    cur = start.resolve()
    for c in [cur, *cur.parents]:
        if (c / ".tropo").is_dir() and (c / "vault").is_dir():
            return c
    return cur


def git_head(root: Path) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def split_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    fm_raw, body = text[3:end], text[end + 4:]
    fm = {}
    for line in fm_raw.splitlines():
        m = re.match(r"^([a-z_]+):\s*(.*)$", line.strip())
        if m:
            fm[m.group(1)] = m.group(2).strip().strip("'\"")
    return fm, body


# ------------------------------------------------------------ markdown

def inline(text: str) -> str:
    """Inline markdown -> HTML. Code spans are protected first so their
    contents are never interpreted as emphasis or links."""
    spans: list[str] = []

    def stash(m):
        spans.append(html.escape(m.group(1)))
        return f"\x00{len(spans) - 1}\x00"

    text = re.sub(r"`([^`]+)`", stash, text)
    text = html.escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![\w*])\*([^*\n]+?)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)",
                  lambda m: f'<a href="{html.escape(m.group(2), quote=True)}">{m.group(1)}</a>', text)
    text = re.sub(r"\x00(\d+)\x00", lambda m: f"<code>{spans[int(m.group(1))]}</code>", text)
    return text


def render_blocks(body: str) -> tuple[list[str], list[tuple[int, str, str]]]:
    """Returns (blocks, toc): blocks is one html string per top-level element (a
    table is one block, header to closing tag), joined with newlines they are the
    page body; toc is [(level, anchor, title)]."""
    out: list[str] = []
    table: list[str] = []
    toc: list[tuple[int, str, str]] = []
    lines = body.splitlines()
    i = 0
    in_table = False
    title_seen = False
    seen: dict[str, int] = {}

    def anchor(title: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60] or "section"
        seen[base] = seen.get(base, 0) + 1
        return base if seen[base] == 1 else f"{base}-{seen[base]}"

    def close_table():
        nonlocal in_table
        if in_table:
            table.append("</tbody></table></div>")
            out.append("\n".join(table))
            table.clear()
            in_table = False

    def opens_block(k: int) -> bool:
        """Whether lines[k] begins a block of its own, ending the paragraph or list
        item above it. A line beginning with `|` does only when a table's separator
        row follows it; otherwise it is text the line above wraps onto (v6 wraps a
        code span that way: "`ls ...` / `| wc -l`")."""
        s = lines[k].strip()
        if s.startswith("|"):
            return k + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[k + 1].strip()) is not None
        return re.match(r"^(#{2,4}\s|[-*]\s|\d+\.\s|>|```|---$)", s) is not None

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            close_table()
            i += 1
            continue

        if not title_seen:
            title_seen = True
            if re.match(r"^#\s+\S", stripped):
                # The document's own title line, first in the body. The page prints
                # the frontmatter title as its <h1> (build). Until 2026-10-07 this
                # line matched no branch below but the paragraph, so every page
                # showed a literal "# Tropo L1 Architecture Review ..." under its
                # title, v5's included.
                i += 1
                continue

        if stripped.startswith("```"):
            close_table()
            i += 1
            buf = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                buf.append(html.escape(lines[i]))
                i += 1
            i += 1
            out.append("<pre><code>" + "\n".join(buf) + "</code></pre>")
            continue

        m = re.match(r"^(#{2,4})\s+(.*)$", stripped)
        if m:
            close_table()
            level = len(m.group(1))
            title = m.group(2).strip()
            a = anchor(title)
            toc.append((level, a, title))
            out.append(f'<h{level} id="{a}">{inline(title)}</h{level}>')
            i += 1
            continue

        if stripped == "---":
            close_table()
            out.append("<hr>")
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            close_table()
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            table.append('<div class="tablewrap"><table><thead><tr>'
                         + "".join(f"<th>{inline(h)}</th>" for h in headers)
                         + "</tr></thead><tbody>")
            in_table = True
            i += 2
            continue

        if in_table and stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            table.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells) + "</tr>")
            i += 1
            continue
        close_table()

        # Lists. A list item may wrap over several source lines: any following
        # line that is not blank and does not itself begin a block belongs to
        # the item above it. Getting this wrong splits a bullet mid-sentence and
        # leaves its ** markers unrendered -- which is exactly what the first
        # cut of this renderer did to the failure record.
        def collect_items(marker: str) -> list[str]:
            nonlocal i
            items: list[str] = []
            while i < len(lines):
                s = lines[i].strip()
                if re.match(marker, s):
                    items.append(re.sub(marker, "", s))
                    i += 1
                    while i < len(lines):
                        nxt = lines[i].strip()
                        if not nxt or opens_block(i):
                            break
                        items[-1] += " " + nxt
                        i += 1
                    continue
                break
            return [inline(x) for x in items]

        if re.match(r"^[-*]\s+", stripped):
            items = collect_items(r"^[-*]\s+")
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            continue

        if re.match(r"^\d+\.\s+", stripped):
            items = collect_items(r"^\d+\.\s+")
            out.append("<ol>" + "".join(f"<li>{x}</li>" for x in items) + "</ol>")
            continue

        if stripped.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            out.append("<blockquote>" + inline(" ".join(buf)) + "</blockquote>")
            continue

        # A paragraph. The line that reached here opens no block (every pass above
        # had its turn), so it is consumed whatever it begins with. Before v6 a line
        # beginning with `|` that opened no table stopped this pass with nothing
        # consumed, and the render never ended.
        buf = [stripped]
        i += 1
        while i < len(lines) and lines[i].strip() and not opens_block(i):
            buf.append(lines[i].strip())
            i += 1
        out.append("<p>" + inline(" ".join(buf)) + "</p>")

    close_table()
    return out, toc


def linked_figures(blocks: list[str]) -> list[str]:
    """Every figure the body links, in the order it is first linked."""
    order: list[str] = []
    for block in blocks:
        for name in FIGURE_HREF.findall(block):
            if name not in order:
                order.append(name)
    return order


def place_figures(blocks: list[str], captions: dict[str, str], svg_dir: Path) -> tuple[str, list[str]]:
    """The page body with each figure inlined directly after the block that first
    links it, captioned with its Appendix A row. Every problem is named at once;
    nothing is rendered around."""
    order = linked_figures(blocks)
    problems = []
    for name in order:
        if name not in captions:
            problems.append(f"the body links svg/{name} but Appendix A has no row for it")
        if not (svg_dir / name).is_file():
            problems.append(f"the body links svg/{name} but {SVG_DIR}/{name} does not exist")
    for name in captions:
        if name not in order:
            problems.append(f"Appendix A captions svg/{name} but the body never links it, so it has no place")
    if problems:
        raise ReviewInputError("; ".join(problems))

    out: list[str] = []
    placed: list[str] = []
    for block in blocks:
        out.append(block)
        for name in FIGURE_HREF.findall(block):
            if name in placed:
                continue
            svg = (svg_dir / name).read_text(encoding="utf-8")
            svg = re.sub(r"<\?xml[^>]*\?>", "", svg).strip()
            svg = re.sub(r"<svg ", '<svg class="diagram" ', svg, count=1)
            out.append(f'<figure>{svg}<figcaption>{html.escape(captions[name])}</figcaption></figure>')
            placed.append(name)
    return "\n".join(out), placed


CSS = """
:root{--paper:#fff;--ink:#1a2332;--body:#2c3742;--muted:#5a6a7a;--line:#c5d0da;
--soft:#eef2f6;--navy:#2c4a6e;--steel:#3a6b8a;--amber:#b08a4a;--green:#4a8a6b;--red:#9c2b2b}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--body);
font:16px/1.68 -apple-system,"Segoe UI",Helvetica,Arial,sans-serif}
.layout{display:flex;align-items:flex-start;max-width:1500px;margin:0 auto}
nav{position:sticky;top:0;flex:0 0 292px;max-height:100vh;overflow-y:auto;
padding:34px 20px 60px 30px;border-right:1px solid var(--line);font-size:13.5px}
nav .navhead{font-weight:700;color:var(--ink);font-size:12px;letter-spacing:.1em;
text-transform:uppercase;margin:0 0 12px}
nav a{display:block;color:var(--muted);text-decoration:none;padding:3px 0;line-height:1.4}
nav a:hover{color:var(--navy)}
nav a.l3{padding-left:14px;font-size:12.5px}
main{flex:1 1 auto;min-width:0;padding:44px 52px 120px;max-width:1000px}
h1{font-size:34px;line-height:1.2;color:var(--ink);margin:0 0 8px;letter-spacing:-.02em}
h2{font-size:23px;color:var(--ink);margin:52px 0 14px;padding-top:20px;
border-top:2px solid var(--navy);letter-spacing:-.01em}
h3{font-size:17px;color:var(--navy);margin:30px 0 8px}
h4{font-size:15px;color:var(--ink);margin:22px 0 6px}
p{margin:0 0 14px;max-width:76ch}
ul,ol{max-width:76ch;margin:0 0 14px;padding-left:22px}
li{margin:0 0 6px}
a{color:var(--steel)}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.875em;
background:var(--soft);padding:1px 5px;border-radius:3px;color:var(--ink);overflow-wrap:anywhere}
pre{background:var(--soft);border:1px solid var(--line);border-radius:6px;
padding:14px 16px;overflow-x:auto;max-width:76ch}
pre code{background:none;padding:0;font-size:13px;line-height:1.5;overflow-wrap:normal}
blockquote{margin:0 0 16px;padding:12px 18px;border-left:4px solid var(--navy);
background:var(--soft);max-width:76ch}
blockquote p{margin:0}
.tablewrap{overflow-x:auto;margin:0 0 18px;border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{padding:8px 12px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
thead th{background:var(--soft);color:var(--ink);font-size:12px;letter-spacing:.05em;
text-transform:uppercase;white-space:nowrap}
tbody tr:last-child td{border-bottom:none}
hr{border:none;border-top:1px solid var(--line);margin:26px 0}
figure{margin:22px 0 26px;max-width:100%}
svg.diagram{width:100%;height:auto;display:block;border:1px solid var(--line);
border-radius:6px;background:#fff}
figcaption{color:var(--muted);font-size:13px;margin-top:8px;font-style:italic}
.docmeta{background:var(--soft);border:1px solid var(--line);border-left:4px solid var(--navy);
border-radius:6px;padding:16px 20px;margin:0 0 30px;font-size:14px}
.docmeta b{color:var(--ink)}
.kicker{color:var(--muted);font-size:13px;letter-spacing:.12em;text-transform:uppercase;
font-weight:700;margin:0 0 10px}
footer{margin-top:60px;padding-top:20px;border-top:1px solid var(--line);
color:var(--muted);font-size:13px}
@media(max-width:1080px){.layout{display:block}nav{position:static;max-height:44vh;
border-right:none;border-bottom:1px solid var(--line);flex:none;padding:24px 30px}
nav a.l3{display:none}main{padding:30px 30px 90px}}
@media print{nav{display:none}main{max-width:none;padding:0}h2{page-break-after:avoid}
figure{page-break-inside:avoid}}
"""


def measured_html(fm: dict) -> str:
    """The page's measurement and lineage line, read from the document's own
    frontmatter. Until v6 part of it was written here for v5 ("Supersedes the v4
    review"), and a v6 page would have printed that and a commit of "unknown"."""
    esc = html.escape
    on = fm.get("measured_on", "")
    tag, box = fm.get("measured_at_box_tag", ""), fm.get("measured_at_box_commit", "")
    crew = fm.get("measured_at_crew_commit", "")
    commit, ver = fm.get("measured_at_commit", ""), fm.get("system_version", "")
    out = ""
    if tag or box:
        out = "<b>Measured</b> in the public box"
        out += f" at <code>{esc(tag)}</code>" if tag else ""
        out += f" (commit <code>{esc(box[:9])}</code>)" if box else ""
        out += f" on {esc(on)}" if on else ""
        out += f"; crew Studio facts at commit <code>{esc(crew[:9])}</code>" if crew else ""
        out += ". "
    elif commit:
        out = (f"<b>Measured</b> against the tree at commit <code>{esc(commit)}</code>"
               f"{' on ' + esc(on) if on else ''}{', studio v' + esc(ver) if ver else ''}. ")
    if fm.get("supersedes"):
        out += f"<b>Supersedes</b> record <code>{esc(fm['supersedes'])}</code>, the previous edition. "
    return out


def build(root: Path) -> tuple[str, dict, dict]:
    src = root / SRC
    raw = src.read_text(encoding="utf-8")
    fm, body = split_frontmatter(raw)
    blocks, toc = render_blocks(body)
    body_html, used = place_figures(blocks, appendix_captions(body), root / SVG_DIR)

    title = fm.get("title", "Tropo L1 Architecture Review")

    nav = ['<nav><p class="navhead">Contents</p>']
    for level, a, t in toc:
        if level > 3:
            continue
        cls = "" if level == 2 else ' class="l3"'
        nav.append(f'<a href="#{a}"{cls}>{html.escape(t)}</a>')
    nav.append("</nav>")

    head = (
        f'<p class="kicker">Tropo · Architecture Review</p>'
        f"<h1>{html.escape(title)}</h1>"
        f'<div class="docmeta">'
        f"{measured_html(fm)}"
        f"This page is a rendering; the canonical document is the markdown at "
        f"<code>{SRC}</code>, and this file is regenerated from it "
        f"(<code>tropo-render-architecture-review.py</code>, <code>--check-stale</code> gated)."
        f"</div>"
    )

    page = (
        "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{html.escape(title)}</title>\n<style>{CSS}</style>\n{{STAMP}}\n</head>\n"
        f'<body>\n<div class="layout">\n{"".join(nav)}\n<main>\n{head}\n{body_html}\n'
        f"<footer>Generated from <code>{SRC}</code> by "
        f"<code>vault/tools/tropo-render-architecture-review.py</code>. "
        f"Diagrams inlined: {len(used)}.</footer>\n</main>\n</div>\n</body>\n</html>\n"
    )

    # The source hash covers every caption and every placement (both live in the
    # document); each figure the page inlines adds its own file.
    fp = {"source": sha(raw)}
    for name in used:
        fp[f"svg:{name}"] = sha((root / SVG_DIR / name).read_text(encoding="utf-8"))
    fp["composite"] = sha(json.dumps(fp, sort_keys=True))
    return page, fp, {"sections": len([t for t in toc if t[0] == 2]), "diagrams": len(used)}


def stamped(page: str, fp: dict) -> str:
    """The page as written to disk: the build with its fingerprint block in place."""
    return page.replace("{STAMP}", f"{MARKER} {json.dumps(fp, sort_keys=True)} -->")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Render the Architecture Review to HTML.")
    ap.add_argument("--output", default=None)
    ap.add_argument("--check-stale", action="store_true")
    args = ap.parse_args(argv)

    root = repo_root(Path.cwd())
    if not (root / SRC).is_file():
        # Never a fall-back to an older edition's folder (f01513370a02, item 9).
        print(f"REFUSING: the Review is not at {SRC} (looked under {root}) — nothing to render.",
              file=sys.stderr)
        return 2

    out = Path(args.output) if args.output else root / OUT
    try:
        page, fp, stats = build(root)
    except ReviewInputError as exc:
        print(f"REFUSING: {SRC} cannot be rendered whole: {exc}.", file=sys.stderr)
        return 2

    if args.check_stale:
        if not out.is_file():
            print(f"STALE: {out} has not been rendered yet.")
            return 1
        text = out.read_text(encoding="utf-8", errors="replace")
        m = re.search(re.escape(MARKER) + r"\s*(\{.*?\})\s*-->", text, re.S)
        if not m:
            print(f"STALE: {out} carries no fingerprint block.")
            return 1
        try:
            was = json.loads(m.group(1))
        except json.JSONDecodeError:
            print(f"STALE: {out}'s fingerprint block does not parse.")
            return 1
        if was.get("composite") != fp["composite"]:
            moved = [k for k, v in fp.items() if k != "composite" and was.get(k) != v]
            print(f"STALE: inputs moved: {', '.join(moved) or 'unknown'}. Re-render.")
            return 1
        # The fingerprint covers the inputs, not this tool. A change to the tool
        # with no re-render left the page reading FRESH while differing from what
        # the tool writes (measured 2026-10-07, task f015e6b3378f). The render is
        # deterministic, so compare the bytes.
        if text != stamped(page, fp):
            print(f"STALE: {out} is not what this tool renders from the same inputs "
                  "(the tool changed, or the page was edited by hand). Re-render.")
            return 1
        print(f"FRESH: {out} matches its inputs (composite {fp['composite'][:12]}).")
        return 0

    doc = stamped(page, fp)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    print(f"rendered {out} — {stats['sections']} sections, {stats['diagrams']} diagrams inlined, "
          f"{len(doc):,} bytes, composite {fp['composite'][:12]}")
    return 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(lambda: main(sys.argv[1:]), __file__)
    else:
        raise SystemExit(main(sys.argv[1:]))
