from pathlib import Path

import pytest

from retrieval import filters
from retrieval.documents import chunk_documents, load_documents
from retrieval.ingest import build_indexes
from retrieval.search import Retriever
from tests.fakes import FakeEmbedder

FIXTURES = Path(__file__).parent / "fixtures" / "documents"


@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    out = tmp_path_factory.mktemp("index")
    embed = FakeEmbedder()
    build_indexes(FIXTURES, out, embed)
    r = Retriever(embed, out)
    assert set(r.warm()) == {"handbook", "manager_playbook", "policies", "it_kb", "internal_memos"}
    return r


def test_allowed_collections_rule():
    auds = {"handbook": {"all"}, "manager_playbook": {"manager"}, "policies": {"all"}}
    assert filters.allowed_collections({"all"}, auds) == ["handbook", "policies"]
    assert filters.allowed_collections({"all", "manager"}, auds) == ["handbook", "manager_playbook", "policies"]
    # A caller holding only `manager` still sees unrestricted content.
    assert filters.allowed_collections({"manager"}, auds) == ["handbook", "manager_playbook", "policies"]


def test_non_manager_never_sees_playbook_even_when_it_is_nearest(retriever):
    q = "manager one-on-one meeting with each report cadence"
    as_manager = retriever.retrieve(q, {"all", "manager"}, k=3)
    assert as_manager[0].citation.collection == "manager_playbook"

    as_employee = retriever.retrieve(q, {"all"}, k=3)
    assert as_employee  # still answers from what is allowed
    assert all(c.citation.collection != "manager_playbook" for c in as_employee)
    assert all(c.citation.audience == "all" for c in as_employee)


def test_requesting_the_restricted_collection_narrows_not_widens(retriever):
    assert retriever.retrieve("one-on-one", {"all"}, k=3, collections=["manager_playbook"]) == []
    hits = retriever.retrieve("one-on-one", {"all", "manager"}, k=3, collections=["manager_playbook"])
    assert hits and all(c.citation.collection == "manager_playbook" for c in hits)


def test_unlabelled_collections_are_unrestricted(retriever):
    hits = retriever.retrieve("remote equipment budget monitor", {"all"}, k=4)
    sources = {c.citation.source for c in hits}
    assert "documents/policies/equipment_policy.md" in sources
    assert "documents/internal_memos/remote_equipment_budget_update.md" in sources
    top = hits[0]
    assert top.citation.label().startswith("documents/")
    assert top.score > 0


def test_fixture_chunks_carry_sections():
    chunks = chunk_documents(load_documents(FIXTURES))
    # The lead block (inline metadata lines before the first ##) is its own chunk with section "".
    assert {c.section for c in chunks if c.collection == "it_kb"} == {"", "Symptoms", "First-line Troubleshooting"}
