"""Versioned plain-text ingestion and bounded lexical passage retrieval."""

import math
import re
import unicodedata
from collections import Counter
from datetime import date
from hashlib import sha256
from typing import Literal

from pydantic import Field, field_validator

from app.incidents.models import Title, clean
from app.telemetry.models import Model, Name, redact

Method = Literal["tfidf", "bm25"]
WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset("the a an and or of in to for at by on is are it from with as".split())


class Document(Model):
    title: Title
    service: Name
    category: Literal["runbook", "procedure", "service-guide", "postmortem"]
    tags: list[Name] = Field(default_factory=list, max_length=8)
    owner: Title
    reviewed: date
    body: str = Field(min_length=12, max_length=6000)

    @field_validator("body")
    @classmethod
    def normalize(cls, value: str) -> str:
        value = unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n"))
        if len(value.encode()) > 8192 or any(
            unicodedata.category(c).startswith("C") and c not in "\n\t" for c in value
        ):
            raise ValueError("Expected bounded plain text")
        lines = [" ".join(line.split()) for line in value.split("\n")]
        value = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
        if len(value) < 12 or len(lines) > 128 or any(len(word) > 180 for word in value.split()):
            raise ValueError("Document exceeds processing limits")
        clean(value)
        chunks(value)
        return value


class Passage(Model):
    section: str
    start: int
    end: int
    excerpt: str


class Hit(Passage):
    doc_id: str
    title: str
    version: int
    service: str
    score: float = 0

    @property
    def citation(self) -> str:
        return f"book/{self.doc_id}/{self.version}/{self.start}-{self.end}"


def chunks(body: str) -> list[Passage]:
    section = "Procedure"
    pieces: list[Passage] = []
    # Offsets are Unicode code points into the canonical revision, including newlines.
    for part in re.finditer(
        r"^#{1,3} .+$|^(?!#{1,3} )[^\n]+(?:\n(?!#{1,3} |\n)[^\n]+)*", body, re.M
    ):
        content = part.group()
        if re.match(r"^#{1,3} ", content):
            section = content.lstrip("# ")[:100]
            continue
        start = part.start()
        while start < part.end():
            end = min(start + 1000, part.end())
            if end < part.end():
                split = body.rfind(" ", start + 1, end)
                if split > start:
                    end = split
            pieces.append(Passage(section=section, start=start, end=end, excerpt=body[start:end]))
            start = end
            while start < part.end() and body[start].isspace():
                start += 1
    if not 1 <= len(pieces) <= 20:
        raise ValueError("Expected one to twenty passages")
    return pieces


def checksum(body: str) -> str:
    return sha256(body.encode()).hexdigest()


def tokens(value: str) -> Counter[str]:
    return Counter(t for t in WORD.findall(value.lower()) if t not in STOP)


def rank(items: list[Hit], query: str, k: int = 3, method: Method = "tfidf") -> list[Hit]:
    q = tokens(redact(query))
    if not items or not q:
        return []
    docs = [tokens(" ".join((x.title, x.service, x.section, x.excerpt))) for x in items]
    df: Counter[str] = Counter()
    for doc in docs:
        df.update(doc.keys())
    n = len(items)
    average = sum(d.total() for d in docs) / n
    idf = {t: math.log((1 + n) / (1 + f)) + 1 for t, f in df.items()}
    qnorm = math.sqrt(sum((count * idf.get(t, 0)) ** 2 for t, count in q.items())) or 1
    scores = []
    for item, d in zip(items, docs, strict=True):
        terms = q.keys() & d.keys()
        if not terms:
            continue
        if method == "bm25":
            length = 1.2 * (0.25 + 0.75 * d.total() / average)
            score = sum(
                math.log1p((n - df[t] + 0.5) / (df[t] + 0.5)) * d[t] * 2.2 / (d[t] + length)
                for t in sorted(terms)
            )
        else:
            norm = math.sqrt(sum((count * idf[t]) ** 2 for t, count in d.items()))
            score = sum(q[t] * d[t] * idf[t] ** 2 for t in sorted(terms)) / (qnorm * norm)
        scores.append(item.model_copy(update={"score": round(score, 8)}))
    seen: set[str] = set()
    hits = []
    for item in sorted(scores, key=lambda x: (-x.score, x.citation)):
        if item.excerpt not in seen:
            hits.append(item)
            seen.add(item.excerpt)
        if len(hits) >= min(max(k, 1), 5):
            break
    return hits
