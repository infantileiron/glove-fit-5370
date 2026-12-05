from .features import minute_for, integer, normalize, settings


def evaluate(query, records, policy, context):
    schema, max_age, palm_limit, length_limit = settings(policy)
    measured, trace = normalize(query, schema)
    now = minute_for(query, context)
    limit = integer(query.get("limit", 5), 1, 25, "limit")
    desired_palm = measured["palm_mm"] + 3 * measured["liner_mm"]
    stale, future, unavailable = 0, 0, 0
    results = []
    for row in records:
        age = now - row["observed_minute"]
        if age < 0:
            future += 1
            continue
        if age > max_age:
            stale += 1
            continue
        if row["stock"] < 1:
            unavailable += 1
            continue
        palm_error = row["palm_mm"] - desired_palm
        length_error = row["hand_mm"] - measured["hand_mm"]
        if (abs(palm_error) > palm_limit or abs(length_error) > length_limit
                or row["cuff_mm"] < measured["min_cuff_mm"]):
            continue
        score = abs(palm_error) + 1.6 * abs(length_error) + .3 * max(0, -palm_error)
        results.append({"id": row["id"], "line": row["line"], "fit_distance": round(score, 4),
                        "palm_delta_mm": round(palm_error, 4), "hand_delta_mm": round(length_error, 4),
                        "cuff_mm": row["cuff_mm"], "source_age_minutes": age, "stock": row["stock"],
                        "action": "compare_in_person"})
    results.sort(key=lambda row: (row["fit_distance"], row["source_age_minutes"], row["id"]))
    return {"items": results[:limit], "metadata": {"feature_schema": schema, "normalization": trace,
            "effective_features": measured, "rejected_source": {"stale": stale, "future": future,
                                                                "no_stock": unavailable}}}
