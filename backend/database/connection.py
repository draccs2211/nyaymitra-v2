from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from backend.config import DATABASE_URL, DB_MAX_OVERFLOW, DB_POOL_SIZE
from backend.database.models import Base
import redis
from backend.config import REDIS_URL


def engine_options(url: str) -> dict:
    """Postgres: a larger pool (the API runs up to API_THREADS blocking calls at once; SQLAlchemy's default
    is 5 + 10) and a connection checked before use, so one closed by the server or a restart of the
    database is replaced instead of failing a request. SQLite (tests) keeps its own defaults."""
    if url.startswith("postgres"):
        return {"pool_pre_ping": True, "pool_size": DB_POOL_SIZE, "max_overflow": DB_MAX_OVERFLOW}
    return {}


engine = create_engine(DATABASE_URL, echo=False, **engine_options(DATABASE_URL))
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_db_factory():
    """Session factory for work that outlives the request (background tasks)."""
    return SessionLocal


def init_db():
    Base.metadata.create_all(bind=engine)


# Short timeouts: a down Redis must fail fast (cache is optional)
redis_client = redis.from_url(
    REDIS_URL,
    decode_responses=True,
    socket_connect_timeout=0.5,
    socket_timeout=1.0,
)


def get_redis():
    return redis_client
