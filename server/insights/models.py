from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator
from sqlalchemy import (
    JSON,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)

from core.catalog import Strict
from server.db import pk
from server.record_pages import RecordQuery

schema = MetaData()
sessions = Table(
    "insight_sessions",
    schema,
    pk(),
    Column("owner", Integer, nullable=False, index=True),
    Column("title", String(96), nullable=False),
    Column("scope", JSON, nullable=False),
    Column("accounts", JSON, nullable=False),
    Column("updated", Integer, nullable=False),
    Column("version", Integer, nullable=False),
)
turns = Table(
    "insight_turns",
    schema,
    pk(),
    Column("session_id", Integer, nullable=False, index=True),
    Column("number", Integer, nullable=False),
    Column("created", Integer, nullable=False),
    Column("question", Text, nullable=False),
    Column("report", JSON, nullable=False),
    UniqueConstraint("session_id", "number"),
)
shortcuts = Table(
    "insight_shortcuts",
    schema,
    pk(),
    Column("owner", Integer, nullable=False, index=True),
    Column("name", String(36), nullable=False),
    Column("question", Text, nullable=False),
    UniqueConstraint("owner", "name"),
)

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]
Ident = Annotated[int, Field(gt=0, le=2147483647)]


class Shortcut(Strict):
    id: Ident | None = None
    name: str = Field(min_length=1, max_length=36)
    question: Question


class Source(Strict):
    workflow: str = Field(min_length=1, max_length=64)
    filters: RecordQuery = Field(default_factory=RecordQuery)
    ids: list[Ident] = Field(default_factory=list, max_length=200)


class Scope(Strict):
    sources: list[Source] = Field(min_length=1, max_length=12)
    start: int = Field(0, ge=0, le=9999999999)
    end: int = Field(0, ge=0, le=9999999999)
    run: Ident | None = None
    task: Ident | None = None

    @model_validator(mode="after")
    def valid(self):
        if (self.end and self.start >= self.end) or len({s.workflow for s in self.sources}) != len(
            self.sources
        ):
            raise ValueError("请检查时间范围或重复数据源")
        return self


class Ask(Strict):
    focus: Literal["general", "opportunity", "detail", "operations", "action"] = "general"
    question: Question
    scope: Scope | None = None
    session: Ident | None = None
    version: int = Field(default=0, ge=0)
    ai: bool = False
    excerpts: bool = False

    @model_validator(mode="after")
    def valid(self):
        if bool(self.scope) == bool(self.session) or (self.excerpts and not self.ai):
            raise ValueError("请选择新分析范围或已有对话")
        return self
