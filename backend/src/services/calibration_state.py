"""Runtime per-loom calibration registry.

Boards stay readable while a recalculation is queued or running because the
recalculation is a separate run and never mutates the old one. A recalculation
only wins the right to replace a loom's calibration when a fresh run succeeds;
a failed or superseded attempt leaves the old version untouched, and re-queueing
the same intent is idempotent instead of piling up runs.
"""
from sqlalchemy import select

from src.config.settings import Session
from src.constants.workflow import Stage
from src.models.run import Run
from src.services.audit import record

KIND_ANALYSIS = "analysis"
KIND_RECALIBRATION = "recalibration"
DUPLICATE_STAGES = (Stage.QUEUED.value, Stage.RUNNING.value)


def duplicate_in_flight(db, source_run_id):
    """Return an existing queued/running recalculation for this source, if any."""
    return db.scalar(
        select(Run).where(
            Run.kind == KIND_RECALIBRATION,
            Run.source_run_id == source_run_id,
            Run.status.in_(DUPLICATE_STAGES),
        ).order_by(Run.created_at.desc())
    )


def versions(kind, result):
    """Map each loom on a finished board to the calibration version it used."""
    if not result:
        return {}
    if kind != KIND_RECALIBRATION:
        return {row["loom"]: "old" for row in result["rows"]}
    details = result.get("calibration", {})
    return {loom: detail.get("version", "old") for loom, detail in details.items()}
