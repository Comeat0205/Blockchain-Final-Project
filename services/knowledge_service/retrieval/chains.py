"""Evidence paths use only literal spans from the current verified snapshot."""

from dataclasses import dataclass
import json
import re
from typing import Sequence

from contracts.models import EvidenceRef, VerifiedEvidence
from .generation import prepare


@dataclass(frozen=True)
class Hop:
    subject: str
    relation: str
    target: str
    ref: EvidenceRef
    quote: str


@dataclass(frozen=True)
class Path:
    revision: int
    mode: str
    question: str
    hops: tuple[Hop, ...]

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(h.ref.chunk_id for h in self.hops))

    @property
    def answer(self) -> str:
        return self.hops[-1].target


@dataclass(frozen=True)
class Check:
    status: str
    path: Path | None = None
    missing: str = ""


def _align_root(root: str, relation: str, facts: list) -> str:
    """Separate a duplicated first relation only when the quote supports the split."""
    if not root.endswith(relation):
        return root
    entity = root.removesuffix(relation).removesuffix("的").strip()
    if not entity:
        return root

    repairs = []
    supported = False
    for fact in facts:
        if not isinstance(fact, dict) or fact.get("relation") != relation:
            continue
        subject, quote = fact.get("subject"), fact.get("quote")
        if not isinstance(quote, str):
            continue
        if subject == entity and entity in quote:
            supported = True
        elif subject == root:
            # Preserve an explicitly quoted full name. For a merged subject,
            # require a grammatical boundary, never just a shared prefix.
            if root in quote or not quote.startswith((entity + "由", entity + "是", entity + "为")):
                return root
            repairs.append(fact)

    for fact in repairs:
        fact["subject"] = entity
    return entity if supported or repairs else root


def resolve(question: str, evidence: Sequence[VerifiedEvidence], raw: str,
            previous: Path | None = None, limit: int = 20) -> Check:
    """Resolve a functional relation sequence. Multiple targets mean ambiguity."""
    items = prepare(evidence)
    if not items:
        return Check("insufficient")
    revision, mode = items[0].ledger_revision, items[0].mode
    if previous and (not previous.hops or previous.question != question or previous.mode != mode):
        raise ValueError("cannot compare different questions or ledger modes")
    try:
        data = json.loads(raw)
    except (RecursionError, json.JSONDecodeError):
        return Check("invalid")
    if not isinstance(data, dict):
        return Check("invalid")
    if data.get("kind") == "other" and not previous:
        return Check("other")
    if data.get("kind") != "chain":
        return Check("insufficient")
    root, steps, facts = (data.get(k) for k in ("root", "steps", "facts"))
    if (not isinstance(root, str) or not root.strip() or root not in question
            or not isinstance(steps, list) or not 2 <= len(steps) <= 6
            or not all(isinstance(x, str) and x.strip() for x in steps)
            or not isinstance(facts, list) or len(facts) > 200):
        return Check("invalid")
    root = _align_root(root, steps[0], facts)
    if previous and (previous.hops[0].subject != root or
                     [h.relation for h in previous.hops] != steps):
        return Check("invalid")

    graph: dict[tuple[str, str], list[Hop]] = {}
    # A replacement must not rely on a missing version of the old proof.
    selected_keys = {item.record.key for item in items}
    absent_old = {h.ref.key for h in previous.hops} - selected_keys if previous else set()
    for fact in facts:
        if not isinstance(fact, dict):
            return Check("invalid")
        i = fact.get("id")
        if type(i) is not int or not 1 <= i <= len(items):
            return Check("invalid")
        a, r, b, quote = (fact.get(k) for k in ("subject", "relation", "target", "quote"))
        if not all(isinstance(v, str) and v.strip() for v in (a, r, b, quote)):
            return Check("invalid")
        item = items[i - 1]
        if (re.search(r"[\[\]【】［］]|:v\d+:b", b) or quote not in item.chunk.text or a not in quote or b not in quote or r not in steps
                or re.search(r"拟将|计划|尚未|不再|并非|暂未|未确定|将于|取消", quote)):
            return Check("invalid")
        if absent_old.intersection(item.record.depends_on):
            continue
        graph.setdefault((a, r), []).append(Hop(a, r, b, item.chunk.ref, quote))

    subject = root
    options = []
    for relation in steps:
        choices = graph.get((subject, relation), [])
        if not choices:
            return Check("insufficient", missing=f"{subject} → {relation}")
        if len({hop.target for hop in choices}) != 1:
            return Check("conflict")
        options.append(choices)
        subject = choices[0].target

    # Prefer the original proof when every hop is still present and reverified.
    if previous and len(previous.ids) <= limit and all(
        old in choices for old, choices in zip(previous.hops, options)
    ):
        return Check("valid", Path(revision, mode, question, previous.hops))

    # Minimum set cover over <=6 relations, with input order as the tie-breaker.
    masks = {}
    for choices in options:
        for hop in choices:
            masks[hop.ref] = 0
    for n, choices in enumerate(options):
        for hop in choices:
            masks[hop.ref] |= 1 << n
    best = {0: ()}
    for item in items:
        ref = item.chunk.ref
        for mask, refs in list(best.items()):
            new = mask | masks.get(ref, 0)
            if len(refs) < limit and (new not in best or len(best[new]) > len(refs) + 1):
                best[new] = refs + (ref,)
    selected = best.get((1 << len(options)) - 1)
    if not selected:
        return Check("insufficient", missing="citation budget")
    chosen = tuple(next(h for h in choices if h.ref in selected) for choices in options)
    path = Path(revision, mode, question, chosen)
    if previous is None:
        return Check("complete", path)
    return Check("recoverable" if path.answer == previous.answer else "changed", path)


# Require a number for a room and keep the literal location for quote validation.
# Without a building name, require the 室 suffix to distinguish bare numbers.
_ROOM_NUMBER = r"[A-Za-z]?\d{1,6}(?:-\d{1,6})?[A-Za-z]?"
_OFFICE_ADDRESS = re.compile(
    rf"(?P<college>\w{{1,24}}学院)办公室位于"
    rf"(?P<location>(?:(?!或|楼)[\w-]){{1,24}}楼(?:[ \t]*{_ROOM_NUMBER}室?)?|{_ROOM_NUMBER}室)"
)


def office_plan(question: str, texts: Sequence[str]) -> str | None:
    """Conservative local grammar for the course-office benchmark."""
    match = re.fullmatch(r"(.+?课程)(?:的)?负责学院(?:的)?办公室(?:在哪里|在哪|位于哪里)[?？]?", question.strip())
    if not match:
        return None
    root = match[1]
    steps = ["负责学院", "办公室位置"]
    facts = []
    for i, text in enumerate(texts, 1):
        for line in re.split(r"[。；！\n]", text):
            line = line.strip()
            owner = re.fullmatch(re.escape(root) + r"(?:改)?由([\w]{1,24}学院)负责", line)
            address = _OFFICE_ADDRESS.fullmatch(line)
            if owner:
                a, r, b = root, steps[0], owner[1]
            elif address:
                a, r, b = address["college"], steps[1], address["location"]
            else:
                continue
            facts.append(dict(id=i, subject=a, relation=r, target=b, quote=line))
    return json.dumps(dict(kind="chain", root=root, steps=steps, facts=facts), ensure_ascii=False)
