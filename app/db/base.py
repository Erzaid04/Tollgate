"""Declarative base shared by all SQLAlchemy models.

The naming_convention dict ensures every constraint (index, foreign key, etc.)
gets a deterministic name.  Alembic needs named constraints to generate correct
ALTER TABLE statements in future migrations.
"""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Alembic-recommended naming convention so every constraint has a stable name.
_NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=_NAMING_CONVENTION)
