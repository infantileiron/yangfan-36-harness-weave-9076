import logging

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import select

from src.business.profile import PROFILE
from src.config.settings import Session, redis
from src.constants.workflow import Decision, Stage
from src.models.review import Review
from src.models.run import Run
from src.schemas.resources import run_view
from src.services import calibration_state, datasets, labels
from src.services.audit import record

WAKE_KEY = "workbench:wake"
KIND_ANALYSIS = "analysis"
KIND_RECALIBRATION = "recalibration"
logger = logging.getLogger(__name__)


def require(db, run_id):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "计算单不存在。")
    return run


def list_runs():
    with Session() as db:
        return [run_view(run) for run in db.scalars(select(Run).order_by(Run.created_at.desc(), Run.id.desc()))]


def approved_samples(db, run):
    review = db.scalar(select(Review).where(Review.run_id == run.id))
    if review is None or review.decision != Decision.APPROVE.value:
        return []
    return list(review.samples)


def effective_approved(db, run):
    """Samples signed on this run or anywhere up its recalculation chain.

    A recalculation board carries its predecessors' signatures forward, so they
    keep their original risk and seat even before the new run is signed.
    """
    approved = set(approved_samples(db, run))
    seen = {run.id}
    source_id = run.source_run_id
    while run.kind == KIND_RECALIBRATION and source_id and source_id not in seen:
        seen.add(source_id)
        source = db.get(Run, source_id)
        if source is None:
            break
        approved.update(approved_samples(db, source))
        source_id, run = source.source_run_id, source
    return approved


def _wake(run_id):
    try:
        with redis.pipeline() as commands:
            commands.lpush(WAKE_KEY, run_id)
            commands.ltrim(WAKE_KEY, 0, 99)
            commands.execute()
    except RedisError:
        logger.warning("Redis wake signal failed for %s. Worker will poll the database.", run_id)


def _parameter(body):
    control = PROFILE["parameter"]
    if not control["min"] <= body.parameter <= control["max"]:
        raise HTTPException(422, f"「{control['label']}」超出允许范围。")


def submit(body, actor):
    _parameter(body)
    with Session.begin() as db:
        datasets.require(db, body.dataset_id)
        run = Run(dataset_id=body.dataset_id, label=body.label, parameter=body.parameter,
                  actor=actor, kind=KIND_ANALYSIS)
        db.add(run)
        db.flush()
        record(db, actor, "run_queued", run.id)
        response = run_view(run)
    _wake(run.id)
    return response


def submit_recalibration(run_id, body, actor):
    """Queue a per-loom recalibration built from returned teardown labels.

    The signed handoff of the source run is preserved: its samples keep their
    original risk and seat, and new samples only fill the leftover seats.
    """
    with Session.begin() as db:
        source = require(db, run_id)
        if source.status != Stage.SUCCEEDED.value or source.result is None:
            raise HTTPException(409, "基础计算尚未成功，无法重校准。")
        if calibration_state.duplicate_in_flight(db, source.id) is not None:
            raise HTTPException(409, "该计算单已有重校准在排队或计算中，请勿重复提交。")
        if body.labels:
            labels.store(db, source.dataset_id, body.labels, actor)
        known = {row["sample_id"] for row in source.result["rows"]}
        returned = [{"sample_id": label.sample_id, "fault": int(label.fault)}
                    for label in labels.rows_for(db, source.dataset_id) if label.sample_id in known]
        if not returned:
            raise HTTPException(422, "没有可用于重校准的回传拆解标签。")
        signed = effective_approved(db, source)
        frozen = [
            {"sample_id": row["sample_id"], "loom": row["loom"],
             "risk": row["risk"], "decision": row["decision"]}
            for row in source.result["rows"] if row["sample_id"] in signed
        ]
        run = Run(dataset_id=source.dataset_id, label=body.label or f"{source.label}·重校准",
                  parameter=source.parameter, actor=actor, kind=KIND_RECALIBRATION,
                  source_run_id=source.id)
        # Snapshot used to reject empty requests and for the UI; the worker
        # re-reads the live labels and signatures so late arrivals are honoured.
        run.result = {"source_run_id": source.id, "labels": returned, "frozen": frozen}
        db.add(run)
        db.flush()
        record(db, actor, "recalibration_queued", run.id)
        response = run_view(run)
    _wake(run.id)
    return response
