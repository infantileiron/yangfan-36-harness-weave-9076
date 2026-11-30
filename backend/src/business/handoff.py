from collections import defaultdict


def plan_rows(pending, probabilities, threshold):
    occupied = defaultdict(int)
    rows = []
    for row, score in sorted(zip(pending, probabilities), key=lambda item: (-item[1], item[0]["sample_id"])):
        loom = row["loom"]
        if score < threshold:
            decision = "保留织样"
        elif occupied[loom] >= 2:
            decision = "候补复穿"
        else:
            occupied[loom] += 1
            decision = "当班复穿"
        rows.append(dict(sample_id=row["sample_id"],loom=loom,risk=round(float(score),5),decision=decision))
    return rows


def project_handoff(result, approved):
    groups = defaultdict(lambda: {"rethread": [], "overflow": [], "approved": []})
    for row in result["rows"]:
        group = groups[row["loom"]]
        if row["decision"] == "当班复穿":
            group["rethread"].append(row["sample_id"])
            if row["sample_id"] in approved:
                group["approved"].append(row["sample_id"])
        elif row["decision"] == "候补复穿":
            group["overflow"].append(row["sample_id"])
    return {"rows": result["rows"], "looms": dict(groups)}
