"""
What GET /api/applications/page answers for a list of rows, in the browser tests (docs/architecture.md §6, Proof, the
new interface: The harness; issue 1817): `h.answer("GET", PAGE, paged(rows))` finds, orders, counts and pages `rows`, in
the shape of ui/sample/applications.json, by each request's query, as the route does over the database
(tests/test_applications_page.py holds the route itself).
"""

from jobagent import db
from jobagent.api import is_filled

PAGE = "/api/applications/page"


def paged(rows: list[dict]):
    """The reply to a request's query, a function of it for the harness."""
    def reply(query: dict) -> dict:
        words, size = query.get("q", "").lower().split(), int(query.get("size", 25))
        found = [r for r in rows if all(w in f"{r['company'] or ''} {r['title'] or ''}".lower() for w in words)]
        sent = sorted((r for r in found if r["submitted_at"]), key=lambda r: (r["submitted_at"], r["id"]), reverse=True)
        counts = {o: sum(r["outcome"] == o for r in sent) for o in db.OUTCOMES}
        kept = [r for r in sent if query.get("outcome") in (None, r["outcome"])]
        sort, down = query.get("sort", "sent"), query.get("dir", "desc") == "desc"
        if sort == "sent":
            kept = kept if down else kept[::-1]
        elif sort == "outcome":
            kept.sort(key=lambda r: db.OUTCOMES.index(r["outcome"]) * (-1 if down else 1))
        else:
            named = [r for r in kept if db.name_order(r[sort])]
            order = sorted({db.name_order(r[sort]) for r in named}, reverse=down)
            named.sort(key=lambda r: order.index(db.name_order(r[sort])))
            kept = named + [r for r in kept if not db.name_order(r[sort])]
        pages = max(1, -(-len(kept) // size))
        at = min(int(query.get("page", 1)), pages)
        return {"sent": kept[(at - 1) * size:at * size], "total": len(kept), "page": at, "pages": pages, "size": size,
                "sent_total": sum(r["submitted_at"] is not None for r in rows), "counts": counts,
                "filled": [r for r in found if is_filled(r)],
                "opened": next((r for r in rows if str(r["id"]) == query.get("open")), None)}
    return reply
