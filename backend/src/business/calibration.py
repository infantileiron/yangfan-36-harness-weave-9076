import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score

from .features import WeaveFeatures


def train(rows):
    train, calibrate, holdout, pending = (
        [row for row in rows if row["split"] == split] for split in ("训练", "校准", "留出", "待处理")
    )
    for data in (train, calibrate, holdout):
        labels = [row["fault"] for row in data]
        if len(data) < 20 or any(value not in (0, 1) for value in labels) or min(labels.count(0), labels.count(1)) < 5:
            raise ValueError("训练、校准和留出批各需至少 20 条有真值的记录，两类各至少 5 条。")
    if not pending or any(row["fault"] is not None for row in pending):
        raise ValueError("需要至少一条无真值的待复穿样。")
    encoder = WeaveFeatures(train)
    scores, forecasts = {}, None
    y_train, y_cal, y_hold = ([int(row["fault"]) for row in data] for data in (train, calibrate, holdout))
    for crossed, name in ((False,"主项基线"),(True,"含交叉")):
        model = LogisticRegression(C=2, max_iter=300).fit(encoder.transform(train, crossed), y_train)

        def logit(data):
            return model.decision_function(encoder.transform(data, crossed)).reshape(-1, 1)

        calibrator = LogisticRegression(C=5).fit(logit(calibrate), y_cal)
        hold_prob = calibrator.predict_proba(logit(holdout))[:, 1]
        scores.update({f"{name}留出 Brier": brier_score_loss(y_hold,hold_prob),
                       f"{name}留出 AUC":roc_auc_score(y_hold,hold_prob)})
        if crossed:
            forecasts = calibrator.predict_proba(logit(pending))[:, 1]
    return pending, np.asarray(forecasts), scores
