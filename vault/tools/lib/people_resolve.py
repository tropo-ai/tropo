"""The people tool's resolver (ERM B3, dev-spec f01506d061f0, AC2 to AC4).

    Resolver(corpus).resolve(query) -> Resolution
    Resolver(corpus).principal()    -> Resolution

THE RESOLVER NEVER PRINTS. It returns one structured resolution that every command consumes:
`status` (MATCH, MAYBE, AMBIGUOUS, NONE, or REFUSED with a named cause and the way forward), the
`basis` of the match it used, the `matches` (uid, name, kind and each one's own basis), the
`shared_identifiers`, the merge `findings`, the `index_stale` `caveats` of the records it used,
and the records it `excluded` (archived, left out unless asked for).

ORDER (AC2), first step that finds anything wins:
  1. uid: the query is a person or company record's uid;
  2. any identifier key: the query equals an identifier value under any key (case and
     whitespace normalized, list-valued identifiers included), each kept with its issuer and
     source; a match on an identity key beats a match on a name (person capsule, Rule 7);
  3. exact name or alias; 4. `Last, First` order (either side written so);
  5. a partial name: the query's tokens all inside one name or alias, order ignored. Unique, it
     is MAYBE `part of`, never MATCH; lower-tier hits do not compete with an earlier tier;
  6. a close spelling: MAYBE `close to` (whole-name or token-by-token similarity of at least
     0.8; a token shorter than three letters must be exact).
Names are compared FOLDED: Unicode NFKD, case folding, the nonspacing and enclosing combining
marks dropped (so José is jose), every other non-alphanumeric character a separator. The stored
name is never changed. A non-Latin name keeps its letters, so it is compared as itself and never
as the empty string; a query that folds to nothing is a named refusal (`query-has-no-letters`).

ONE DESTINATION PER MERGED PAIR (AC1). A hit on an archived party with `merged_into` resolves,
by one hop through the index reader's `merge_target`, to its survivor, and the match carries
`merged_from` and the sentence 'was <old>, merged into <survivor>'; its basis is `merged from
<old name>` unless the survivor was also found directly. The duplicate and its survivor are one
destination, so the alias a merge installs makes no ambiguity; an unrelated record that also
matches keeps the answer AMBIGUOUS. A hit whose merge is a chain, a cycle or an invalid target
is a dead end: it stays a candidate of its own with its finding (never hidden by a redirect),
and an answer whose only candidates are dead ends is REFUSED with the finding's code.

SHARED IDENTIFIERS (AC3). The identifier map is built once per resolver over every key of every
person and company record. A value two destinations hold is a warning and an ambiguous answer,
never a merge: whichever way the query found one of them (uid, identifier, name, alias, the
principal registry), the other is added with basis `shares identifier <key> with <name>` and a
MATCH or MAYBE becomes AMBIGUOUS; the shared key, its value and each holder's issuer and source are in
`shared_identifiers`.

THE PRINCIPAL (AC4) is derived from the principal registry: the current person records whose
`principal_uid` names an active human principal. 'me' (or 'myself') asks for it. None is a
named refusal saying how to create the record (`no-human-principal` when no human principal is
registered, `principal-has-no-person-record` when no person names it), two or more are
AMBIGUOUS naming each; a shipped seed or a vault-entity's principal is never the principal.
"""
from __future__ import annotations

import difflib
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Optional

from lib import people_index

MATCH, MAYBE, AMBIGUOUS, NONE, REFUSED = "MATCH", "MAYBE", "AMBIGUOUS", "NONE", "REFUSED"
#: The four answer states (AC2); REFUSED is the named refusal beside them (AC11).
STATES = (MATCH, MAYBE, AMBIGUOUS, NONE)
PRINCIPAL_WORDS = frozenset({"me", "myself"})
CLOSE_CUTOFF = 0.8
FUZZY_MIN_TOKEN = 3
#: Combining marks dropped by the fold: nonspacing and enclosing. Spacing marks (the vowel signs
#: of Indic scripts) are letters in all but name and are kept. A KNOWN LIMIT (ruling 5): a virama
#: or a Thai tone mark is nonspacing, so two names differing only there fold together; the corpus
#: README names it and a test pins it.
DROPPED_MARKS = ("Mn", "Me")
#: Strengths, strongest first. KEY is a uid or identifier hit.
KEY, EXACT, LAST_FIRST, PART, CLOSE = 5, 4, 3, 2, 1
NONE_BASIS = "no uid, identifier, name, alias, part of a name or close spelling matched"
PRINCIPAL_BASIS = "principal registry"
PERSON_MINT = 'python3 vault/tools/tropo-mint-id.py --type person --title "<the name>" --author <you>'


def fold(text) -> str:
    """The comparison form of a name: NFKD, case folded, combining marks dropped, every
    non-alphanumeric character a separator, whitespace collapsed. Never stored."""
    decomposed = unicodedata.normalize("NFKD", str(text))
    kept = "".join(ch for ch in decomposed if unicodedata.category(ch) not in DROPPED_MARKS)
    folded = unicodedata.normalize("NFKD", kept.casefold())
    folded = "".join(ch for ch in folded if unicodedata.category(ch) not in DROPPED_MARKS)
    return " ".join("".join(ch if ch.isalnum() else " " for ch in folded).split())


def tokens(text) -> tuple:
    return tuple(fold(text).split())


def normalize_identifier(value) -> str:
    """An identifier value compared after normalizing case and whitespace."""
    return " ".join(str(value).split()).casefold()


@dataclass
class Match:
    uid: str
    name: str
    kind: str
    basis: str
    archived: bool = False
    archived_reason: Optional[str] = None
    merged_from: list = field(default_factory=list)
    sentence: Optional[str] = None
    not_to_be_confused_with: list = field(default_factory=list)
    identifier: Optional[dict] = None
    finding: Optional[dict] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Resolution:
    query: str
    status: str
    basis: str
    matches: list = field(default_factory=list)
    shared_identifiers: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    caveats: list = field(default_factory=list)
    excluded: list = field(default_factory=list)
    refusal: Optional[dict] = None

    def to_dict(self) -> dict:
        return {"query": self.query, "status": self.status, "basis": self.basis,
                "matches": [m.to_dict() for m in self.matches],
                "shared_identifiers": [dict(s) for s in self.shared_identifiers],
                "findings": [dict(f) for f in self.findings], "caveats": [dict(c) for c in self.caveats],
                "excluded": [dict(e) for e in self.excluded], "refusal": self.refusal}


def _refusal(code: str, cause: str, way_forward: str) -> dict:
    """A refusal named in people_index.REFUSALS, with the exit that table gives it."""
    return {"code": code, "cause": cause, "way_forward": way_forward, "exit_code": people_index.REFUSALS[code]}


def _strings(value) -> list:
    if isinstance(value, list):
        return [str(v) for v in value if isinstance(v, (str, int)) and not isinstance(v, bool)]
    return [str(value)] if isinstance(value, (str, int)) and not isinstance(value, bool) else []


def _swapped(text: str) -> Optional[str]:
    """`Last, First` read as `First Last`, folded; None when the text has no single comma."""
    if text.count(",") != 1:
        return None
    last, first = text.split(",")
    swapped = fold(f"{first} {last}")
    return swapped or None


def _close_score(q_tokens: tuple, q_fold: str, n_tokens: tuple, n_fold: str) -> float:
    best = difflib.SequenceMatcher(None, q_fold, n_fold).ratio()
    if len(q_tokens) <= len(n_tokens):
        used: set = set()
        scores: list = []
        for qt in q_tokens:
            options = []
            for i, nt in enumerate(n_tokens):
                if i in used:
                    continue
                if qt == nt:
                    options.append((1.0, -i))
                elif len(qt) >= FUZZY_MIN_TOKEN and len(nt) >= FUZZY_MIN_TOKEN:
                    options.append((difflib.SequenceMatcher(None, qt, nt).ratio(), -i))
            if not options:
                scores = []
                break
            score, neg = max(options)
            if score < CLOSE_CUTOFF:
                scores = []
                break
            used.add(-neg)
            scores.append(score)
        if scores:
            best = max(best, sum(scores) / len(scores))
    return best


class Resolver:
    """Resolves names, uids, identifiers and 'me' against one loaded corpus."""

    def __init__(self, corpus) -> None:
        self.corpus = corpus
        self.include_archived = bool(corpus.include_archived)
        self._parties = corpus.party_records()
        self._route = {rec.uid: self._route_of(rec) for rec in self._parties}
        self._names = []
        for rec in self._parties:
            labels = [(str(rec.fm.get("name") or rec.name), True)]
            labels += [(alias, False) for alias in _strings(rec.fm.get("aliases"))]
            for label, is_name in labels:
                folded = fold(label)
                if folded:
                    self._names.append((rec, label, is_name, folded, tuple(folded.split()), _swapped(label)))
        self._by_value: dict = {}
        self._by_pair: dict = {}
        for rec in self._parties:
            ids = rec.fm.get("identifiers")
            if not isinstance(ids, dict):
                continue
            sources = rec.fm.get("identifier_sources")
            sources = sources if isinstance(sources, dict) else {}
            for key, value in ids.items():
                sibling = sources.get(key) if isinstance(sources.get(key), dict) else {}
                for raw in _strings(value):
                    norm = normalize_identifier(raw)
                    if not norm:
                        continue
                    holder = {"uid": rec.uid, "name": rec.name, "key": str(key), "value": raw,
                              "source": sibling.get("source"), "issuer": sibling.get("issuer"),
                              "as_of": None if sibling.get("as_of") is None else str(sibling.get("as_of"))}
                    self._by_value.setdefault(norm, []).append(holder)
                    pair = self._by_pair.setdefault((str(key).casefold(), norm), [])
                    if all(h["uid"] != rec.uid for h in pair):
                        pair.append(holder)
        self._shared: dict = {}
        for (_key, norm), holders in sorted(self._by_pair.items()):
            keyed: dict = {}
            for holder in holders:
                ck = self._candidate_key(holder["uid"])
                if ck is not None:
                    keyed.setdefault(ck, []).append(holder)
            if len(keyed) < 2:
                continue
            group = {"key": holders[0]["key"], "value": norm,
                     "holders": [dict(h) for h in sorted(holders, key=lambda h: h["uid"])]}
            for ck in keyed:
                self._shared.setdefault(ck, []).append((group, sorted(keyed)))

    # -- routes ----------------------------------------------------------------------------------
    def _route_of(self, rec) -> tuple:
        """("dest", uid, via) | ("dead", finding, rec) | ("excluded", why, rec)."""
        if rec.archived and rec.fm.get("merged_into"):
            step = self.corpus.merge_target(rec.uid)
            if step.survivor:
                return ("dest", step.survivor, rec)
            return ("dead", step.finding, rec)
        if rec.archived and not self.include_archived:
            return ("excluded", rec.archived_reason, rec)
        return ("dest", rec.uid, None)

    def _candidate_key(self, uid: str):
        route = self._route.get(uid)
        if route is None or route[0] == "excluded":
            return None
        return ("dead", uid) if route[0] == "dead" else ("dest", route[1])

    def identifier_keys(self) -> set:
        """Every identifier key the map holds (AC3: every key, not one or two names)."""
        return {h["key"] for holders in self._by_value.values() for h in holders}

    # -- resolution --------------------------------------------------------------------------------
    def resolve(self, query) -> Resolution:
        text = "" if query is None else str(query)
        stripped = text.strip()
        folded = fold(stripped)
        if folded in PRINCIPAL_WORDS:
            answer = self.principal()
            answer.query = text
            return answer
        if not folded:
            return Resolution(query=text, status=REFUSED, basis="refused: query-has-no-letters",
                              refusal=_refusal("query-has-no-letters",
                                               "The query has no letter or digit left once it is folded for "
                                               "comparison, so it names nobody.",
                                               "Ask with a name, an alias, a uid or an identifier."))
        record = self.corpus.get(stripped)
        if record is not None and record.type in people_index.PARTY_TYPES:
            return self._finish(text, [(record, KEY, "uid", None, 0.0)], key_level=True)
        holders = self._by_value.get(normalize_identifier(stripped), [])
        if holders:
            hits = [(self.corpus.get(h["uid"]), KEY, f"identifier {h['key']}", h, 0.0) for h in holders]
            return self._finish(text, hits, key_level=True)
        return self._finish(text, self._name_hits(stripped, folded), key_level=False)

    def _name_hits(self, stripped: str, folded: str) -> list:
        q_tokens = tuple(folded.split())
        q_set = set(q_tokens)
        q_swapped = _swapped(stripped)
        best: dict = {}
        for rec, label, is_name, n_fold, n_tokens, n_swapped in self._names:
            if n_fold == folded:
                hit = (EXACT, "name" if is_name else f'alias "{label}"')
            elif (q_swapped and q_swapped == n_fold) or (n_swapped and n_swapped == folded):
                hit = (LAST_FIRST, "Last, First")
            elif q_set <= set(n_tokens):
                hit = (PART, f'part of "{label}"')
            else:
                continue
            if rec.uid not in best or hit[0] > best[rec.uid][1]:
                best[rec.uid] = (rec, hit[0], hit[1], None, 0.0)
        if best:
            return list(best.values())
        for rec, label, _is_name, n_fold, n_tokens, _n_swapped in self._names:
            score = _close_score(q_tokens, folded, n_tokens, n_fold)
            if score >= CLOSE_CUTOFF and (rec.uid not in best or score > best[rec.uid][4]):
                best[rec.uid] = (rec, CLOSE, f'close to "{label}"', None, score)
        return list(best.values())

    def _finish(self, query: str, hits: list, *, key_level: bool) -> Resolution:
        candidates: dict = {}
        excluded: list = []
        for rec, strength, basis, holder, score in hits:
            if rec is None:
                continue
            route = self._route[rec.uid]
            if route[0] == "excluded":
                if all(e["uid"] != rec.uid for e in excluded):
                    excluded.append({"uid": rec.uid, "name": rec.name, "kind": rec.type,
                                     "why": f"{route[1]}; left out unless archived records are asked for"})
                continue
            ck = ("dead", rec.uid) if route[0] == "dead" else ("dest", route[1])
            cand = candidates.setdefault(ck, {"strength": 0, "score": 0.0, "direct": None, "via": None,
                                              "merged_from": [], "identifier": None})
            cand["strength"] = max(cand["strength"], strength)
            cand["score"] = max(cand["score"], score)
            via = route[2] if route[0] == "dest" else None
            if via is not None:
                if all(m["uid"] != via.uid for m in cand["merged_from"]):
                    cand["merged_from"].append({"uid": via.uid, "name": via.name})
                if cand["via"] is None or strength > cand["via"][0]:
                    cand["via"] = (strength, f"merged from {via.name}")
            elif cand["direct"] is None or strength > cand["direct"][0]:
                cand["direct"] = (strength, basis)
            if holder is not None and cand["identifier"] is None:
                cand["identifier"] = {k: holder[k] for k in ("key", "value", "issuer", "source", "as_of")}
        if not candidates:
            return Resolution(query=query, status=NONE, basis=NONE_BASIS, excluded=excluded,
                              caveats=self.corpus.stale_caveats(e["uid"] for e in excluded))

        def order(ck):
            cand = candidates[ck]
            uid = ck[1]
            return (-cand["strength"], -cand["score"], fold(self._name_of(uid)), uid)

        keys = sorted(candidates, key=order)
        if key_level:
            chosen = keys
            # A BELT, not a separate mechanism (Talos T110, MR7): a uid or identifier query reaches two
            # candidates only through a value two destinations share, which _apply_shared already makes
            # AMBIGUOUS; this line keeps that true even if the two rules ever stop coinciding.
            status = MATCH if len(keys) == 1 else AMBIGUOUS
        else:
            # AC2: first matching tier decides, after AC1 has grouped merged destinations.
            strong = [k for k in keys if candidates[k]["strength"] == EXACT]
            if not strong:
                strong = [k for k in keys if candidates[k]["strength"] == LAST_FIRST]
            part = [k for k in keys if candidates[k]["strength"] == PART]
            if strong:
                chosen = strong
                status = MATCH if len(chosen) == 1 else AMBIGUOUS
            elif part:
                chosen = part
                status = MAYBE if len(part) == 1 else AMBIGUOUS
            else:
                chosen = keys
                status = MAYBE if len(keys) == 1 else AMBIGUOUS
        matches = [self._match(ck, candidates[ck]) for ck in chosen]
        findings, seen = [], set()
        for match in matches:
            if match.finding is None:
                continue
            # a cycle reached from either side is one finding
            ident = (match.finding["kind"], tuple(sorted(match.finding["uids"])))
            if ident not in seen:
                seen.add(ident)
                findings.append(match.finding)
        if all(ck[0] == "dead" for ck in chosen):
            first = findings[0]
            return Resolution(query=query, status=REFUSED, basis=f"refused: {first['kind']}", matches=matches,
                              findings=findings, excluded=excluded,
                              caveats=self.corpus.stale_caveats([m.uid for m in matches]),
                              refusal=_refusal(first["kind"], first["message"] + ".",
                                               "Repair merged_into so the duplicate names the current "
                                               "survivor; the people tool follows one merge, never more."))
        answer = Resolution(query=query, status=status, basis=matches[0].basis, matches=matches,
                            findings=findings, excluded=excluded)
        self._apply_shared(answer, chosen)
        answer.caveats = self.corpus.stale_caveats(
            [m.uid for m in answer.matches] + [f["uid"] for m in answer.matches for f in m.merged_from])
        return answer

    def _name_of(self, uid: str) -> str:
        rec = self.corpus.get(uid)
        return rec.name if rec is not None else uid

    def _match(self, ck: tuple, cand: dict) -> Match:
        kind_of, uid = ck
        if kind_of == "dead":
            rec = self.corpus.get(uid)
            route = self._route[uid]
            return Match(uid=uid, name=rec.name, kind=rec.type, basis=cand["direct"][1] if cand["direct"] else "",
                         archived=True, archived_reason=rec.archived_reason, finding=route[1],
                         not_to_be_confused_with=_strings(rec.fm.get("not_to_be_confused_with")),
                         identifier=cand["identifier"])
        rec = self.corpus.get(uid)
        direct, via = cand["direct"], cand["via"]
        if direct is not None and (via is None or direct[0] >= via[0]):
            basis = direct[1]
        else:
            basis = via[1]
        sentence = None
        if cand["merged_from"]:
            olds = " and ".join(m["name"] for m in cand["merged_from"])
            sentence = f"was {olds}, merged into {rec.name}"
        return Match(uid=uid, name=rec.name, kind=rec.type, basis=basis, archived=rec.archived,
                     archived_reason=rec.archived_reason, merged_from=list(cand["merged_from"]), sentence=sentence,
                     not_to_be_confused_with=_strings(rec.fm.get("not_to_be_confused_with")),
                     identifier=cand["identifier"])

    def _apply_shared(self, answer: Resolution, chosen: list) -> None:
        """AC3: a destination that shares an identifier value with another is ambiguous with it."""
        seen_groups: list = []
        present = {ck for ck in chosen}
        for ck in list(chosen):
            for group, holders_keys in self._shared.get(ck, []):
                if group not in seen_groups:
                    seen_groups.append(group)
                for other in holders_keys:
                    if other in present:
                        continue
                    present.add(other)
                    rec = self.corpus.get(other[1])
                    answer.matches.append(Match(
                        uid=rec.uid, name=rec.name, kind=rec.type,
                        basis=f"shares identifier {group['key']} with {self._name_of(ck[1])}",
                        archived=rec.archived, archived_reason=rec.archived_reason,
                        not_to_be_confused_with=_strings(rec.fm.get("not_to_be_confused_with"))))
        answer.shared_identifiers = seen_groups
        if seen_groups and answer.status in (MATCH, MAYBE):
            answer.status = AMBIGUOUS

    # -- the principal -------------------------------------------------------------------------------
    def principal(self) -> Resolution:
        humans = self.corpus.human_principals()
        if not humans:
            return Resolution(query="me", status=REFUSED, basis="refused: no-human-principal", refusal=_refusal(
                "no-human-principal",
                "No human principal is registered in this Studio's principal registry (an active principal "
                "record with principal_class: human), so there is no 'me' to answer for; a shipped seed or a "
                "vault-entity's principal is not one.",
                "The founder is registered at the Studio's arrival conversation (tropo-mint-id.py's founder "
                f"registration). Then create the founder's person record: {PERSON_MINT}, and set its "
                "principal_uid to the founder principal's uid."))
        human_uids = [h.uid for h in humans]
        persons = [r for _uid, r in sorted(self.corpus.records.items())
                   if r.type == "person" and not r.archived and str(r.fm.get("principal_uid") or "") in human_uids]
        # An archived person naming the principal (a merged duplicate of the founder's record, say) is
        # loaded, because archived parties always are; it is NEVER counted or named as the principal. With
        # include_archived it is listed in `excluded`, labelled; without it, it is not named at all.
        archived_links = [] if not self.include_archived else [
            {"uid": r.uid, "name": r.name, "kind": r.type,
             "why": f"{r.archived_reason}; it names the principal, and an archived record is never the principal"}
            for _uid, r in sorted(self.corpus.records.items())
            if r.type == "person" and r.archived and str(r.fm.get("principal_uid") or "") in human_uids]
        if not persons:
            named = ", ".join(f"{h.uid} ({h.fm.get('title') or h.name})" for h in humans)
            return Resolution(query="me", status=REFUSED, basis="refused: principal-has-no-person-record",
                              excluded=archived_links,
                              caveats=self.corpus.stale_caveats(human_uids), refusal=_refusal(
                                  "principal-has-no-person-record",
                                  f"No current person record names the Studio's human principal {named} in its "
                                  f"principal_uid, so a question about 'me' has no record to answer from.",
                                  f"Create the principal's person record: {PERSON_MINT}, then set "
                                  f"principal_uid: '{human_uids[0]}' in it."))
        matches = [Match(uid=p.uid, name=p.name, kind=p.type,
                         basis=f"principal_uid names {p.fm.get('principal_uid')}",
                         not_to_be_confused_with=_strings(p.fm.get("not_to_be_confused_with")))
                   for p in persons]
        answer = Resolution(query="me", status=MATCH if len(matches) == 1 else AMBIGUOUS,
                            basis=PRINCIPAL_BASIS, matches=matches, excluded=archived_links)
        self._apply_shared(answer, [("dest", p.uid) for p in persons])
        answer.caveats = self.corpus.stale_caveats([m.uid for m in answer.matches] + human_uids)
        return answer


def resolve(corpus, query) -> Resolution:
    return Resolver(corpus).resolve(query)


def resolve_principal(corpus) -> Resolution:
    return Resolver(corpus).principal()
