"""Replay a baseline and a candidate recommendation rule over one fixed cohort.

The cohort keeps the customers' measurements and query minute as they were when
the counter asked.  The replay always reads the inventory snapshot of one
published release, so both rules see exactly the same input.

A case is classified as:

* ``tie``     – the first choice is identical under both rules; a changed first
                choice where both gloves were tried and fitted equally well.
* ``win``     – the candidate recommends a different glove and the customer
                tried both, the candidate glove fitted and the baseline did not.
* ``loss``    – the mirror image of ``win``.
* ``unknown`` – measurements are missing/invalid, either rule has no first
                choice, the changed pair was not tried in person, or a try-on
                exists without a fit conclusion.

No trial fact is ever inferred.  A trial record only counts once it names the
customer and the glove and states a boolean fit; ``None`` means "tried, but no
conclusion".
"""

from .engine import evaluate


def _presence(query):
    return (any(query.get(name) is not None for name in ("palm_mm", "palm_cm")),
            any(query.get(name) is not None for name in ("hand_mm", "hand_cm")))


def _top(query, records, policy):
    try:
        result = evaluate(query, records, policy, {})
    except (ValueError, TypeError, KeyError, OverflowError):
        return None, "invalid_measurement"
    items = result["items"]
    return (items[0]["id"] if items else None), None


def _trials(trials, cutoff=None):
    latest = {}
    for row in trials:
        if cutoff is not None and row["event"] > cutoff:
            continue
        latest[(row["customer"], row["glove"])] = row["fit"]
    return latest


def classify(query, base_policy, candidate_policy, records, latest, customer):
    palm, hand = _presence(query)
    if not palm or not hand:
        return {"customer": customer, "base_top": None, "candidate_top": None,
                "verdict": "unknown", "reason": "missing_measurement"}
    base_top, base_error = _top(query, records, base_policy)
    candidate_top, candidate_error = _top(query, records, candidate_policy)
    case = {"customer": customer, "base_top": base_top, "candidate_top": candidate_top}
    if base_error or candidate_error:
        return {**case, "verdict": "unknown", "reason": "invalid_measurement"}
    if base_top == candidate_top:
        # "Same first choice is a tie", including two empty result lists: neither
        # rule moved the first choice, so the new rule is not shown to fit better.
        return {**case, "verdict": "tie", "reason": "same_first_choice"}
    if base_top is None or candidate_top is None:
        return {**case, "verdict": "unknown", "reason": "no_recommendation"}
    if (customer, base_top) not in latest or (customer, candidate_top) not in latest:
        return {**case, "verdict": "unknown", "reason": "not_tried"}
    base_fit = latest[(customer, base_top)]
    candidate_fit = latest[(customer, candidate_top)]
    if base_fit is None or candidate_fit is None:
        return {**case, "verdict": "unknown", "reason": "no_conclusion",
                "base_fit": base_fit, "candidate_fit": candidate_fit}
    if candidate_fit and not base_fit:
        verdict = "win"
    elif base_fit and not candidate_fit:
        verdict = "loss"
    else:
        verdict = "tie"
    return {**case, "verdict": verdict, "reason": "both_tried",
            "base_fit": base_fit, "candidate_fit": candidate_fit}


def replay(members, trials, records, base_policy, candidate_policy, cutoff=None):
    latest = _trials(trials, cutoff)
    cases = []
    for member in sorted(members, key=lambda item: item["customer"]):
        cases.append(classify(member["query"], base_policy, candidate_policy,
                              records, latest, member["customer"]))
    counts = {"win": 0, "loss": 0, "tie": 0, "unknown": 0}
    for case in cases:
        counts[case["verdict"]] += 1
    return {"trial_high_water": cutoff, "counts": counts, "cases": cases}
