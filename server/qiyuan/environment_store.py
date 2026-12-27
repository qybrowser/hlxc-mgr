"""The subset of the SDK storage API used by server-managed environments."""

import secrets

from sqlalchemy import delete, select, update

from server.db import environments


class EnvironmentStore:
    def __init__(self, conn):
        self.conn = conn

    def insert_environment(self, fields):
        code = secrets.token_hex(16)
        record = dict(fields, code=code)
        self.conn.execute(environments.insert().values(code=code, data=record))
        return record

    def get_environment(self, code):
        return self.conn.scalar(select(environments.c.data).where(environments.c.code == code))

    def update_environment(self, code, fields):
        current = self.conn.scalar(
            select(environments.c.data).where(environments.c.code == code).with_for_update()
        )
        if current is None:
            return False
        self.conn.execute(
            update(environments)
            .where(environments.c.code == code)
            .values(data={**current, **fields, "code": code})
        )
        return True

    def delete_environment(self, code):
        return bool(self.conn.execute(delete(environments).where(environments.c.code == code)).rowcount)

    def close(self):
        # The calling API owns the transaction and its connection.
        pass
