"""Initial schema for a fresh Compose volume, plus additive upgrades."""
from sqlalchemy import inspect, text

from src.models.account import Account
from src.models.audit import Event
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.models.sample_label import SampleLabel

SCHEMA = (Account, Dataset, Run, Review, Event, SampleLabel)

# Additive columns needed when an existing volume predates the feature.
UPGRADES = {
    "runs": (
        ("kind", "VARCHAR(20) NOT NULL DEFAULT 'analysis'"),
        ("source_run_id", "VARCHAR(36) NULL"),
    ),
}


def migrate(engine):
    tables = [model.__table__ for model in SCHEMA]
    Account.metadata.create_all(engine, tables=tables)
    inspector = inspect(engine)
    for table, columns in UPGRADES.items():
        existing = {column["name"] for column in inspector.get_columns(table)}
        for name, ddl in columns:
            if name not in existing:
                with engine.begin() as connection:
                    connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
