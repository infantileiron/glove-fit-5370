PROFILE = {
    "title": "冻岭借具点·冬攀租赁手套尺寸建议",
    "summary": "冻岭 11 人借具点在试戴前按掌围和手长推荐候选。库存源陈旧时柜员还会收到旧型号，新版手寸字段与老称量台并行，需要验证兼容和默认口径后再启用。",
    "direction": "在线特征版本与兼容性校验",
    "object": "冬季攀冰租赁手套的试戴候选",
    "outcome": "带观测时间、尺寸差值和试戴复核说明的候选卡",
    "workflow": [
        "07:40 柜台接收新一批 glove_fit_feed.json 实测掌围和全长。",
        "07:50 老量台按 palm_cm 和 hand_cm 查询推荐次序。",
        "08:00 试启新版毫米字段，检查别名换算和默认内衬厚度。",
        "08:10 把 08:00 前已过时段的供货快照移出线上候选。",
        "08:20 新称量台采同一只手的掌围 198 毫米与手长 185 毫米，复核交给柜员。",
        "08:30 现场试戴记录版型和偏差；操作员据此决定租借手套尺寸。",
    ],
}


def glove(identity, line, palm, length, cuff, minute, stock=3):
    return {"id": identity, "line": line, "palm_mm": palm, "hand_mm": length, "cuff_mm": cuff,
            "observed_minute": minute, "stock": stock}


RECORDS = [
    glove("GF-101", "ridge-shell", 204, 185, 200, 453),
    glove("GF-102", "ridge-shell", 215, 194, 205, 449),
    glove("GF-103", "snow-liner", 198, 184, 192, 446),
    glove("GF-104", "old-stock", 198, 185, 202, 370),
    glove("GF-105", "snow-liner", 182, 173, 185, 452, stock=0),
]
POLICY = {"feature_schema": "cm-v1", "max_age_minutes": 40, "max_palm_error_mm": 22, "max_length_error_mm": 16}
OTHER_POLICY = {**POLICY, "feature_schema": "mm-v2"}
QUERY = {"text": "租赁试戴", "palm_cm": 19.8, "hand_cm": 18.5, "minute": 480}
DEMOS = [
    (QUERY, "GF-101"),
    ({**QUERY, "palm_cm": 21.3, "hand_cm": 19.4}, "GF-102"),
    ({**QUERY, "palm_cm": 15, "hand_cm": 15.2}, None),
    ({**QUERY, "minute": 520}, None),
]
COMMANDS = {
    "preview_schema": "对试戴夹具演练兼容与默认值，计算精确快照签名。",
    "activate_schema": "仅在当场演练通过后启用新版在线特征。",
    "stock_observation": "接收设备的库存和实测尺寸，仅接收新鲜且单调的来源记录。",
    "record_trial": "追加一条柜面试戴记录；补记晚到也计入，缺结论记为未知。",
    "compare_rules": "以同一批客人的手寸、查询时间和同一版库存回放新旧两套规则。",
    "sign_comparison": "签下回放结论，固定试戴高位并写入可重现的签名。",
    "verify_comparison": "按签下时的试戴高位原样重现结论，另附含补记的最新计数。",
}
