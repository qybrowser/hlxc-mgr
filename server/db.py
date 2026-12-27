import logging
from sqlalchemy import (JSON, Boolean, Column, ForeignKey, Integer, MetaData, String,
                        Table, Text, UniqueConstraint, create_engine, inspect)
from sqlalchemy.pool import StaticPool

meta = MetaData()


def pk():
    return Column("id", Integer, primary_key=True)


devices = Table("sys_devices", meta, pk(),
    Column("name", String(80), nullable=False, unique=True),
    Column("seen", Integer, default=0), Column("capabilities", JSON, default=dict),
    Column("issues", JSON, default=dict), Column("enabled", Boolean, default=True))

users = Table("user", meta, pk(),
    Column("username", String(64), nullable=False, unique=True),
    Column("password_hash", String(255), nullable=False),
    Column("user_type", String(12), nullable=False),
    Column("device_id", ForeignKey("sys_devices.id"), unique=True),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("version", Integer, nullable=False, default=1),
    Column("created", Integer, nullable=False),
    Column("last_login", Integer))

accounts = Table("sys_accounts", meta, pk(), Column("name", String(80)),
    Column("display_name", String(80)),
    Column("platform", String(32)), Column("external_id", String(120)),
    Column("device_id", ForeignKey("sys_devices.id"), nullable=False),
    UniqueConstraint("platform", "external_id"))

dictionary = Table("sys_dictionary", meta, pk(),
    Column("category", String(32), nullable=False), Column("code", String(32), nullable=False),
    Column("name", String(80), nullable=False), Column("value", String(1024), nullable=False),
    Column("kernel", String(12)), Column("enabled", Boolean, nullable=False, default=True),
    UniqueConstraint("category", "code"))

environments = Table("sys_qiyuan_environments", meta,
    Column("code", String(80), primary_key=True), Column("data", JSON, nullable=False))

browsers = Table("sys_browsers", meta, pk(),
    Column("code", String(80), unique=True, nullable=False),
    Column("account_id", ForeignKey("sys_accounts.id"), unique=True),
    Column("device_id", ForeignKey("sys_devices.id"), nullable=False, index=True),
    Column("platform", String(32), nullable=False), Column("kernel", String(12), nullable=False),
    Column("version", String(40), nullable=False), Column("proxy", String(300), default=""),
    Column("desired", String(10), default="open"), Column("generation", Integer, default=1),
    Column("seen", Integer, default=0), Column("connected", Boolean, default=False),
    Column("login", String(16), default="unknown"), Column("message", String(300), default="等待设备打开浏览器"))

tasks = Table("sys_tasks", meta, pk(), Column("name", String(80)),
    Column("workflow", String(64)), Column("revision", String(64)), Column("version", String(32)),
    Column("params", JSON), Column("accounts", JSON), Column("created", Integer),
    Column("mode", String(16)), Column("interval", Integer), Column("due", Integer, index=True),
    Column("enabled", Boolean, default=True))

runs = Table("sys_task_run_items", meta, pk(), Column("batch", String(32), index=True),
    Column("task_id", ForeignKey("sys_tasks.id")), Column("name", String(80)),
    Column("workflow", String(64)), Column("revision", String(64)), Column("version", String(32)),
    Column("account_id", ForeignKey("sys_accounts.id")), Column("account", JSON),
    Column("device_id", ForeignKey("sys_devices.id"), index=True),
    Column("params", JSON), Column("inputs", JSON), Column("created", Integer),
    Column("status", String(20), index=True), Column("lease", String(64)),
    Column("expires", Integer), Column("finished", Integer), Column("message", Text),
    # Live state a running worker reports through heartbeats: {"online", "message", "at"}.
    Column("progress", JSON))

presets = Table("sys_presets", meta, pk(), Column("name", String(80)),
    Column("workflow", String(64)), Column("revision", String(64)), Column("params", JSON))

# Per-deployment display settings of installed templates. Kept out of app.json so changing them
# never alters a template's revision. A template without a row is enabled and listed last.
module_settings = Table("sys_module_settings", meta,
    Column("workflow", String(64), primary_key=True),
    Column("position", Integer, nullable=False, default=0),
    Column("enabled", Boolean, nullable=False, default=True))

# Deployment-wide settings edited in the admin console, one JSON value per name (e.g. "llm").
settings = Table("sys_settings", meta,
    Column("name", String(64), primary_key=True), Column("value", JSON, nullable=False))


def output_table(name):
    # Each application owns one namespace. No application-supplied SQL or column names.
    return Table(name, MetaData(), pk(),
        Column("run_id", Integer, nullable=False, index=True),
        Column("account_id", Integer, nullable=False, index=True),
        Column("created", Integer, nullable=False), Column("data", JSON, nullable=False))


class Database:
    def __init__(self, url, catalog):
        opts = {"pool_pre_ping": True, "hide_parameters": True}
        if url.startswith("sqlite"):
            opts["connect_args"] = {"check_same_thread": False, "timeout": 15}
            if ":memory:" in url:
                opts["poolclass"] = StaticPool
        self.engine = create_engine(url, **opts)
        self.begin = self.engine.begin
        meta.create_all(self.engine)
        if "display_name" not in {c["name"] for c in inspect(self.engine).get_columns(accounts.name)}:
            with self.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE sys_accounts ADD COLUMN display_name VARCHAR(80) NULL")
        if "progress" not in {c["name"] for c in inspect(self.engine).get_columns(runs.name)}:
            with self.begin() as conn:
                conn.exec_driver_sql("ALTER TABLE sys_task_run_items ADD COLUMN progress JSON NULL")
        # Legacy device keys have no authorization path. Permit new devices without one.
        if self.engine.dialect.name == "mysql":
            legacy = next((c for c in inspect(self.engine).get_columns(devices.name)
                           if c["name"]=="token_hash"),None)
            if legacy and not legacy["nullable"]:
                with self.begin() as conn:
                    conn.exec_driver_sql("ALTER TABLE sys_devices MODIFY token_hash VARCHAR(64) NULL")
        from .workflows import handler_for
        self.handlers = {}
        self.outputs = {}
        for key, module in list(catalog.modules.items()):
            try:
                handler = handler_for(key)
                if handler is not None:
                    handler.initialize(self)
                    self.handlers[key] = handler
                    continue
                table = output_table(module.table)
                table.create(self.engine, checkfirst=True)
                columns = {col["name"] for col in inspect(self.engine).get_columns(table.name)}
                if not set(table.c.keys()) <= columns:
                    raise ValueError("已有表结构不兼容")
                self.outputs[key] = table
            except Exception:
                logging.exception("Cannot register %s", key)
                catalog.disable(key, "业务表注册失败，请检查迁移状态")
