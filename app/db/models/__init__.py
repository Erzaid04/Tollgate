# Re-export both models so that Alembic's env.py can do a single import and
# have SQLAlchemy register all tables in Base.metadata.
from app.db.models.api_key import ApiKey
from app.db.models.request_log import RequestLog

__all__ = ["ApiKey", "RequestLog"]
