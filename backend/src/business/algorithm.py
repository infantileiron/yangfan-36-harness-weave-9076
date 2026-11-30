from .calibration import train
from .handoff import plan_rows


def analyze(rows, parameter):
    pending, probability, scores = train(rows)
    result = plan_rows(pending, probability, parameter)
    return {"rows":result,"summary":f"生成 {len(result)} 条错综复穿建议。",
            "metrics":[dict(label=label,value=round(float(value),5)) for label,value in scores.items()],
            "notes":["训练、独立校准、独立留出使用分离样片。","同织台超过两席的高概率样保留在候补队列。"]}
