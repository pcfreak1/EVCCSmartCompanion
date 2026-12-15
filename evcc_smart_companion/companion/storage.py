import secrets
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import (
    JSON,
    URL,
    Boolean,
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    event,
    insert,
    select,
    update,
)

from .config import Settings

metadata = MetaData()
config = Table(
    "configuration", metadata, Column("id", Integer, primary_key=True), Column("data", JSON, nullable=False)
)
sessions = Table(
    "sessions",
    metadata,
    Column("id", String, primary_key=True),
    Column("point", Integer, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("data", JSON, nullable=False),
)
Index("one_active_session", sessions.c.point, unique=True, sqlite_where=sessions.c.active.is_(True))
prompts = Table(
    "prompts",
    metadata,
    Column("id", String, primary_key=True),
    Column("session_id", String, nullable=False, index=True),
    Column("stage", String, nullable=False),
    Column("status", String, nullable=False),
    Column("expires", Float, nullable=False),
    Column("data", JSON, nullable=False),
)
Index("one_open_prompt", prompts.c.session_id, unique=True, sqlite_where=prompts.c.status == "open")
actions = Table(
    "actions",
    metadata,
    Column("id", String, primary_key=True),
    Column("prompt_id", String, nullable=False, index=True),
    Column("data", JSON, nullable=False),
)
history = Table(
    "history",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("time", Float, nullable=False),
    Column("event", String, nullable=False),
    Column("data", JSON, nullable=False),
)


def now_seconds() -> float:
    return datetime.now(UTC).timestamp()


def identifier() -> str:
    return secrets.token_urlsafe(24)


class Store:
    def __init__(self, path: Path | None):
        self.path = path
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
        database = str(path) if path is not None else ":memory:"
        self.engine = create_engine(URL.create("sqlite", database=database))

        @event.listens_for(self.engine, "connect")
        def set_pragmas(connection, _):
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=5000")

        migration = Config()
        migration.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
        with self.engine.begin() as connection:
            migration.attributes["connection"] = connection
            command.upgrade(migration, "head")

    @contextmanager
    def transaction(self):
        with self.engine.begin() as connection:
            yield connection

    def close(self):
        self.engine.dispose()

    def settings(self) -> Settings:
        with self.engine.connect() as c:
            value = c.scalar(select(config.c.data).where(config.c.id == 1))
        return Settings.model_validate(value or {})

    @staticmethod
    def save_settings(c, settings: Settings):
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        data = settings.model_dump(mode="json")
        data["connection"]["secret"] = settings.connection.secret.get_secret_value()
        statement = sqlite_insert(config).values(id=1, data=data)
        c.execute(statement.on_conflict_do_update(index_elements=[config.c.id], set_={"data": data}))

    @staticmethod
    def record(c, event_name: str, **data):
        c.execute(insert(history).values(time=now_seconds(), event=event_name, data=data))

    def record_event(self, event_name: str, **data):
        with self.transaction() as c:
            self.record(c, event_name, **data)

    def history(self, limit: int = 80):
        with self.engine.connect() as c:
            return [
                dict(row)
                for row in c.execute(select(history).order_by(history.c.id.desc()).limit(limit)).mappings()
            ]

    def dashboard(self):
        with self.engine.connect() as c:
            current_sessions = c.execute(
                select(sessions).where(sessions.c.active.is_(True)).order_by(sessions.c.point)
            ).mappings()
            active = [
                {"session_id": row["id"], "loadpoint_id": row["point"], **row["data"]}
                for row in current_sessions
            ]
            open_rows = c.execute(select(prompts).where(prompts.c.status == "open")).mappings()
            pending = [
                {
                    "id": row["id"],
                    "session_id": row["session_id"],
                    "stage": row["stage"],
                    "expires": row["expires"],
                    "sent": sum(delivery["sent"] for delivery in row["data"]["deliveries"].values()),
                }
                for row in open_rows
            ]
        return active, pending

    @staticmethod
    def claim(c, prompt_id: str) -> bool:
        result = c.execute(
            update(prompts)
            .where(prompts.c.id == prompt_id, prompts.c.status == "open", prompts.c.expires > now_seconds())
            .values(status="processing")
        )
        return result.rowcount == 1

    def recover(self):
        with self.transaction() as c:
            abandoned = c.execute(
                update(prompts)
                .where(prompts.c.status == "processing")
                .values(status="interrupted")
                .returning(prompts.c.session_id)
            ).scalars()
            for session_id in abandoned:
                self.record(c, "action_interrupted", session_id=session_id)
