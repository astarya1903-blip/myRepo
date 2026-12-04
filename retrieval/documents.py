"""Load the corpus and cut it into citable chunks, keeping the metadata the filter needs.

From Lesson 7's ingest: parse_frontmatter and the 250/50-word window. New here: a chunk is a
`##` section, because the golden retrieval expectations name sections ("Support SLA",
"Webex Seat Limit Exception") and a citation that names the section is one a reader can check.

Metadata rule (spec §12): `audience` comes from front matter; a document without one is
`all`, meaning unrestricted. Only manager_playbook/ carries `manager`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from novaops import config

CHUNK_WORDS = 250
OVERLAP_WORDS = 50
SECTION_MAX_WORDS = 300  # a section longer than this is windowed; shorter stays whole

_INLINE_DATE = re.compile(
    r"^(?:Last updated|Effective date|Date|contract_start_date):\s*(\d{4}-\d{2}-\d{2})", re.M
)


@dataclass
class Document:
    source: str          # repo-relative, e.g. documents/policies/equipment_policy.md
    collection: str
    title: str
    audience: str
    last_updated: str | None
    body: str
    meta: dict = field(default_factory=dict)


@dataclass
class Chunk:
    source: str
    collection: str
    title: str
    section: str
    audience: str
    last_updated: str | None
    text: str
    ordinal: int

    def record(self) -> dict:
        return self.__dict__.copy()


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split a leading `--- key: value ---` block from the body (Lesson 7, verbatim logic)."""
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text
    meta: dict = {}
    for line in parts[1].strip().splitlines():
        key, sep, value = line.partition(":")
        if sep:
            meta[key.strip()] = value.strip()
    return meta, parts[2].lstrip("\n")


def _title(body: str, fallback: str) -> str:
    m = re.search(r"^#\s+(.+)$", body, re.M)
    return m.group(1).strip() if m else fallback


def load_document(path: Path, documents_dir: Path) -> Document:
    text = path.read_text(encoding="utf-8")
    meta, body = parse_frontmatter(text)
    collection = path.parent.name
    inline = _INLINE_DATE.search(body)
    return Document(
        source=f"documents/{path.relative_to(documents_dir).as_posix()}",
        collection=meta.get("corpus", collection),
        title=_title(body, path.stem.replace("_", " ")),
        audience=meta.get("audience", "all"),
        last_updated=meta.get("last_updated") or (inline.group(1) if inline else None),
        body=body,
        meta=meta,
    )


def load_documents(documents_dir: Path | None = None) -> list[Document]:
    d = documents_dir or config.DOCUMENTS_DIR
    paths = sorted(p for p in d.glob("*/*.md"))
    return [load_document(p, d) for p in paths]


def _windows(words: list[str]) -> list[str]:
    step = CHUNK_WORDS - OVERLAP_WORDS
    return [" ".join(words[i : i + CHUNK_WORDS]) for i in range(0, max(len(words), 1), step)]


def _sections(body: str) -> list[tuple[str, str]]:
    """[(heading, text)] split at `## `; text before the first `##` keeps heading ''."""
    parts = re.split(r"^##\s+", body, flags=re.M)
    out: list[tuple[str, str]] = []
    lead = parts[0]
    # Drop the H1 line from the lead; it is carried separately as the title.
    lead = re.sub(r"^#\s+.+$", "", lead, count=1, flags=re.M).strip()
    if lead:
        out.append(("", lead))
    for part in parts[1:]:
        heading, _, text = part.partition("\n")
        out.append((heading.strip(), text.strip()))
    return out


def chunk_document(doc: Document) -> list[Chunk]:
    chunks: list[Chunk] = []
    for heading, text in _sections(doc.body):
        if not text:
            continue
        words = text.split()
        pieces = _windows(words) if len(words) > SECTION_MAX_WORDS else [" ".join(words)]
        for piece in pieces:
            label = f"{doc.title} — {heading}" if heading else doc.title
            chunks.append(
                Chunk(
                    source=doc.source,
                    collection=doc.collection,
                    title=doc.title,
                    section=heading,
                    audience=doc.audience,
                    last_updated=doc.last_updated,
                    text=f"{label}\n\n{piece}",
                    ordinal=len(chunks),
                )
            )
    return chunks


def chunk_documents(docs: list[Document]) -> list[Chunk]:
    return [c for d in docs for c in chunk_document(d)]
