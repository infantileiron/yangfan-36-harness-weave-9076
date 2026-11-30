from .calibration import prepare, train
from .handoff import plan_rows
from .recalibrate import recalibrate

DEFAULT_NOTES = [
    "训练、独立校准、独立留出使用分离样片。",
    "同织台超过两席的高概率样保留在候补队列。",
]


def analyze(rows, parameter):
    pending, probability, scores = train(rows)
    result = plan_rows(pending, probability, parameter)
    return {"rows":result,"summary":f"生成 {len(result)} 条错综复穿建议。",
            "metrics":[dict(label=label,value=round(float(value),5)) for label,value in scores.items()],
            "notes":DEFAULT_NOTES, "calibration":{}}


def recalibrate_labels(prepared, parameter, labels, frozen):
    """Rebuild the board from returned teardown labels and the signed handoff."""
    rows, details, _ = recalibrate(
        prepared["pending"], prepared["logits"], prepared["old_probability"],
        labels, frozen, parameter,
    )
    metrics = [dict(label=label, value=round(float(value), 5)) for label, value in prepared["scores"].items()]
    for loom, detail in sorted(details.items()):
        if detail["old_brier"] is not None:
            metrics.append(dict(label=f"{loom} 抽检旧 Brier", value=detail["old_brier"]))
            metrics.append(dict(label=f"{loom} 抽检新 Brier", value=detail["new_brier"]))
    switched = sorted(loom for loom, detail in details.items() if detail["version"] == "new")
    kept = sorted(loom for loom, detail in details.items() if detail["version"] == "old")
    notes = [
        "回传拆解标签按织台单独校准，未拆样片保留原风险。",
        "新旧校准在同一批未参与拟合的抽检样上比较概率误差。",
        f"已切换新版校准的织台：{'、'.join(switched) if switched else '无'}。",
        f"继续使用旧版校准的织台：{'、'.join(kept) if kept else '无'}。",
        "已签发样片保留原风险与席位，新样片按剩余席位补位。",
    ]
    return {
        "rows": rows,
        "summary": f"按回传标签重校准后生成 {len(rows)} 条错综复穿建议。",
        "metrics": metrics,
        "notes": notes,
        "calibration": details,
        "frozen": [row["sample_id"] for row in frozen],
    }


def analyze_prepared(rows, parameter):
    return prepare(rows)
