"""Krov AI's knowledge: the Krov WorkAgent guide, split into topics, with keyword search.

Plain keyword scoring (BM25) keeps answers fast on a local model: only the two or three
most relevant topics are put in front of it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

GUIDE = Path(__file__).with_name("guide.md")

_WORD = re.compile(r"[a-z0-9]+")
_STOP = set(
    "a an and are as at be by can do does for from how i in is it its me my of on or the"
    " this to what when where which who why will with you your we our".split()
)
# Everyday words people use for the app's terms.
_SYNONYMS = {
    "ap": "bills payable vendor",
    "ar": "invoices receivable customer",
    "bill": "bills payable",
    "bills": "payable",
    "invoice": "invoices receivable",
    "pay": "payment payroll",
    "paycheck": "payroll",
    "salary": "payroll",
    "wages": "payroll",
    "employee": "employees payroll worker",
    "staff": "employees",
    "stock": "inventory",
    "sku": "inventory products",
    "package": "shipments tracking",
    "tracking": "shipments",
    "ship": "shipments",
    "bank": "banking statement",
    "cash": "bank balance",
    "statement": "bank import",
    "csv": "import files",
    "upload": "files",
    "2fa": "two-step authenticator",
    "mfa": "two-step authenticator",
    "authenticator": "two-step",
    "login": "sign signing",
    "password": "sign signing",
    "price": "billing cost",
    "pricing": "billing cost",
    "cost": "billing",
    "fda": "part 11 compliance",
    "journal": "accounting ledger",
    "ledger": "accounting",
    "gl": "accounting ledger",
    "sales": "orders customers",
    "crm": "customers deals leads",
    "approve": "approvals",
    "role": "users permissions",
    "user": "users roles",
    "hide": "customize",
    "show": "customize",
    "demo": "demo company",
    "ai": "krov assistant",
    "changed": "audit trail history",
    "history": "audit trail",
    "deleted": "audit trail",
    "log": "audit trail",
}


@dataclass(frozen=True)
class Topic:
    title: str
    text: str
    words: tuple[str, ...]


def _stem(word: str) -> str:
    # Plurals and simple endings match their base word ("balances" ~ "balance").
    for ending in ("ies", "es", "s"):
        if len(word) > 4 and word.endswith(ending) and not word.endswith("ss"):
            return word[: -len(ending)] + ("y" if ending == "ies" else "")
    return word


def _tokens(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP]


def _expand(words: list[str]) -> list[str]:
    out = list(words)
    for w in words:
        out.extend(_SYNONYMS.get(w, "").split())
    return out


@lru_cache(maxsize=1)
def topics() -> tuple[Topic, ...]:
    found: list[Topic] = []
    for block in GUIDE.read_text(encoding="utf-8").split("\n## ")[1:]:
        title, _, body = block.partition("\n")
        body = " ".join(body.split())
        # Titles count double: they say what the topic is about.
        found.append(Topic(title.strip(), body, tuple(_tokens(title) * 2 + _tokens(body))))
    return tuple(found)


def search(question: str, limit: int = 3) -> list[Topic]:
    """The topics that best match a question (BM25)."""
    all_topics = topics()
    query = set(_expand(_tokens(question)))
    if not query:
        return []
    n = len(all_topics)
    avg = sum(len(t.words) for t in all_topics) / max(n, 1)
    df = {w: sum(1 for t in all_topics if w in t.words) for w in query}
    scored: list[tuple[float, Topic]] = []
    for t in all_topics:
        score = 0.0
        length = len(t.words)
        for w in query:
            tf = t.words.count(w)
            if not tf or not df[w]:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * length / avg))
        if score > 0:
            scored.append((score, t))
    scored.sort(key=lambda s: -s[0])
    if not scored:
        return []
    best = scored[0][0]
    # Keep close runners-up only: fewer words in front of the model, faster answers.
    return [t for s, t in scored[:limit] if s >= best * 0.45]


def public_guide() -> str:
    """The whole guide as plain text (for the website assistant)."""
    return "\n\n".join(f"## {t.title}\n{t.text}" for t in topics())
