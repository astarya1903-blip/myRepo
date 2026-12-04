"""Search tools over the permission-filtered retriever.

Every hit carries source, section and audience so the agent can cite without a second lookup.
The two inherited tools search unrestricted collections only and need no caller. The new
`search_documents` covers the whole corpus the caller may see; who the caller is arrives
as an explicit argument that, from Milestone 2 on, the application injects and the model
never sees. The server resolves it to audiences via the data (manager_id), never via a
user_group string.
"""

from __future__ import annotations

from novaops import identity
from mcp_server.app import conn, mcp, retriever

KNOWLEDGE_BASE = ["it_kb"]
HR_DOCUMENTS = ["employment", "internal_memos"]  # Lesson 10's `hr_docs` corpus
UNRESTRICTED = frozenset({"all"})


def _hits(query: str, audiences, k: int, collections=None) -> list[dict]:
    return [
        {
            "source": h.citation.source,
            "section": h.citation.section,
            "collection": h.citation.collection,
            "audience": h.citation.audience,
            "score": h.score,
            "text": h.text,
        }
        for h in retriever().retrieve(query, audiences, k=k, collections=collections)
    ]


@mcp.tool()
def search_knowledge_base(query: str) -> list[dict]:
    """Search the NovaOps IT knowledge base for articles relevant to a question.

    Use this for how-to and troubleshooting questions — password reset, VPN access,
    MFA, laptop provisioning, and the like. Returns the most relevant articles.

    Args:
        query: A natural-language description of the problem or question.
    """
    return _hits(query, UNRESTRICTED, k=4, collections=KNOWLEDGE_BASE)


@mcp.tool()
def search_hr_documents(query: str) -> list[dict]:
    """Search employment documents and internal memos (offer letters, addenda, memos).

    Use this for what was agreed or announced about a specific person or spending
    rule — an offer letter's required systems and equipment, a remote-work addendum,
    or a memo that changed an approval threshold.

    Args:
        query: A natural-language description of what you need to find.
    """
    return _hits(query, UNRESTRICTED, k=4, collections=HR_DOCUMENTS)


@mcp.tool()
def search_documents(query: str, caller_employee_id: str, collections: str = "") -> list[dict]:
    """Search every NovaOps document collection the caller is allowed to read.

    Covers policies, the employee handbook, IT knowledge base, employment documents,
    internal memos, vendor contracts and — for people who manage others — the manager
    playbook. Results carry `source` and `section` for citation. Restricted documents
    are filtered out before search, so a result is always safe to show the caller.

    Args:
        query: A natural-language question.
        caller_employee_id: The employee id of the person asking (set by the application).
        collections: Optional comma-separated subset, e.g. 'policies,internal_memos'.
    """
    audiences = identity.audiences_for(conn(), caller_employee_id)
    subset = [c.strip() for c in collections.split(",") if c.strip()] or None
    return _hits(query, audiences, k=6, collections=subset)
