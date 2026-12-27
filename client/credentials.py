"""Device login cache scoped to the server and current Windows user."""

import hashlib
import logging
import os
import sqlite3
from contextlib import closing
from pathlib import Path


class LoginCache:
    def __init__(self, path: Path, server: str):
        self.path = path
        self.scope = hashlib.sha256(("hlxc:client:" + server.rstrip("/")).encode()).digest()

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5)
        conn.execute("CREATE TABLE IF NOT EXISTS desktop_login (scope BLOB PRIMARY KEY, secret BLOB NOT NULL)")
        return conn

    def save(self, token: str):
        if os.name != "nt":
            return
        import win32crypt

        blob = win32crypt.CryptProtectData(token.encode(), "HLXC desktop", self.scope, None, None, 1)
        with closing(self._connect()) as conn, conn:
            conn.execute("INSERT OR REPLACE INTO desktop_login VALUES (?, ?)", (self.scope, blob))

    def load(self):
        if os.name != "nt" or not self.path.exists():
            return None
        with closing(self._connect()) as conn:
            return self._read(conn)

    def _read(self, conn):
        import pywintypes
        import win32crypt

        row = conn.execute("SELECT secret FROM desktop_login WHERE scope=?", (self.scope,)).fetchone()
        if not row:
            return None
        try:
            return win32crypt.CryptUnprotectData(row[0], self.scope, None, None, 1)[1].decode()
        except (pywintypes.error, UnicodeError):
            logging.warning("当前 Windows 用户无法解密设备登录凭据，请重新登录")
            return None

    def forget(self, token: str):
        # Do not remove a newer session saved by another instance.
        if os.name != "nt" or not self.path.exists():
            return
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._read(conn) == token:
                conn.execute("DELETE FROM desktop_login WHERE scope=?", (self.scope,))
