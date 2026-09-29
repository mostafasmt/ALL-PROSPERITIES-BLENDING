"""Bring a database to the latest schema with Alembic.

* empty database            -> upgrade to head
* managed database           -> upgrade to head
* legacy database (created by metadata.create_all before migrations existed) -> stamp the baseline
  revision, then upgrade (adds the tables that are new since)

CLI equivalent (PostgreSQL etc.):  cd backend && APB_DATABASE_URL=postgresql+psycopg://... alembic upgrade head
"""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

MIGRATIONS = Path(__file__).resolve().parent / "migrations"
BASELINE = "0001"


def alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    return cfg


def head_revision() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head() or BASELINE


def upgrade(engine: Engine) -> str:
    """Upgrade the database to the latest revision; returns the revision now in the database."""
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        if "alembic_version" not in tables and "projects" in tables:
            command.stamp(cfg, BASELINE)
        command.upgrade(cfg, "head")
    return head_revision()
