from fastapi import HTTPException
from sqlalchemy import select

from src.config.settings import Session
from src.models.sample_label import SampleLabel
from src.services import datasets
from src.services.audit import record


def _pending(db, dataset_id):
    dataset = datasets.require(db, dataset_id)
    return {row["sample_id"]: row for row in dataset.rows if row["split"] == "待处理"}


def store(db, dataset_id, entries, actor):
    """Record returned teardown labels. Unlisted samples stay unlabeled.

    Samples that were never torn down carry no truth, so absence of an entry is
    never coerced to ``fault=0``; a re-submitted conflicting label is rejected.
    """
    pending = _pending(db, dataset_id)
    created = 0
    seen = set()
    for entry in entries:
        sample_id = entry.sample_id
        if sample_id in seen:
            raise HTTPException(422, f"回传标签内样本重复：{sample_id}")
        seen.add(sample_id)
        row = pending.get(sample_id)
        if row is None:
            raise HTTPException(422, f"样本 {sample_id} 不属于该试织批的待处理样。")
        existing = db.scalar(select(SampleLabel).where(
            SampleLabel.dataset_id == dataset_id, SampleLabel.sample_id == sample_id))
        if existing is not None:
            if int(existing.fault) != int(entry.fault):
                raise HTTPException(409, f"样本 {sample_id} 已有不同的拆解标签。")
            continue
        db.add(SampleLabel(dataset_id=dataset_id, sample_id=sample_id, loom=row["loom"],
                           fault=int(entry.fault), actor=actor))
        created += 1
    if created:
        record(db, actor, "labels_returned", dataset_id)
    return {"dataset_id": dataset_id, "created": created, "submitted": len(seen)}


def ingest(dataset_id, body, actor):
    with Session.begin() as db:
        return store(db, dataset_id, body.labels, actor)


def rows_for(db, dataset_id):
    return db.scalars(select(SampleLabel).where(SampleLabel.dataset_id == dataset_id)).all()


def list_labels(dataset_id):
    with Session() as db:
        _pending(db, dataset_id)
        return [{"sample_id": label.sample_id, "loom": label.loom, "fault": int(label.fault)}
                for label in rows_for(db, dataset_id)]
