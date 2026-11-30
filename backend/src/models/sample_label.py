from datetime import datetime

from sqlalchemy import ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class SampleLabel(Base):
    """Teardown label returned after a sample was handled on the shop floor."""

    __tablename__ = "sample_labels"
    __table_args__ = (UniqueConstraint("dataset_id", "sample_id", name="one_label_per_sample"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    dataset_id: Mapped[str] = mapped_column(ForeignKey("datasets.id"), index=True)
    sample_id: Mapped[str] = mapped_column(String(120), index=True)
    loom: Mapped[str] = mapped_column(String(20))
    fault: Mapped[int] = mapped_column(Integer)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), nullable=True)
    actor: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
