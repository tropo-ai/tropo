#!/usr/bin/env python3
"""Acceptance checks for dev-spec f01513370a02: Architecture Review v6 at its stable path.

    python3 vault/tools/tests/check_review_v6_landing_f01513370a02.py AC1 [AC2 ...]
    python3 vault/tools/tests/check_review_v6_landing_f01513370a02.py all
    python3 vault/tools/tests/check_review_v6_landing_f01513370a02.py AC10 --box <unzipped candidate box>
    python3 vault/tools/tests/check_review_v6_landing_f01513370a02.py AC11 --box <upgraded Studio> [--kept-ok]
    python3 vault/tools/tests/check_review_v6_landing_f01513370a02.py --self-test

Home: vault/tools/tests/, moved there byte for byte by the landing's first commit. Until that
commit it sits under the same name in agents/orpheus/.tropo-capsule/workspace/o44/ and is run from
there. A locked criterion's command does not live in an agent's workspace (Argus, 2026-10-06).

Run from the Studio root of the tree being checked. Each check prints PASS or FAIL with what it
saw; exit 0 only when every named check passes. The checks read files and run the two renderers'
own --check-stale and the four named tests. The checks themselves write nothing in the tree. One of
the four tests does: test_v195_spine_a_render.py re-renders boards/po/studio-map.html in the tree it
runs in (measured 2026-10-06). AC7 puts that page back as it found it and says so.

What a PASS rests on:
  * review_v6_landing_pins_f01513370a02.json beside this file: the sha256 of the approved v6 body
    and of each of its 15 figures, every file of the v5 folder as it stood before the landing, v5's
    frontmatter, and how many tests each of the four test files ran before the landing.
  * --self-test: a passing baseline built in a temporary folder, then one mutation at a time, each
    of which must turn its check from PASS to FAIL, plus the cases that must stay PASS. Run it
    before trusting any PASS.

History. The first version of this file (2026-10-06) claimed that failing on a tree without the
Review proved it was not blind. It did not: a reviewer on a different model ran AC3 on a truncated
v5 with no archived figures and AC7 on four empty test files, and both passed (review 333, recorded
on the dev-spec). The second version pinned bytes and added the self-test; the same reviewer then
showed its page check passing on a page with no figure in it, only the file name and the caption as
text (review 334). The third version read real figure nodes, checked every archive and package
member, kept links inside the box, and told an upgraded Studio's empty folders from leftover files.

Amendment 6c (bounded, on the principal's word). v5 stays at docs/architecture-review-v5/ as frozen
history, as v4 did when v5 replaced it, so AC3 reads the archive in place and AC2 exempts that
folder and the v6 text's own mention of it. A fresh box still must not contain the v5 folder.

AC1 and AC3 ask the box build's ship list, which reads vault/00-index.jsonl, a derived file git
does not carry. In a tree without it the ship list says no record ships: AC1 fails for the wrong
reason and AC3's ship clause passes without looking (found 2026-10-06, by running this file in a
fresh worktree). Both now fail as 'could not run' until the ship list gets two known answers
right, and the failure names the rebuild command. An index that exists but is older than the tree
is not detected: rebuild it before running.

AC5 and AC9 are procedures in the dev-spec: each needs a throwaway worktree. AC11 is a real upgrade
whose result this file judges. AC12 is run by name after the lifecycle cutover lands; from then it
replaces AC8.

Written by orpheus-o44, the author of the spec. A non-author should read this before trusting it.
"""
import hashlib
import html as htmllib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NEW_DIR = 'docs/architecture-review'
NEW_MD = f'{NEW_DIR}/tropo-l1-architecture-review.md'
NEW_HTML = f'{NEW_DIR}/tropo-l1-architecture-review.html'
OLD_DIR = 'docs/architecture-review-v5'
OLD_NAME = 'architecture-review-v5'
OLD_MD = f'{OLD_DIR}/tropo-l1-architecture-review.md'
ARCHIVE_DIR = OLD_DIR   # amendment 6c: v5 stays in place as frozen history, as v4 did when v5 replaced it
MAP_HTML = 'boards/po/studio-map.html'
HUBS = ['1aba710c', '2d083137', '3a207ed3', '76bab75f', '8dd772a0', '952f3aa3', '99ed55fd', 'dbc1cbbf', 'f87e33f0']
SHIP_RECORDS = ['f015b2fd6b4b', 'f015e4074694']
# Two records in docs/ whose answer this landing does not change: the Studio Map ships, and Review v4,
# superseded when v5 landed, does not. A ship list that gets either wrong is not answering for this tree.
SHIP_CONTROLS = (('docs/tropo-studio-map.md', True), ('docs/architecture-review-v4/tropo-l1-architecture-review.md', False))
FIG = re.compile(r'([0-9]{2}-[a-z0-9-]+)\.svg')
LINK = re.compile(r'\]\(([^)#\s]+)(#[^)]*)?\)')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def split(data):
    """(frontmatter bytes, body bytes). The body is every byte after the closing '---' line."""
    m = re.match(rb'^---\n(.*?)\n---\n', data, re.S)
    return (m.group(1), data[m.end():]) if m else (b'', data)


def fm_dict(fm_bytes):
    import yaml
    loaded = yaml.safe_load(fm_bytes.decode('utf-8')) or {}
    return json.loads(json.dumps(loaded, default=str))


def load_pins(path=None):
    return json.loads(Path(path or HERE / 'review_v6_landing_pins_f01513370a02.json').read_text(encoding='utf-8'))


def ship_controls(ships):
    """Problems if the ship list cannot tell a shipped record from an unshipped one (empty = it can).

    Measured 2026-10-06 in a fresh worktree, which has no vault index: the resolver answered 'does
    not ship' for every record it rules by the record's own scope, the Studio Map included. AC1 then
    failed for a reason that was not the landing, and AC3's 'none of it ships' passed without looking."""
    out = []
    for rel, want in SHIP_CONTROLS:
        if bool(ships(rel)) != want:
            out.append(f'the ship list cannot be trusted in this tree: it says {rel} {"does not ship" if want else "ships"}. '
                       'Rebuild the vault index (python3 vault/tools/tropo-rebuild-vault.py) and run again')
    return out


def ship_resolver(root):
    """The box build's own answer to 'does this path ship', never the scope string."""
    sys.path.insert(0, str(Path(root) / 'vault/tools'))
    from lib import ship_verdict
    resolver = ship_verdict.build_resolver(root)
    ships = lambda rel: bool(resolver.resolve(rel).ships)
    problems = ship_controls(ships)
    if problems:
        raise RuntimeError(problems[0])
    return ships


# ---------------------------------------------------------------------------------------------
# Checks. Each returns a list of problems (empty = PASS).
# ---------------------------------------------------------------------------------------------

def ac1(root, pins, ships=None):
    """The approved v6 text is the document at the stable path, byte for byte, with its 15 figures."""
    out, root = [], Path(root)
    doc = root / NEW_MD
    if not doc.is_file():
        return [f'{NEW_MD} does not exist']
    fm_bytes, body = split(doc.read_bytes())
    if not fm_bytes:
        return [f'{NEW_MD} has no frontmatter block']
    fm = fm_dict(fm_bytes)
    uid = str(fm.get('uid', ''))
    if not re.fullmatch(r'[0-9a-f]{12}', uid) or uid == pins['v5_uid']:
        out.append(f'uid is {uid!r}: want a newly minted 12-hex uid, not v5\'s')
    for key, want in (('version', '6'), ('supersedes', pins['v5_uid']), ('verified_against_release', '1.102.0'),
                      ('extraction_scope', 'ship'), ('type', 'kb-article')):
        if str(fm.get(key)) != want:
            out.append(f'{key} is {fm.get(key)!r}, want {want!r}')
    if sha(body) != pins['v6_body_sha256']:
        out.append(f'the bytes below the frontmatter hash to {sha(body)[:16]}, not the approved {pins["v6_body_sha256"][:16]}')
    svg_dir = root / NEW_DIR / 'svg'
    have = {p.name: sha(p.read_bytes()) for p in svg_dir.glob('*.svg')} if svg_dir.is_dir() else {}
    for name, want in sorted(pins['v6_figures'].items()):
        if name not in have:
            out.append(f'missing figure {NEW_DIR}/svg/{name}')
        elif have[name] != want:
            out.append(f'figure {name} is not the approved one')
    for name in sorted(set(have) - set(pins['v6_figures'])):
        out.append(f'figure {name} is not in the approved set')
    if ships is not None:
        unshipped = [rel for rel in [NEW_MD] + [f'{NEW_DIR}/svg/{n}' for n in sorted(pins['v6_figures'])] if not ships(rel)]
        if unshipped:
            out.append(f'the ship list does not ship {len(unshipped)} of the new files, for example {unshipped[0]}')
    return out


def record_path(root, uid):
    files = Path(root) / 'vault/files'
    hits = [p for p in files.iterdir() if p.name == f'{uid}.md' or p.name.endswith(f'-{uid}.md')] if files.is_dir() else []
    return hits[0] if len(hits) == 1 else None


def ac2(root, pins, ships=None):
    """Nothing that acts on the Review still names the v5 path."""
    out, root = [], Path(root)
    places = [root / p for p in ('vault/tools', '.tropo', 'docs', 'vault/templates', '.tropo-studio/registries',
                                 'vault/agents', 'CLAUDE.md', 'README.md')]
    for uid in HUBS + SHIP_RECORDS:
        rec = record_path(root, uid)
        if rec is None:
            out.append(f'record {uid} not found exactly once under vault/files')
        else:
            places.append(rec)
    me = Path(__file__).resolve()
    # Amendment 6c. Two places are history, not readers. The v5 folder is kept where it is. The v6
    # text names the v5 path as a fact about the v1.102.0 box; its bytes are pinned by AC1, so it is
    # exempt, and its rendered page may repeat the path exactly as often as the text does, no more.
    doc = root / NEW_MD
    pinned_mentions = doc.read_text(encoding='utf-8').count(OLD_NAME) if doc.is_file() else 0
    for place in places:
        if not place.exists():
            continue
        files = [place] if place.is_file() else [f for f in place.rglob('*') if f.is_file() and '__pycache__' not in f.parts]
        for f in files:
            if f.resolve() == me:      # this checker names the old path in order to look for it
                continue
            rel = f.relative_to(root).as_posix()
            if rel.startswith(OLD_DIR + '/') or rel == NEW_MD:
                continue
            try:
                n = f.read_text(encoding='utf-8').count(OLD_NAME)
            except (UnicodeDecodeError, OSError):
                continue
            if rel == NEW_HTML and n <= pinned_mentions:
                continue
            if n:
                out.append(f'{rel} names {OLD_NAME} {n} time(s)')
    return out


def ac3(root, pins, ships=None):
    """v5 is kept whole, in place, as history: every pre-landing file, byte for byte, and none of it ships."""
    out, root = [], Path(root)
    arch = root / ARCHIVE_DIR
    if not arch.is_dir():
        return [f'{ARCHIVE_DIR} does not exist']
    md_rel = 'tropo-l1-architecture-review.md'
    for rel, want in sorted(pins['v5_inventory'].items()):
        f = arch / rel
        if not f.is_file():
            out.append(f'missing from the archive: {rel}')
        elif rel != md_rel and sha(f.read_bytes()) != want:
            out.append(f'changed in the archive: {rel}')
    md = arch / md_rel
    if md.is_file():
        fm_bytes, body = split(md.read_bytes())
        if sha(body) != pins['v5_md_body_sha256']:
            out.append('the archived v5 text is not the pre-landing text (its body hash differs)')
        fm, before = fm_dict(fm_bytes), pins['v5_md_frontmatter']
        allowed = set(pins['v5_frontmatter_may_change'])
        for key in sorted(set(before) | set(fm)):
            if key not in allowed and before.get(key) != fm.get(key):
                out.append(f'v5 frontmatter field {key!r} changed: {before.get(key)!r} -> {fm.get(key)!r}')
        new = root / NEW_MD
        v6_uid = str(fm_dict(split(new.read_bytes())[0]).get('uid', '')) if new.is_file() else ''
        if not v6_uid or str(fm.get('superseded_by', '')) != v6_uid:
            out.append(f'superseded_by is {fm.get("superseded_by")!r}, want the v6 uid {v6_uid!r}')
    if ships is not None:
        shipped = [rel for rel in sorted(pins['v5_inventory']) if ships(f'{ARCHIVE_DIR}/{rel}')]
        if shipped:
            out.append(f'the ship list still ships {len(shipped)} archived file(s), for example {shipped[0]}')
    return out


def body_placement(md_text):
    """[(figure, section number or None)] in the order the body first links each figure."""
    out, seen, section = [], set(), None
    for line in md_text.splitlines():
        if line.startswith('## '):
            m = re.match(r'##\s+(\d+)\.', line)
            section = int(m.group(1)) if m else None
        for name in re.findall(r'\]\(svg/([0-9]{2}-[a-z0-9-]+)\.svg\)', line):
            if name not in seen:
                seen.add(name)
                out.append((name, section))
    return out


def appendix_captions(md_text):
    """{figure: caption} from Appendix A's table, tolerant of a '|' inside a caption."""
    caps, inside = {}, False
    for line in md_text.splitlines():
        if line.startswith('## '):
            inside = line.startswith('## Appendix A')
        if inside and line.lstrip().startswith('|'):
            m = re.match(r'\s*\|\s*`?svg/([0-9]{2}-[a-z0-9-]+)\.svg`?\s*\|(.*)\|\s*$', line)
            if m:
                caps[m.group(1)] = m.group(2).strip()
    return caps


def plain(text):
    text = re.sub(r'<[^>]+>', ' ', text)
    text = htmllib.unescape(text).replace('`', '').replace('*', '')
    return re.sub(r'\s+', ' ', text).strip()


def svg_inner(svg_text):
    """The markup inside the root <svg> element, whitespace collapsed: what an inline copy must carry."""
    m = re.search(r'<svg\b[^>]*>(.*)</svg>', svg_text, re.S)
    return re.sub(r'\s+', ' ', m.group(1)).strip() if m else None


def page_figure_nodes(page_html, sources=None):
    """Real figure nodes, in page order: [(figure, its figcaption as plain text, section number or None)].

    A node is a <figure> element holding either an <img> whose src names a figure file, or an inline
    <svg> whose markup is the markup of one of `sources` ({figure: svg file text}). A figure's file
    name or caption appearing in running text is not a figure."""
    by_inner = {svg_inner(text): name for name, text in (sources or {}).items() if svg_inner(text)}
    headings = [(m.start(), plain(m.group(1))) for m in re.finditer(r'<h2\b[^>]*>(.*?)</h2>', page_html, re.S)]
    nodes = []
    for m in re.finditer(r'<figure\b[^>]*>(.*?)</figure>', page_html, re.S):
        block, name = m.group(1), None
        img = re.search(r'<img\b[^>]*\bsrc="([^"]+)"', block)
        if img:
            f = FIG.fullmatch(img.group(1).rsplit('/', 1)[-1])
            name = f.group(1) if f else None
        else:
            inner = svg_inner(block)
            name = by_inner.get(inner) if inner else None
        if name is None:
            continue
        cap = re.search(r'<figcaption\b[^>]*>(.*?)</figcaption>', block, re.S)
        above = [text for pos, text in headings if pos < m.start()]
        num = re.match(r'(\d+)\.', above[-1]) if above else None
        nodes.append((name, plain(cap.group(1)) if cap else '', int(num.group(1)) if num else None))
    return nodes


def rendered_agrees(md_text, page_html, figures=None, placed=True, sources=None):
    """A page carries real figure nodes for the wanted figures, each with Appendix A's caption in its
    own figcaption; and, when `placed`, in the body's order and under the body's sections."""
    out = []
    placement = body_placement(md_text)
    want = [n for n, _ in placement] if figures is None else list(figures)
    nodes = [n for n in page_figure_nodes(page_html, sources) if n[0] in want]
    got = [n[0] for n in nodes]
    if placed and got != want:
        out.append(f'figure nodes on the page, in order, are {got}; the body links {want}')
    if not placed and sorted(got) != sorted(want):
        out.append(f'figure nodes on the page are {sorted(got)}, want {sorted(want)}')
    caps, section_of = appendix_captions(md_text), dict(placement)
    for name in want:
        if name not in caps:
            out.append(f'Appendix A has no caption row for {name}')
    for name, caption, section in nodes:
        if name in caps and plain(caps[name]) not in caption:
            out.append(f'the figcaption beside {name} is not Appendix A\'s caption for it')
        if placed and section != section_of.get(name):
            out.append(f'{name} sits under section {section} on the page; the body links it in section {section_of.get(name)}')
    return out


def run(root, cmd, cwd=None, env=None):
    r = subprocess.run(cmd, cwd=cwd or root, capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


def tail(text, n=6):
    return ' / '.join(l.strip()[:150] for l in text.strip().splitlines()[-n:])


def ac4(root, pins, ships=None):
    """The Review renderer renders v6: 15 real figures in the body's order and sections, each with Appendix A's caption."""
    out, root = [], Path(root)
    src = (root / 'vault/tools/tropo-render-architecture-review.py').read_text(encoding='utf-8')
    if NEW_MD not in src:
        out.append(f'the renderer does not name {NEW_MD}')
    code, text = run(root, [sys.executable, 'vault/tools/tropo-render-architecture-review.py', '--check-stale'])
    if code != 0:
        out.append(f'--check-stale exited {code}: {tail(text)}')
    page, doc = root / NEW_HTML, root / NEW_MD
    if not page.is_file() or not doc.is_file():
        out.append(f'{NEW_HTML} or {NEW_MD} does not exist')
        return out
    md_text = doc.read_text(encoding='utf-8')
    if len(body_placement(md_text)) != 15:
        out.append(f'the body links {len(body_placement(md_text))} figures, want 15')
    sources = {p.stem: p.read_text(encoding='utf-8') for p in (root / NEW_DIR / 'svg').glob('*.svg')}
    return out + rendered_agrees(md_text, page.read_text(encoding='utf-8'), sources=sources)


def ac6(root, pins, ships=None):
    """The Studio Map renderer reads the Review at the stable path and shows its four figures with Appendix A's captions."""
    out, root = [], Path(root)
    src = (root / 'vault/tools/tropo-render-studio-map.py').read_text(encoding='utf-8')
    if OLD_NAME in src:
        out.append('the Map renderer still names the v5 path')
    code, text = run(root, [sys.executable, 'vault/tools/tropo-render-studio-map.py', '--check-stale'])
    if code != 0:
        out.append(f'--check-stale exited {code}: {tail(text)}')
    page, doc = root / MAP_HTML, root / NEW_MD
    if not page.is_file() or not doc.is_file():
        out.append(f'{MAP_HTML} or {NEW_MD} does not exist')
        return out
    sources = {p.stem: p.read_text(encoding='utf-8') for p in (root / NEW_DIR / 'svg').glob('*.svg')}
    return out + rendered_agrees(doc.read_text(encoding='utf-8'), page.read_text(encoding='utf-8'),
                                 figures=pins['map_figures'], placed=False, sources=sources)


def judge_test_output(name, code, text, baseline):
    """One unittest run: it must have run at least the pre-landing number of tests, all passing, none skipped."""
    out = []
    ran = re.findall(r'^Ran (\d+) tests? in', text, re.M)
    if code != 0:
        out.append(f'{name} exited {code}: {tail(text)}')
    if not ran:
        out.append(f'{name} printed no "Ran N tests" line: nothing proves a test ran')
        return out
    n = int(ran[-1])
    if n < baseline:
        out.append(f'{name} ran {n} tests; it ran {baseline} before the landing')
    after = text[text.rfind(f'Ran {n} test'):]
    status = re.search(r'^(OK|FAILED)\b(.*)$', after, re.M)
    if not status or status.group(1) != 'OK':
        out.append(f'{name} did not end OK: {tail(after)}')
    elif 'skipped' in status.group(2):
        out.append(f'{name} skipped tests: {status.group(0).strip()}')
    return out


def ac7(root, pins, ships=None):
    """The four tests that named the v5 path name the stable one and still run every test they ran before."""
    out, root = [], Path(root)
    env = {**os.environ, 'PYTHONPATH': f'{root}{os.pathsep}{root / "vault/tools"}'}
    page = root / MAP_HTML
    before = page.read_bytes() if page.is_file() else None
    try:
        out += _run_four_tests(root, pins, env)
    finally:
        after = page.read_bytes() if page.is_file() else None
        if after != before:
            if before is None:
                page.unlink()
            else:
                page.write_bytes(before)
            print(f'    (AC7 note: a test rewrote {MAP_HTML} in this tree; it is put back as it was)')
    return out


def _run_four_tests(root, pins, env):
    out = []
    for name, baseline in sorted(pins['test_baseline'].items()):
        path = root / 'vault/tools/tests' / name
        if not path.is_file():
            out.append(f'{name} does not exist')
            continue
        source = path.read_text(encoding='utf-8')
        if OLD_NAME in source:
            out.append(f'{name} still names {OLD_NAME}')
        if NEW_DIR + '/' not in source and '"architecture-review"' not in source and "'architecture-review'" not in source:
            out.append(f'{name} does not name the stable path')
        code, text = run(root, [sys.executable, '-B', name], cwd=root / 'vault/tools/tests', env=env)
        out += judge_test_output(name, code, text, baseline)
    return out


def judge_digest(digest_text, v6_uid, shape='landing'):
    """The digest pins v6 by uid and path and cites it in its sources, with nothing of v5's path left.

    Two shapes, from the digest owner's integration record (review-v6-digest-integration.md, named
    in the dev-spec). 'landing': main's digest at the v6 landing, whose dominant-family paragraph
    says "eight families" beside the v6 uid. 'cutover': the lifecycle cutover's rewritten digest,
    which has no family-count sentence and instead links "§21" to the Review at the stable path."""
    out = []
    fm_bytes, body = split(digest_text.encode('utf-8'))
    fm = fm_dict(fm_bytes)
    rows = fm.get('sources_fingerprint') or []
    mine = [r for r in rows if isinstance(r, dict) and r.get('path') == NEW_MD]
    if len(mine) != 1:
        out.append(f'sources_fingerprint has {len(mine)} row(s) for {NEW_MD}, want 1')
    else:
        if str(mine[0].get('uid')) != v6_uid:
            out.append(f'the fingerprint row\'s uid is {mine[0].get("uid")!r}, want the v6 uid {v6_uid!r}')
        if not re.fullmatch(r'[0-9a-f]{64}', str(mine[0].get('body_sha256', ''))):
            out.append('the fingerprint row has no body_sha256')
    if any(isinstance(r, dict) and OLD_NAME in str(r.get('path', '')) for r in rows):
        out.append('sources_fingerprint still has a row for the v5 path')
    if not any(NEW_MD in str(s) and v6_uid in str(s) for s in (fm.get('sources') or [])):
        out.append('the sources list does not name the v6 path with its uid')
    text = body.decode('utf-8')
    if OLD_NAME in digest_text:
        out.append(f'the digest still names {OLD_NAME}')
    if 'seven families' in text:
        out.append('the digest still says seven families')
    if shape == 'landing':
        if not any('eight families' in para and v6_uid in para for para in re.split(r'\n\s*\n', text)):
            out.append('no paragraph of the digest says "eight families" and cites the v6 uid')
    else:
        links = re.findall(r'\[([^\]]*§21[^\]]*)\]\(([^)\s]+)\)', text)
        if not any(target.split('#')[0] == '../' + NEW_MD for _, target in links):
            out.append(f'no "§21" link in the digest points at ../{NEW_MD}')
    return out


def ac8(root, pins, ships=None, shape='landing'):
    """The boot digest pins v6 by uid and path, says eight families, and both boot derivations are fresh."""
    root = Path(root)
    doc = root / NEW_MD
    v6_uid = str(fm_dict(split(doc.read_bytes())[0]).get('uid', '')) if doc.is_file() else ''
    if not v6_uid:
        return [f'{NEW_MD} is missing or has no uid, so the digest cannot be judged']
    out = judge_digest((root / '.tropo/boot-digest.md').read_text(encoding='utf-8'), v6_uid, shape)
    # Freshness is the validator's judgment, read from the status report. This file does not hash
    # the Review for the digest itself: one reader of that fact, not two.
    code, text = run(root, [sys.executable, 'vault/tools/tropo-studio-status.py', '--as', 'orpheus', '--no-emit'])
    fresh = [l for l in text.splitlines() if 'boot derivations' in l]
    if not fresh or '2/2 fresh' not in fresh[0]:
        out.append(f'status does not report 2/2 fresh: {fresh[0].strip() if fresh else tail(text)}')
    return out


def ac12(root, pins, ships=None):
    """After the lifecycle cutover: the rewritten digest pins v6, links section 21 at the stable path, and is fresh."""
    return ac8(root, pins, ships, shape='cutover')


def judge_package(box, pins, upgraded=False, kept_ok=False):
    """A box, or a Studio upgraded with one: the approved bytes at the stable path, every figure in
    the image manifest and no other, links that stay inside, and nothing of the old folder but what
    an upgrade may legitimately leave."""
    out, box = [], Path(box)
    if not (box / 'vault').is_dir() or not (box / 'tropo-image-manifest.json').is_file():
        return [f'{box} is not a box or a Studio (no vault/ or no tropo-image-manifest.json)']
    doc = box / NEW_MD
    if not doc.is_file():
        return [f'there is no {NEW_MD}']
    _, body = split(doc.read_bytes())
    if sha(body) != pins['v6_body_sha256']:
        out.append('the packaged Review is not the approved text (its body hash differs)')
    svg_dir = box / NEW_DIR / 'svg'
    have = {p.name for p in svg_dir.glob('*.svg')} if svg_dir.is_dir() else set()
    for name, want in sorted(pins['v6_figures'].items()):
        if name not in have:
            out.append(f'there is no {NEW_DIR}/svg/{name}')
        elif sha((svg_dir / name).read_bytes()) != want:
            out.append(f'packaged figure {name} is not the approved one')
    for name in sorted(have - set(pins['v6_figures'])):
        out.append(f'packaged figure {name} is not in the approved set')
    files = set((json.loads((box / 'tropo-image-manifest.json').read_text(encoding='utf-8')).get('files') or {}))
    expected = {NEW_MD} | {f'{NEW_DIR}/svg/{n}' for n in pins['v6_figures']}
    for rel in sorted(expected - files):
        out.append(f'the image manifest does not list {rel}')
    listed_svgs = {p for p in files if p.startswith(f'{NEW_DIR}/svg/')}
    for rel in sorted(listed_svgs - expected):
        out.append(f'the image manifest lists a figure that is not approved: {rel}')
    old_listed = sorted(p for p in files if p.startswith(OLD_DIR + '/'))
    if old_listed:
        out.append(f'the image manifest still lists {len(old_listed)} path(s) under {OLD_DIR}')
    old = box / OLD_DIR
    if old.exists():
        left = sorted(p.relative_to(box).as_posix() for p in old.rglob('*') if p.is_file())
        if not upgraded:
            out.append(f'{OLD_DIR} is present in a fresh box ({len(left)} file(s))')
        else:
            # An upgrade unlinks obsolete files and leaves empty folders; that is not a failure. It may
            # also keep the one governed record a customer's own record names, with a printed warning.
            extra = [rel for rel in left if rel != OLD_MD]
            if extra:
                out.append(f'the upgrade left {len(extra)} obsolete file(s) under {OLD_DIR}, for example {extra[0]}')
            if OLD_MD in left and not kept_ok:
                out.append(f'{OLD_MD} is still there. That is right only if the updater printed its "kept" warning naming '
                           'a record that references it: check the warning, then re-run with --kept-ok')
    root_real, checked = box.resolve(), 0
    for number, line in enumerate(doc.read_text(encoding='utf-8').splitlines(), 1):
        for m in LINK.finditer(line):
            target = m.group(1)
            if target.startswith(('http://', 'https://', 'mailto:')):
                continue
            checked += 1
            resolved = (box / NEW_DIR / target).resolve()
            if root_real != resolved and root_real not in resolved.parents:
                out.append(f'link on line {number} leaves the box: {target}')
            elif not resolved.exists():
                out.append(f'dead link in the packaged Review, line {number}: {target}')
    if checked == 0:
        out.append('no relative link was found in the packaged Review: the link check read nothing')
    return out


CHECKS = {'AC1': ac1, 'AC2': ac2, 'AC3': ac3, 'AC4': ac4, 'AC6': ac6, 'AC7': ac7, 'AC8': ac8}
AFTER_CUTOVER = {'AC12': ac12}   # named explicitly, never part of "all": it replaces AC8 once the cutover's digest lands
PACKAGE = {'AC10': 'In the candidate box the approved bytes are at the stable path, every figure is in the manifest, the v5 folder is absent, and links stay inside.',
           'AC11': 'In a Studio upgraded with the candidate: the same, and no obsolete file is left; empty folders and a warned, kept record are allowed.'}


# ---------------------------------------------------------------------------------------------
# Self-test: a passing baseline, then one mutation at a time. Every mutation must be caught, and
# every allowed case must stay PASS.
# ---------------------------------------------------------------------------------------------

def self_test():
    V6_UID = 'f015aaaaaaaa'
    svg1 = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><title>System map</title><rect width="9" height="9"/></svg>'
    svg2 = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><title>Type system</title><circle r="4"/></svg>'
    old1 = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><title>System map</title><rect width="5" height="5"/></svg>'
    cap1, cap2 = 'The nine subsystems in three layers.', 'Capsule inheritance, a | b, in two tiers.'
    body6 = ('# Review v6\n\n## 2. Map\n\n![a](svg/01-system-map.svg)\n\nSee [the Map](../tropo-studio-map.md#top).\n\n'
             f'It shipped only inside the v5 review (`{OLD_DIR}/`).\n\n'
             '## 3. Types\n\n![b](svg/02-capsule-type-system.svg)\n\n'
             '## Appendix A — Diagram index\n\n| File | View |\n|---|---|\n'
             f'| `svg/01-system-map.svg` | {cap1} |\n| `svg/02-capsule-type-system.svg` | {cap2} |\n').encode()
    figs6 = {'01-system-map.svg': svg1.encode(), '02-capsule-type-system.svg': svg2.encode()}
    sources = {'01-system-map': svg1, '02-capsule-type-system': svg2}
    fm5 = 'uid: f0156cc12c89\ntype: kb-article\ntitle: Review v5\nstatus: published\nextraction_scope: ship\nversion: 5\n'
    body5 = b'# Review v5\n\nThe old text, all of it.\n'
    inv5 = {'tropo-l1-architecture-review.md': None, 'tropo-l1-architecture-review.html': f'<html>v5 at {OLD_DIR}/</html>'.encode(),
            'svg/01-system-map.svg': old1.encode()}
    pins = {'v5_uid': 'f0156cc12c89', 'v6_body_sha256': sha(body6), 'v6_figures': {k: sha(v) for k, v in figs6.items()},
            'v5_md_body_sha256': sha(body5), 'v5_md_frontmatter': fm_dict(fm5.encode()),
            'v5_frontmatter_may_change': ['superseded_by', 'extraction_scope', 'status', 'modified', 'modified_by'],
            'v5_inventory': {k: (sha(v) if v is not None else 'md') for k, v in inv5.items()},
            'test_baseline': {'t.py': 11}, 'map_figures': ['01-system-map']}
    fm6 = (f'uid: {V6_UID}\ntype: kb-article\nversion: 6\nsupersedes: f0156cc12c89\n'
           "verified_against_release: '1.102.0'\nextraction_scope: ship\n")
    doc6 = f'---\n{fm6}---\n'.encode() + body6
    digest = (f'---\nuid: 266b0b56\nsources_fingerprint:\n- uid: {V6_UID}\n  path: {NEW_MD}\n  body_sha256: {"a" * 64}\n'
              f'sources:\n- "{NEW_MD} ({V6_UID}) the failure record"\n---\n\n# Digest\n\n'
              f'Distilled from the failure record (v6 `{V6_UID}` section 21, eight families).\n')
    digest2 = (f'---\nuid: 266b0b56\nsources_fingerprint:\n- uid: {V6_UID}\n  path: {NEW_MD}\n  body_sha256: {"b" * 64}\n'
               f'sources:\n- "{NEW_MD} ({V6_UID}) the failure record"\n---\n\n# Digest\n\n'
               f'## The dominant defect family ([Architecture Review §21](../{NEW_MD}))\n\nOne fact, two readers.\n')
    fig1 = f'<figure>{svg1.replace("<svg ", "<svg class=diagram ")}<figcaption>{htmllib.escape(cap1)}</figcaption></figure>'
    fig2 = f'<figure>{svg2.replace("<svg ", "<svg class=diagram ")}<figcaption>{htmllib.escape(cap2)}</figcaption></figure>'
    page = f'<h2>2. Map</h2><p>Words.</p>{fig1}<h2>3. Types</h2><p>More words.</p>{fig2}'
    map_page = (f'<h2>Figures</h2><figure class="fig-wide"><a href="x"><img src="../../{NEW_DIR}/svg/01-system-map.svg" alt="a"></a>'
                f'<figcaption>{cap1} <a href="x">the Architecture Review</a></figcaption></figure>')
    ok_run = 'test_a ... ok\n\n----------------------------------------------------------------------\nRan 11 tests in 0.2s\n\nOK\n'
    md6 = body6.decode()
    arch_md = f'{ARCHIVE_DIR}/tropo-l1-architecture-review.md'
    manifest = {'files': {NEW_MD: {}, f'{NEW_DIR}/svg/01-system-map.svg': {}, f'{NEW_DIR}/svg/02-capsule-type-system.svg': {},
                          'docs/tropo-studio-map.md': {}}}

    def build(root):
        root = Path(root)
        (root / NEW_DIR / 'svg').mkdir(parents=True)
        (root / NEW_MD).write_bytes(doc6)
        for k, v in figs6.items():
            (root / NEW_DIR / 'svg' / k).write_bytes(v)
        (root / ARCHIVE_DIR / 'svg').mkdir(parents=True)
        new_fm5 = fm5.replace('extraction_scope: ship', 'extraction_scope: argo-reference') + f'superseded_by: {V6_UID}\n'
        (root / arch_md).write_bytes(f'---\n{new_fm5}---\n'.encode() + body5)
        for k, v in inv5.items():
            if v is not None:
                (root / ARCHIVE_DIR / k).write_bytes(v)
        (root / 'vault/files').mkdir(parents=True)
        (root / 'vault/tools').mkdir(parents=True)
        for uid in HUBS + SHIP_RECORDS:
            (root / 'vault/files' / f'{uid}.md').write_text(f'# {uid}\nReads {NEW_DIR}/.\n', encoding='utf-8')
        (root / 'vault/tools/render.py').write_text(f'SRC = "{NEW_MD}"\n', encoding='utf-8')
        (root / NEW_HTML).write_text(f'<p>It shipped only inside the v5 review ({OLD_DIR}/).</p>', encoding='utf-8')

    def build_box(box):
        box = Path(box)
        (box / 'vault').mkdir(parents=True)
        (box / NEW_DIR / 'svg').mkdir(parents=True)
        (box / NEW_MD).write_bytes(doc6)
        for k, v in figs6.items():
            (box / NEW_DIR / 'svg' / k).write_bytes(v)
        (box / 'docs/tropo-studio-map.md').write_text('# Map\n', encoding='utf-8')
        (box / 'tropo-image-manifest.json').write_text(json.dumps(manifest), encoding='utf-8')

    ships_ok = lambda rel: rel.startswith(NEW_DIR + '/')
    w = lambda root, rel, data: ((Path(root) / rel).parent.mkdir(parents=True, exist_ok=True), (Path(root) / rel).write_bytes(data))
    sub = lambda root, rel, a, b, n=-1: w(root, rel, (Path(root) / rel).read_bytes().replace(a, b, n))

    def man(box, edit):
        m = json.loads(json.dumps(manifest))
        edit(m['files'])
        (Path(box) / 'tropo-image-manifest.json').write_text(json.dumps(m), encoding='utf-8')

    judges = {
        'AC1': lambda root, arg: ac1(root, pins, arg or ships_ok),
        'AC2': lambda root, arg: ac2(root, pins),
        'AC3': lambda root, arg: ac3(root, pins, arg or ships_ok),
        'SHIP': lambda root, arg: ship_controls(arg or (lambda rel: rel == SHIP_CONTROLS[0][0])),
        'AC4': lambda root, arg: rendered_agrees(md6, arg or page, sources=sources),
        'AC6': lambda root, arg: rendered_agrees(md6, arg or map_page, figures=pins['map_figures'], placed=False, sources=sources),
        'AC7': lambda root, arg: judge_test_output('t.py', *(arg or (0, ok_run)), 11),
        'AC8': lambda root, arg: judge_digest(arg or digest, V6_UID),
        'AC12': lambda root, arg: judge_digest(arg or digest2, V6_UID, 'cutover'),
        'AC10': lambda root, arg: judge_package(Path(root) / 'box', pins),
        'AC11': lambda root, arg: judge_package(Path(root) / 'box', pins, upgraded=True, kept_ok=bool(arg)),
    }
    T, B = 'tree', 'box'      # a mutation either edits the built tree/box or supplies the judge's argument
    swapped = page.replace(htmllib.escape(cap1), 'XX').replace(htmllib.escape(cap2), htmllib.escape(cap1)).replace('XX', htmllib.escape(cap2))
    mutations = [
        ('AC1', 'one byte of the v6 body changed', T, lambda r: sub(r, NEW_MD, b'three layers', b'three Layers')),
        ('AC1', 'a trailing blank line added to the v6 body', T, lambda r: w(r, NEW_MD, (Path(r) / NEW_MD).read_bytes() + b'\n')),
        ('AC1', 'one figure replaced', T, lambda r: w(r, f'{NEW_DIR}/svg/01-system-map.svg', old1.encode())),
        ('AC1', 'one figure missing', T, lambda r: (Path(r) / NEW_DIR / 'svg/02-capsule-type-system.svg').unlink()),
        ('AC1', 'an unapproved figure added', T, lambda r: w(r, f'{NEW_DIR}/svg/99-extra.svg', b'<svg/>')),
        ('AC1', 'the uid is v5\'s', T, lambda r: sub(r, NEW_MD, V6_UID.encode(), b'f0156cc12c89', 1)),
        ('AC1', 'the stable path does not ship', 'arg', lambda rel: False),
        ('AC1', 'one new figure does not ship', 'arg', lambda rel: rel.startswith(NEW_DIR + '/') and not rel.endswith('02-capsule-type-system.svg')),
        ('AC3', 'the archived v5 text truncated', T, lambda r: w(r, arch_md, (Path(r) / arch_md).read_bytes()[:-12])),
        ('AC3', 'an archived figure missing', T, lambda r: (Path(r) / ARCHIVE_DIR / 'svg/01-system-map.svg').unlink()),
        ('AC3', 'an archived figure changed', T, lambda r: w(r, f'{ARCHIVE_DIR}/svg/01-system-map.svg', b'<svg>redrawn</svg>')),
        ('AC3', 'the archived rendered page missing', T, lambda r: (Path(r) / ARCHIVE_DIR / 'tropo-l1-architecture-review.html').unlink()),
        ('AC3', 'a v5 frontmatter field changed that may not', T, lambda r: sub(r, arch_md, b'title: Review v5', b'title: Review')),
        ('AC3', 'superseded_by points elsewhere', T, lambda r: sub(r, arch_md, f'superseded_by: {V6_UID}'.encode(), b'superseded_by: f015bbbbbbbb')),
        ('AC3', 'the archived document still ships', 'arg', lambda rel: rel.startswith(NEW_DIR + '/') or rel.endswith('review.md')),
        ('AC3', 'only the archived rendered page still ships', 'arg', lambda rel: rel.startswith(NEW_DIR + '/') or rel.endswith('review.html')),
        ('AC3', 'only an archived figure still ships', 'arg', lambda rel: rel.startswith(NEW_DIR + '/') or rel.endswith('svg/01-system-map.svg')),
        ('SHIP', 'the ship list says nothing ships, as it does with no vault index', 'arg', lambda rel: False),
        ('SHIP', 'the ship list says everything ships', 'arg', lambda rel: True),
        ('AC2', 'a tool still names the v5 path', T, lambda r: w(r, 'vault/tools/render.py', f'SRC = "{OLD_MD}"\n'.encode())),
        ('AC2', 'a document beside the Review names the v5 path', T, lambda r: w(r, 'docs/tropo-studio-map.md', f'[Review]({OLD_NAME}/x.md)\n'.encode())),
        ('AC2', 'a subsystem hub still names the v5 path', T, lambda r: w(r, f'vault/files/{HUBS[0]}.md', f'at {OLD_DIR}/\n'.encode())),
        ('AC2', 'the rendered v6 page names the v5 path more often than the text', T, lambda r: w(r, NEW_HTML, f'<p>{OLD_DIR}/ and again {OLD_DIR}/</p>'.encode())),
        ('AC4', 'no figure on the page, only file names and captions as text', 'arg',
         f'<h2>2. Map</h2><p>01-system-map.svg</p><p>{cap1}</p><h2>3. Types</h2><p>02-capsule-type-system.svg</p><p>{htmllib.escape(cap2)}</p>'),
        ('AC4', 'figures rendered in another order', 'arg', f'<h2>2. Map</h2>{fig2}<h2>3. Types</h2>{fig1}'),
        ('AC4', 'the two captions swapped', 'arg', swapped),
        ('AC4', 'a caption on the page differs from Appendix A', 'arg', page.replace(cap1, 'The nine subsystems.')),
        ('AC4', 'a caption cut at its pipe', 'arg', page.replace(htmllib.escape(cap2), 'Capsule inheritance, a')),
        ('AC4', 'the caption is on the page but not in the figure', 'arg', page.replace(f'<figcaption>{cap1}</figcaption>', '<figcaption></figcaption>') + f'<p>{cap1}</p>'),
        ('AC4', 'one figure missing from the page', 'arg', page.replace(fig2, '<p>02-capsule-type-system.svg</p>')),
        ('AC4', 'a figure under the wrong section, order unchanged', 'arg', f'<h2>2. Map</h2><p>Words.</p>{fig1}{fig2}<h2>3. Types</h2><p>More words.</p>'),
        ('AC4', 'the inline figure is the old drawing', 'arg', page.replace('<rect width="9" height="9"/>', '<rect width="5" height="5"/>')),
        ('AC6', 'the Map page names the figure in text but embeds none', 'arg', f'<h2>Figures</h2><p>01-system-map.svg</p><p>{cap1}</p>'),
        ('AC6', 'the Map page\'s caption is not Appendix A\'s', 'arg', map_page.replace(cap1, 'Three layers.')),
        ('AC6', 'the Map page embeds another figure', 'arg', map_page.replace('01-system-map.svg', '02-capsule-type-system.svg')),
        ('AC7', 'zero tests ran', 'arg', (0, 'Ran 0 tests in 0.0s\n\nOK\n')),
        ('AC7', 'no test output at all', 'arg', (0, ' ')),
        ('AC7', 'fewer tests than before the landing', 'arg', (0, ok_run.replace('Ran 11', 'Ran 10'))),
        ('AC7', 'tests skipped', 'arg', (0, ok_run.replace('\nOK\n', '\nOK (skipped=3)\n'))),
        ('AC7', 'a failing run', 'arg', (1, ok_run.replace('\nOK\n', '\nFAILED (failures=1)\n'))),
        ('AC8', 'the fingerprint row carries v5\'s uid', 'arg', digest.replace(f'- uid: {V6_UID}', '- uid: f0156cc12c89')),
        ('AC8', 'the fingerprint row is for another path', 'arg', digest.replace(f'path: {NEW_MD}', 'path: docs/other.md')),
        ('AC8', 'the digest still says seven families', 'arg', digest.replace('eight families', 'seven families')),
        ('AC8', 'eight families, but not beside the v6 uid', 'arg', digest.replace(f'(v6 `{V6_UID}` section 21, eight families)', '(eight families)')),
        ('AC8', 'the sources list does not name v6', 'arg', digest.replace(f'- "{NEW_MD} ({V6_UID}) the failure record"', '- "something else"')),
        ('AC8', 'a v5 path left anywhere in the digest', 'arg', digest + f'\nSee also {OLD_MD}.\n'),
        ('AC8', 'the cutover digest judged as the landing one', 'arg', digest2),
        ('AC12', 'the section 21 link still points at v5', 'arg', digest2.replace(f'../{NEW_MD}', f'../{OLD_MD}')),
        ('AC12', 'the section 21 link is gone', 'arg', digest2.replace(f' ([Architecture Review §21](../{NEW_MD}))', '')),
        ('AC12', 'the fingerprint row carries v5\'s uid', 'arg', digest2.replace(f'- uid: {V6_UID}', '- uid: f0156cc12c89')),
        ('AC12', 'the rewritten digest says seven families', 'arg', digest2 + '\nseven families\n'),
        ('AC10', 'the packaged text is not the approved text', B, lambda b: sub(b, NEW_MD, b'three layers', b'3 layers')),
        ('AC10', 'a packaged figure is not the approved one', B, lambda b: w(b, f'{NEW_DIR}/svg/01-system-map.svg', old1.encode())),
        ('AC10', 'a figure is missing from the package', B, lambda b: (Path(b) / NEW_DIR / 'svg/02-capsule-type-system.svg').unlink()),
        ('AC10', 'an extra figure is in the package', B, lambda b: w(b, f'{NEW_DIR}/svg/99-extra.svg', b'<svg/>')),
        ('AC10', 'the manifest lacks one figure', B, lambda b: man(b, lambda f: f.pop(f'{NEW_DIR}/svg/02-capsule-type-system.svg'))),
        ('AC10', 'the manifest lists an unapproved figure', B, lambda b: man(b, lambda f: f.update({f'{NEW_DIR}/svg/99-extra.svg': {}}))),
        ('AC10', 'the manifest lacks the document', B, lambda b: man(b, lambda f: f.pop(NEW_MD))),
        ('AC10', 'the manifest still lists a v5 path', B, lambda b: man(b, lambda f: f.update({OLD_MD: {}}))),
        ('AC10', 'an empty v5 folder in a fresh box', B, lambda b: (Path(b) / OLD_DIR / 'svg').mkdir(parents=True)),
        ('AC10', 'a link that resolves only outside the box', B,
         lambda b: (w(Path(b).parent, 'outside.md', b'x'), sub(b, NEW_MD, b'(../tropo-studio-map.md#top)', b'(../../../outside.md)'), None)[2]),
        ('AC10', 'a dead link inside the box', B, lambda b: (Path(b) / 'docs/tropo-studio-map.md').unlink()),
        ('AC11', 'an obsolete figure left by the upgrade', B, lambda b: w(b, f'{OLD_DIR}/svg/01-system-map.svg', old1.encode())),
        ('AC11', 'the old rendered page left by the upgrade', B, lambda b: w(b, f'{OLD_DIR}/tropo-l1-architecture-review.html', b'<html/>')),
        ('AC11', 'the v5 document kept, and nobody confirmed the warning', B, lambda b: w(b, OLD_MD, b'---\nuid: f0156cc12c89\n---\nx\n')),
    ]
    allowed = [
        ('AC11', 'empty v5 folders left by the upgrade', lambda b: (Path(b) / OLD_DIR / 'svg').mkdir(parents=True), None),
        ('AC2', 'the v5 folder in place, its own page naming itself, and the v6 text naming it once', lambda b: None, None),
        ('AC11', 'the v5 document kept, with the warning confirmed (--kept-ok)', lambda b: w(b, OLD_MD, b'---\nuid: f0156cc12c89\n---\nx\n'), True),
        # The baseline's own body links ../tropo-studio-map.md#top, so an anchored link inside the box is
        # already part of every PASS above; it cannot be a separate case, because the body is pinned by hash.
    ]

    tmp = Path(tempfile.mkdtemp(prefix='v6-landing-selftest-'))
    try:
        def fresh(tag):
            root = tmp / tag
            build(root)
            build_box(root / 'box')
            return root
        base = fresh('baseline')
        failing = {k: v(base, None) for k, v in judges.items()}
        bad = [k for k, v in failing.items() if v]
        for k in bad:
            print(f'BASELINE FAILS {k}: {failing[k][:2]}')
        missed = 0
        for i, (ac, what, kind, how) in enumerate(mutations):
            root = fresh(f'm{i}')
            if kind == T:
                how(root)
                got = judges[ac](root, None)
            elif kind == B:
                how(root / 'box')
                got = judges[ac](root, None)
            else:
                got = judges[ac](root, how)
            missed += 0 if got else 1
            print(f'{"caught" if got else "MISSED"}  {ac}  {what}' + (f'  ->  {got[0][:88]}' if got else ''))
        wrongly = 0
        for i, (ac, what, how, arg) in enumerate(allowed):
            root = fresh(f'a{i}')
            how(root / 'box')
            got = judges[ac](root, arg)
            wrongly += 1 if got else 0
            print(f'{"allowed" if not got else "WRONGLY FAILED"}  {ac}  {what}' + (f'  ->  {got[0][:88]}' if got else ''))
        print(f'self-test: baseline {"passes" if not bad else "FAILS"}; {len(mutations) - missed} of {len(mutations)} mutations caught; '
              f'{len(allowed) - wrongly} of {len(allowed)} allowed cases pass')
        return 1 if (bad or missed or wrongly) else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main(argv):
    args = argv[1:]
    if args == ['--self-test']:
        return self_test()
    box, kept_ok = None, '--kept-ok' in args
    args = [a for a in args if a != '--kept-ok']
    if '--box' in args:
        i = args.index('--box')
        box = args[i + 1] if i + 1 < len(args) else None
        args = args[:i] + args[i + 2:]
    names = list(CHECKS) if args in ([], ['all']) else args
    pins, root, bad, ships = load_pins(), Path.cwd(), 0, None
    for name in names:
        if name in PACKAGE:
            doc = PACKAGE[name]
            problems = judge_package(box, pins, upgraded=(name == 'AC11'), kept_ok=kept_ok) if box else [f'{name} needs --box <folder>']
        elif name in CHECKS or name in AFTER_CUTOVER:
            fn = CHECKS.get(name) or AFTER_CUTOVER[name]
            doc = fn.__doc__
            try:
                if ships is None and name in ('AC1', 'AC3'):
                    ships = ship_resolver(root)
                problems = fn(root, pins, ships)
            except Exception as exc:  # a check that cannot run is a failure, never a pass
                problems = [f'the check could not run: {type(exc).__name__}: {exc}']
        else:
            problems, doc = ['not in this file (AC5 and AC9 are procedures in the dev-spec)'], ''
        bad += 1 if problems else 0
        print(f'{name} {"FAIL" if problems else "PASS"}  {doc}')
        for line in problems[:40]:
            print(f'    - {line}')
        if len(problems) > 40:
            print(f'    - and {len(problems) - 40} more')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
