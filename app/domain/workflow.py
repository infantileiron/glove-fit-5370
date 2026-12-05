import hashlib
import json

from .engine import evaluate
from .features import minute_for, FEATURES, integer, numeric, settings


def certify(target, records, tests, context):
    if not isinstance(tests, list) or not 2 <= len(tests) <= 40:
        raise ValueError("a schema change needs 2–40 fixture cases")
    schema, *_ = settings(target)
    coverage, results = set(), []
    for case in tests:
        if not isinstance(case, dict) or not isinstance(case.get("query"), dict) or "expected_id" not in case:
            raise ValueError("fixture requires a query and expected_id")
        request = case["query"]
        expected = case["expected_id"]
        if expected is not None and not isinstance(expected, str):
            raise ValueError("expected_id needs an inventory ID or null")
        result = evaluate(request, records, target, context)
        normalized = result["metadata"]["normalization"]
        if all(normalized[key] == key for key in FEATURES):
            coverage.add("native")
        if all(normalized[key] == legacy for key, (legacy, _, _) in FEATURES.items()):
            coverage.add("legacy")
        if normalized["liner_mm"] == "default":
            coverage.add("default_liner")
        if normalized["liner_mm"] == "liner_mm":
            coverage.add("explicit_liner")
        actual = result["items"][0]["id"] if result["items"] else None
        results.append({"expected_id": expected, "actual_id": actual, "passed": expected == actual})
    required = {"legacy", "default_liner"} if schema == "cm-v1" else {
        "native", "legacy", "default_liner", "explicit_liner",
    }
    missing = sorted(required - coverage)
    data = {"target": target, "tests": tests, "rows": sorted(records, key=lambda row: row["id"]),
            "minute": minute_for({}, context) if any("minute" not in fixture["query"] for fixture in tests) else None}
    proof = hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()
    return {"feature_schema": schema, "checked": results, "missing_coverage": missing,
            "passed": not missing and all(result["passed"] for result in results), "proof": proof}


def apply(command, payload, records, policy, context):
    if command == "stock_observation":
        old = next((row for row in records if row["id"] == payload.get("id")), None)
        if old is None:
            raise ValueError("unknown glove inventory ID")
        observed = integer(payload.get("observed_minute"), 0, 1000000, "observed_minute")
        now = minute_for(payload, context, observed)
        if observed > now:
            raise ValueError("observation is in the future")
        if observed < old["observed_minute"]:
            return {"response": {"id": old["id"], "status": "older_source_ignored"}}
        patch = {"observed_minute": observed, "stock": integer(payload.get("stock"), 0, 1000, "stock"),
                 "palm_mm": numeric(payload.get("palm_mm"), 125, 330, "palm_mm"),
                 "hand_mm": numeric(payload.get("hand_mm"), 120, 290, "hand_mm"),
                 "cuff_mm": numeric(payload.get("cuff_mm"), 100, 350, "cuff_mm")}
        updated = {**old, **patch}
        if observed == old["observed_minute"]:
            if updated != old:
                raise ValueError("conflicting same-time observation")
            return {"response": {"id": old["id"], "status": "same_observation"}}
        return {"changes": [updated], "response": {"id": old["id"], "status": "stock_observed", **patch}}
    if command not in ("preview_schema", "activate_schema"):
        raise ValueError("unsupported glove command")
    target = {**policy, "feature_schema": payload.get("feature_schema")}
    if target["feature_schema"] == policy["feature_schema"]:
        raise ValueError("schema already active")
    preview = certify(target, records, payload.get("fixtures"), context)
    if command == "preview_schema":
        return {"response": preview}
    if not preview["passed"] or payload.get("proof") != preview["proof"]:
        raise ValueError("schema must pass current exact fixture preview before activate")
    return {"policy": target, "response": preview}
