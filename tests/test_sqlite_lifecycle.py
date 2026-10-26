import sqlite3
import tempfile
import unittest
from pathlib import Path

from batch_store import BatchStore
from creative_agent import CreativeAgent
from sqlite_utils import database_connection
from task_store import TaskStore


class SQLiteLifecycleTests(unittest.TestCase):
    def test_transaction_commits_and_closes_held_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "test.sqlite3")
            with database_connection(path) as connection:
                connection.execute("CREATE TABLE entries (value TEXT)")
                connection.execute("INSERT INTO entries VALUES ('saved')")
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")
            with database_connection(path) as second:
                self.assertEqual(second.execute("SELECT value FROM entries").fetchone()[0], "saved")

    def test_transaction_rolls_back_and_closes_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "test.sqlite3")
            with database_connection(path) as connection:
                connection.execute("CREATE TABLE entries (value TEXT)")
            with self.assertRaisesRegex(ValueError, "rollback"):
                with database_connection(path) as failed:
                    failed.execute("INSERT INTO entries VALUES ('discard')")
                    raise ValueError("rollback")
            with self.assertRaises(sqlite3.ProgrammingError):
                failed.execute("SELECT 1")
            with database_connection(path) as check:
                self.assertEqual(check.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 0)

    def test_all_store_facades_close_connections(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = CreativeAgent(str(Path(tmp) / "agent.sqlite3"))
            try:
                facades = (BatchStore(str(Path(tmp) / "batch.sqlite3"))._connect,
                           TaskStore(str(Path(tmp) / "keys.sqlite3"))._connect,
                           agent.connect)
                for connect in facades:
                    with connect() as held:
                        held.execute("SELECT 1")
                    with self.assertRaises(sqlite3.ProgrammingError):
                        held.execute("SELECT 1")
            finally:
                agent.shutdown()
