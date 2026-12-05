import math


FEATURES = {
    "palm_mm": ("palm_cm", 125, 330),
    "hand_mm": ("hand_cm", 120, 290),
}
SCHEMAS = {"cm-v1", "mm-v2"}


def numeric(value, lo, hi, name):
    if type(value) not in (int, float) or not lo <= value <= hi or not math.isfinite(value):
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return value


def integer(value, lo, hi, name):
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{name} must be an integer from {lo} to {hi}")
    return value


def minute_for(query, context, default=0):
    inherited = context.get("minute")
    minute = query.get("minute", inherited if inherited is not None else default)
    return integer(minute, 0, 1000000, "minute")


def settings(policy):
    schema = policy.get("feature_schema")
    if schema not in SCHEMAS:
        raise ValueError("feature_schema must be cm-v1 or mm-v2")
    return (
        schema,
        integer(policy.get("max_age_minutes"), 1, 360, "max_age_minutes"),
        numeric(policy.get("max_palm_error_mm"), 1, 50, "max_palm_error_mm"),
        numeric(policy.get("max_length_error_mm"), 1, 50, "max_length_error_mm"),
    )


def normalize(query, schema):
    trace, measurements = {}, {}
    for millimeters, (centimeters, low, high) in FEATURES.items():
        canonical = query.get(millimeters)
        legacy = query.get(centimeters)
        if canonical is None and legacy is None:
            raise ValueError(f"missing feature {millimeters}")
        if schema == "cm-v1" and legacy is None:
            raise ValueError(f"cm-v1 requires {centimeters}")
        if canonical is not None:
            canonical = numeric(canonical, low, high, millimeters)
        if legacy is not None:
            legacy = round(numeric(legacy, low / 10, high / 10, centimeters) * 10, 4)
        if canonical is not None and legacy is not None and not math.isclose(canonical, legacy, abs_tol=.05):
            raise ValueError(f"conflicting values for {millimeters} and legacy alias")
        use_mm = schema == "mm-v2" and canonical is not None
        measurements[millimeters] = canonical if use_mm else legacy
        trace[millimeters] = millimeters if use_mm else centimeters
    if schema == "cm-v1" and (query.get("liner_mm") is not None or query.get("min_cuff_mm") is not None):
        raise ValueError("liner_mm and min_cuff_mm require mm-v2")
    for name, default, bounds in (("liner_mm", 2, (0, 8)), ("min_cuff_mm", 170, (100, 320))):
        if query.get(name) is None:
            measurements[name], trace[name] = default, "default"
        else:
            measurements[name], trace[name] = numeric(query[name], *bounds, name), name
    return measurements, trace
