from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import Session
from loguru import logger
from ..core.config import settings

db_uri = settings.get_db_uri()
mode = settings.MODE

# SQLite needs check_same_thread=False to be shared across the FastAPI threadpool
# and the RQ SimpleWorker on Windows.
connect_args = {"check_same_thread": False} if db_uri.startswith("sqlite") else {}
engine = create_engine(db_uri, connect_args=connect_args)

logger.info(f"The `MODE` is {mode} ")
logger.success(f"The db = {db_uri} is selected.")


def get_db() -> Session:
    with Session(engine) as session:
        yield session


def get_db_session() -> Session:
    """Open a new SQLAlchemy session — caller is responsible for closing it."""
    return Session(engine)


Base = declarative_base()

# Re-exported for workers that open their own session: `from ..db.engine import Session, engine`
__all__ = ["engine", "Base", "Session", "get_db", "get_db_session"]
