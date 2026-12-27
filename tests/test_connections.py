import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from server.connections import database_url, redis_client


class ConnectionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.storage = Path(tmp.name)
        env = patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in ("HLXC_REDIS_URL", "HLXC_DB_URL"):
            os.environ.pop(key, None)

    def options(self):
        client = redis_client(self.storage)
        self.addCleanup(client.close)
        return client.connection_pool.connection_kwargs

    def test_local_reference_and_precedence(self):
        self.assertEqual(self.options()["port"], 6379)
        conf = self.storage / "settings.py"
        conf.write_text(
            """raise AssertionError("must not execute")
class DevSettings:
    DATABASE_URL: str = 'mysql+asyncmy://app:fixture@localhost:3306/other_project'
    REDIS_PASSWORD: str = 'fixture #1'
    REDIS_DB: int = 0
    REDIS_HOST: str = '127.0.0.1'
    REDIS_PORT: int = 6379
class ProdSettings:
    DATABASE_URL: str = 'mysql://remote/other'
""",
            "utf8",
        )
        (self.storage / "dev-settings.path").write_text(str(conf), "utf8")
        from sqlalchemy.engine import make_url

        db = make_url(database_url(self.storage))
        self.assertEqual((db.database, db.host, db.drivername), ("hlxc_mgr", "localhost", "mysql+pymysql"))
        settings = self.options()
        self.assertEqual(settings["password"], "fixture #1")
        self.assertEqual(settings["host"], "127.0.0.1")
        self.assertEqual(settings["db"], 0)
        (self.storage / "redis.url").write_text("redis://localhost:6381/2", "utf8")
        self.assertEqual(self.options()["port"], 6381)
        os.environ["HLXC_REDIS_URL"] = "redis://localhost:6382/3"
        self.assertEqual(self.options()["db"], 3)

    def test_business_db_does_not_implicitly_switch(self):
        with self.assertRaises(ValueError):
            database_url(self.storage)
        url = "mysql+pymysql://localhost:3306/hlxc_mgr?charset=utf8mb4"
        (self.storage / "db.url").write_text(url, "utf8")
        self.assertEqual(database_url(self.storage), url)
        os.environ["HLXC_DB_URL"] = "sqlite:///:memory:"
        with self.assertRaises(ValueError):
            database_url(self.storage)
        os.environ["HLXC_DB_URL"] = "mysql+pymysql://localhost:3306/pdd_apply_mgr"
        with self.assertRaises(ValueError):
            database_url(self.storage)
