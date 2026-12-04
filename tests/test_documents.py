from collections import Counter
from pathlib import Path

from novaops import config
from retrieval.documents import chunk_document, chunk_documents, load_documents, parse_frontmatter

FIXTURES = Path(__file__).parent / "fixtures" / "documents"


def test_parse_frontmatter_roundtrip():
    meta, body = parse_frontmatter("---\naudience: manager\ncorpus: x\n---\n\n# T\n\nbody")
    assert meta == {"audience": "manager", "corpus": "x"}
    assert body.startswith("# T")
    assert parse_frontmatter("# No front matter") == ({}, "# No front matter")


def test_real_corpus_shape():
    docs = load_documents(config.DOCUMENTS_DIR)
    assert len(docs) == 102
    by_aud = Counter(d.audience for d in docs)
    assert by_aud == {"all": 85, "manager": 17}
    assert {d.collection for d in docs if d.audience == "manager"} == {"manager_playbook"}
    assert all(d.audience == "all" for d in docs if d.collection == "handbook")
    assert all(d.source.startswith("documents/") and d.source.endswith(".md") for d in docs)


def test_every_manager_chunk_keeps_its_audience():
    docs = load_documents(config.DOCUMENTS_DIR)
    chunks = chunk_documents(docs)
    pb = [c for c in chunks if c.collection == "manager_playbook"]
    assert pb and all(c.audience == "manager" for c in pb)
    assert all(c.audience == "all" for c in chunks if c.collection != "manager_playbook")


def test_sections_become_chunks_with_headings():
    docs = {d.source: d for d in load_documents(config.DOCUMENTS_DIR)}
    webex = chunk_document(docs["documents/contracts/webex_vendor_agreement.md"])
    sections = {c.section for c in webex}
    assert {"Support SLA", "Webex Seat Limit Exception"} <= sections
    assert all(c.text.startswith(c.title) for c in webex)

    memo = chunk_document(docs["documents/internal_memos/saas_renewal_freeze_q3.md"])
    assert len(memo) == 1 and memo[0].section == ""


def test_inline_dates_are_picked_up():
    docs = {d.source: d for d in load_documents(FIXTURES)}
    assert docs["documents/policies/equipment_policy.md"].last_updated == "2026-06-01"
    assert docs["documents/it_kb/webex_login_issue.md"].last_updated == "2026-06-20"
    assert docs["documents/internal_memos/remote_equipment_budget_update.md"].last_updated == "2026-06-15"
    assert docs["documents/handbook/time-off.md"].last_updated == "2025-01-10"
    assert docs["documents/handbook/time-off.md"].title == "Time Off"
