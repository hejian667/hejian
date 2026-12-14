from datetime import UTC, datetime
from uuid import NAMESPACE_URL, uuid4, uuid5

from sqlalchemy import (
    JSON, Boolean, DateTime, ForeignKey, Index, LargeBinary, String, Text, create_engine, event, false,
    inspect, select, true, update,
)
from sqlalchemy.dialects.mysql import DATETIME, MEDIUMBLOB, VARCHAR, insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from .config import Settings

DEVICE_COLUMN = String(32).with_variant(VARCHAR(32, charset="ascii", collation="ascii_bin"), "mysql")


def now_utc() -> datetime:
    # MySQL 与 SQLite 按 UTC 保存无时区的时间，API 输出时附加时区。
    return datetime.now(UTC).replace(tzinfo=None)


def new_id() -> str:
    return uuid4().hex


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(120), unique=True)
    nickname: Mapped[str] = mapped_column(String(24))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)


class AccountAudit(Base):
    __tablename__ = "account_audit"
    __table_args__ = (Index("ix_account_audit_created", "created_at", "id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    target_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    action: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)


class BrowserSession(Base):
    __tablename__ = "browser_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class Plot(Base):
    __tablename__ = "plots"
    __table_args__ = (Index("ix_plots_owner_created", "owner_key", "created_at", "id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_key: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(10))
    mode: Mapped[str] = mapped_column(String(10))
    device_id: Mapped[str | None] = mapped_column(DEVICE_COLUMN, unique=True)
    # 设备解绑时保留历史，软删除后也可从用户中心检索旧记录。
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)
    version: Mapped[int] = mapped_column(default=1)

    __mapper_args__ = {"version_id_col": version}


class PlotBinding(Base):
    __tablename__ = "plot_bindings"
    __table_args__ = (Index("ix_plot_bindings_plot_active", "plot_id", "ended_at"),)

    device_id: Mapped[str] = mapped_column(DEVICE_COLUMN, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime().with_variant(DATETIME(fsp=6), "mysql"), primary_key=True,
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime().with_variant(DATETIME(fsp=6), "mysql"))
    plot_id: Mapped[str] = mapped_column(ForeignKey("plots.id"))


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        Index("ix_predictions_owner_time", "owner_key", "created_at", "id"),
        Index("ix_predictions_owner_plot_time", "owner_key", "plot_id", "created_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    # 新记录使用用户 ID。历史匿名记录仍保留其会话凭证摘要。
    owner_key: Mapped[str] = mapped_column(String(64))
    plot_id: Mapped[str] = mapped_column(ForeignKey("plots.id"))
    # 来源单独保存以支持 manual、hardware 和 simulated 筛选。
    source: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)
    snapshot: Mapped[dict] = mapped_column(JSON)


class AssistantConversation(Base):
    __tablename__ = "assistant_conversations"
    __table_args__ = (Index("ix_assistant_owner_time", "user_id", "updated_at", "id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)
    turn_count: Mapped[int]


class AssistantConnection(Base):
    __tablename__ = "assistant_connections"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    encrypted_config: Mapped[bytes] = mapped_column(LargeBinary())


class AssistantTurn(Base):
    __tablename__ = "assistant_turns"

    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("assistant_conversations.id", ondelete="CASCADE"), primary_key=True,
    )
    number: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now_utc)
    question: Mapped[str] = mapped_column(Text)
    field_context: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    photo_kind: Mapped[str | None] = mapped_column(String(8))
    # 图片和对话在同一事务写入，列表与详情查询只读取图片引用。
    photo: Mapped[bytes | None] = mapped_column(
        LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), deferred=True,
    )
    reply: Mapped[dict] = mapped_column(JSON)


def insert_default_plot(connection, owner_key: str) -> str:
    plot_id = uuid5(NAMESPACE_URL, f"hejian/default-plots/{owner_key}").hex
    values = dict(id=plot_id, owner_key=owner_key, name="示范地块", kind="field", mode="simulated")
    table = Plot.__table__
    if connection.dialect.name == "sqlite":
        statement = sqlite_insert(table).values(**values).on_conflict_do_nothing(index_elements=[table.c.id])
    else:
        statement = mysql_insert(table).values(**values).on_duplicate_key_update(id=table.c.id)
    connection.execute(statement)
    return plot_id


def upgrade_predictions(engine):
    # create_all 不更新既有表。补列后按原归属回填，不改动原始预测快照。
    with engine.begin() as connection:
        schema = inspect(connection)
        if not any(column["name"] == "plot_id" for column in schema.get_columns("predictions")):
            if connection.dialect.name == "sqlite":
                ddl = "ALTER TABLE predictions ADD COLUMN plot_id VARCHAR(32) REFERENCES plots(id)"
            else:
                ddl = (
                    "ALTER TABLE predictions ADD COLUMN plot_id VARCHAR(32), "
                    "ADD CONSTRAINT fk_predictions_plot FOREIGN KEY (plot_id) REFERENCES plots(id)"
                )
            connection.exec_driver_sql(ddl)
        plot_index = next(index for index in Prediction.__table__.indexes if index.name == "ix_predictions_owner_plot_time")
        plot_index.create(connection, checkfirst=True)
        table = Prediction.__table__
        owners = connection.scalars(select(table.c.owner_key).where(table.c.plot_id.is_(None)).distinct()).all()
        for owner_key in owners:
            plot_id = insert_default_plot(connection, owner_key)
            connection.execute(update(table).where(
                table.c.owner_key == owner_key, table.c.plot_id.is_(None),
            ).values(plot_id=plot_id))


def upgrade_users(engine):
    # Existing accounts remain ordinary users until the configured administrator is promoted.
    with engine.begin() as connection:
        schema = inspect(connection)
        columns = {column["name"] for column in schema.get_columns("users")}
        if "is_admin" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN is_admin BOOLEAN NOT NULL DEFAULT 0"
            )
        if "is_active" not in columns:
            connection.exec_driver_sql(
                "ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"
            )


def open_database(settings: Settings):
    if settings.database_url:
        engine = create_engine(settings.database_url, pool_pre_ping=True, pool_recycle=1800)
    else:
        settings.runtime_dir.mkdir(parents=True, exist_ok=True)
        url = URL.create("sqlite+pysqlite", database=str(settings.runtime_dir / "hejian.db"))
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")

    try:
        Base.metadata.create_all(engine)
        upgrade_users(engine)
        upgrade_predictions(engine)
    except Exception:
        engine.dispose()
        raise
    return engine, sessionmaker(engine, expire_on_commit=False)

