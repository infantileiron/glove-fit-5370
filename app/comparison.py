"""Trial records, rule replays and signed conclusions.

The classification itself lives in :mod:`app.domain.comparison`.  This module
owns the persistence around it: append-only trial records (a supplementary
try-on may arrive long after the counter asked), the cohort and release each
replay is bound to, and the signed conclusion the counter must be able to
reproduce exactly.

Lifecycle:

* ``record_trial`` appends a try-on fact.  If it belongs to a cohort with a
  signed conclusion and the win/loss/unknown counts move, that conclusion is
  invalidated so a rule cannot be enabled from stale numbers.
* ``compare_rules`` replays the two revisions over the cohort, the query
  minutes and one published inventory snapshot.  It reads all trials up to the
  current high-water mark, so late records count.
* ``sign_comparison`` fixes the trial high-water mark and stores the counts and
  per-case verdicts under a signature.
* ``verify_comparison`` reproduces the signed result at that fixed mark and
  separately shows the current counts with later trials folded in.
"""

from app import policies, releases
from app.domain.comparison import replay
from app.errors import BusinessError, Conflict, Missing
from app.jsoncodec import digest, dump, integer as json_integer, load, object_value, text

MAX_MEMBERS = 500
MAX_TRIAL_GLOVE = 80
DECIDING = ("win", "loss", "unknown")


def _member(raw, seen):
    item = object_value(raw, "cohort member")
    customer = text(item.get("customer"), "customer", 80)
    if customer in seen:
        raise BusinessError("Cohort members must name distinct customers", details={"customer": customer})
    seen.add(customer)
    query = object_value(item.get("query"), "query")
    if "minute" not in query:
        raise BusinessError("Each cohort query needs the minute it was asked", details={"customer": customer})
    json_integer(query["minute"], "minute", 0, 1_000_000)
    if len(dump(query).encode("utf-8")) > 16000:
        raise BusinessError("Cohort query exceeds its size limit", details={"customer": customer})
    return {"customer": customer, "query": query}


def _cohort(raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_MEMBERS:
        raise BusinessError(f"Supply between 1 and {MAX_MEMBERS} cohort members")
    seen = set()
    return [_member(item, seen) for item in raw]


def _revisions(payload, db):
    current = releases.active(db)
    base = payload.get("base_revision")
    if base is None:
        if current is None:
            raise Missing("Publish a catalog before replaying rules")
        base = current["revision"]
    base = json_integer(base, "base_revision", 1)
    candidate = json_integer(payload.get("candidate_revision"), "candidate_revision", 1)
    if digest(policies.get(db, base)) == digest(policies.get(db, candidate)):
        raise BusinessError("The two revisions describe the same rule")
    return base, candidate


def _snapshot(db, payload):
    if payload.get("generation") is None:
        release = releases.active(db)
        if release is None:
            raise Missing("Publish a catalog before replaying rules")
    else:
        release = releases.get_release(db, json_integer(payload["generation"], "generation", 1))
    return release, [body for _, _, body in releases.checked_snapshot(db, release)]


def _trial_rows(db, cutoff=None):
    sql = "SELECT event,customer,glove,fit FROM trials"
    if cutoff is not None:
        sql += " WHERE event<=?"
        rows = db.execute(sql + " ORDER BY event", (cutoff,))
    else:
        rows = db.execute(sql + " ORDER BY event")
    return [{"event": row["event"], "customer": row["customer"], "glove": row["glove"],
             "fit": None if row["fit"] is None else bool(row["fit"])} for row in rows]


def _high_water(db):
    return db.execute("SELECT COALESCE(MAX(event), 0) FROM trials").fetchone()[0]


def _replay(db, base, candidate, release, records, members, cutoff):
    return replay(members, _trial_rows(db, cutoff), records,
                  policies.get(db, base), policies.get(db, candidate), cutoff)


def _signature(base, candidate, release, cutoff, counts, cases):
    return digest({"base_revision": base, "candidate_revision": candidate,
                   "generation": release["generation"], "snapshot": release["checksum"],
                   "trial_high_water": cutoff, "counts": counts, "cases": cases})


def _result(base, candidate, release, cutoff, result):
    return {"base_revision": base, "candidate_revision": candidate,
            "generation": release["generation"], "snapshot": release["checksum"],
            "trial_high_water": cutoff, "counts": result["counts"], "cases": result["cases"]}


def record_trial(db, actor, payload):
    payload = object_value(payload, "trial")
    customer = text(payload.get("customer"), "customer", 80)
    glove = text(payload.get("glove"), "glove", MAX_TRIAL_GLOVE)
    fit = payload.get("fit")
    if fit is not None and type(fit) is not bool:
        raise BusinessError("fit must be true, false or null when the conclusion is missing")
    event = db.execute("INSERT INTO trials(customer,glove,fit,actor) VALUES (?,?,?,?)",
                       (customer, glove, None if fit is None else int(fit), actor)).lastrowid
    invalidated = _revalidate(db, customer)
    return {"trial": event, "customer": customer, "glove": glove, "fit": fit,
            "trial_high_water": _high_water(db), "invalidated": invalidated}


def compare_rules(db, payload):
    payload = object_value(payload, "comparison")
    if payload.get("comparison_id") is not None:
        return _review(db, json_integer(payload["comparison_id"], "comparison_id", 1))
    base, candidate = _revisions(payload, db)
    release, records = _snapshot(db, payload)
    members = _cohort(payload.get("members"))
    cutoff = _high_water(db)
    return _result(base, candidate, release, cutoff,
                   _replay(db, base, candidate, release, records, members, cutoff))


def _stored(db, identifier):
    row = db.execute("SELECT * FROM comparisons WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise Missing("Signed comparison does not exist")
    release = releases.get_release(db, row["generation"])
    if row["snapshot"] != release["checksum"]:
        raise Conflict("Signed comparison no longer matches its published snapshot",
                       details={"generation": row["generation"]})
    records = [body for _, _, body in releases.checked_snapshot(db, release)]
    return row, release, records


def _review(db, identifier):
    row, release, records = _stored(db, identifier)
    members = load(row["members"])
    signed = _replay(db, row["base_revision"], row["candidate_revision"], release, records,
                     members, row["trial_high_water"])
    current = _replay(db, row["base_revision"], row["candidate_revision"], release, records,
                      members, _high_water(db))
    stored_counts, stored_cases = load(row["counts"]), load(row["cases"])
    reproduced = _signature(row["base_revision"], row["candidate_revision"], release,
                            row["trial_high_water"], signed["counts"], signed["cases"])
    changed = sorted(key for key in ("win", "loss", "tie", "unknown")
                     if current["counts"][key] != stored_counts[key])
    deciding = any(current["counts"][key] != stored_counts[key] for key in DECIDING)
    return {"comparison_id": identifier, "base_revision": row["base_revision"],
            "candidate_revision": row["candidate_revision"], "generation": row["generation"],
            "snapshot": row["snapshot"], "signed_high_water": row["trial_high_water"],
            "trial_high_water": _high_water(db), "stored_counts": stored_counts,
            "signed_cases": stored_cases, "reproduced_counts": signed["counts"],
            "counts": current["counts"], "cases": current["cases"],
            "reproduced": reproduced == row["signature"], "changed": changed,
            "valid": row["invalidated"] == 0 and not deciding and reproduced == row["signature"]}


def sign_comparison(db, actor, payload):
    payload = object_value(payload, "comparison")
    base, candidate = _revisions(payload, db)
    release, records = _snapshot(db, payload)
    members = _cohort(payload.get("members"))
    cutoff = _high_water(db)
    result = _result(base, candidate, release, cutoff,
                     _replay(db, base, candidate, release, records, members, cutoff))
    expected = payload.get("expected_counts")
    if expected is not None:
        expected = object_value(expected, "expected_counts")
        for key in ("win", "loss", "tie", "unknown"):
            if json_integer(expected.get(key, 0), key, 0) != result["counts"][key]:
                raise Conflict("Trial records changed after the counts were reviewed",
                               details={"counts": result["counts"]})
    signature = _signature(base, candidate, release, cutoff, result["counts"], result["cases"])
    identifier = db.execute(
        "INSERT INTO comparisons(actor,base_revision,candidate_revision,generation,snapshot,"
        "trial_high_water,counts,members,cases,expected_counts,signature,invalidated) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,0)",
        (actor, base, candidate, release["generation"], release["checksum"], cutoff,
         dump(result["counts"]), dump(members), dump(result["cases"]),
         dump(expected) if expected is not None else None, signature)
    ).lastrowid
    return {"comparison_id": identifier, **result, "signature": signature,
            "signed_by": actor, "valid": True}


def verify_comparison(db, payload):
    payload = object_value(payload, "verification")
    identifier = json_integer(payload.get("comparison_id"), "comparison_id", 1)
    row, release, _ = _stored(db, identifier)
    stored_counts, stored_cases = load(row["counts"]), load(row["cases"])
    # The stored conclusion must still match its own signature, otherwise it was
    # edited in place and no longer reproduces the signed result.
    tampered = _signature(row["base_revision"], row["candidate_revision"], release,
                          row["trial_high_water"], stored_counts, stored_cases) != row["signature"]
    report = _review(db, identifier)
    report["signature_matches"] = not tampered
    report["valid"] = report["valid"] and not tampered
    return report


def _revalidate(db, customer):
    """Invalidate signed conclusions whose win/loss/unknown counts moved."""
    invalidated = []
    for row in db.execute("SELECT * FROM comparisons WHERE invalidated=0").fetchall():
        if customer not in {member["customer"] for member in load(row["members"])}:
            continue
        release = releases.get_release(db, row["generation"])
        if row["snapshot"] != release["checksum"]:
            continue
        records = [body for _, _, body in releases.checked_snapshot(db, release)]
        current = _replay(db, row["base_revision"], row["candidate_revision"], release, records,
                          load(row["members"]), _high_water(db))
        stored = load(row["counts"])
        if any(current["counts"][key] != stored[key] for key in DECIDING):
            db.execute("UPDATE comparisons SET invalidated=1, invalidated_at=?, current_counts=? WHERE id=?",
                       (_high_water(db), dump(current["counts"]), row["id"]))
            invalidated.append(row["id"])
    return invalidated


def publish_gate(db, revision):
    """A conclusion invalidated by later trials pauses enabling that rule."""
    active = releases.active(db)
    if active is not None and active["revision"] == revision:
        return
    row = db.execute("SELECT * FROM comparisons WHERE candidate_revision=? ORDER BY id DESC LIMIT 1",
                     (revision,)).fetchone()
    if row is not None and row["invalidated"]:
        raise Conflict("The signed comparison for this rule was invalidated by later trial records; "
                       "recompute and sign again before enabling it",
                       details={"comparison_id": row["id"],
                                "counts": load(row["current_counts"]) if row["current_counts"] else None})
