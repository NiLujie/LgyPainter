"""SQLite transactions must release file handles on every platform."""
from contextlib import contextmanager
import sqlite3


@contextmanager
def database_connection(path: str, timeout: float = 20):
    connection = sqlite3.connect(path, timeout=timeout)
    try:
        with connection:
            yield connection
    finally:
        connection.close()
