import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from client.execution.outbox import Outbox


class QueueTests(TestCase):
    def test_restart_and_scope(self):
        with TemporaryDirectory() as folder:
            file=Path(folder)/"desktop.db"
            queue=Outbox(file,"https://one.test",1)
            body={"records":[{"title":"岗位"}],"lease":"fixture"}
            queue.put(42,body)
            self.assertIsNone(Outbox(file,"https://one.test",2).pending())
            self.assertIsNone(Outbox(file,"https://two.test",1).pending())
            queue=Outbox(file,"https://one.test/",1)
            self.assertEqual(queue.pending(),(42,body))
            queue.finish(42,rejected=409)
            self.assertIsNone(queue.pending())
            queue.put(43,body)
            self.assertEqual(queue.pending()[0],43)
            queue.finish(43)
            with closing(sqlite3.connect(file)) as db:
                self.assertEqual(db.execute("select run_id,rejected from delivery").fetchall(),[(42,409)])
