import time
import pymssql
from app import config


def get_connection(database: str | None = None, retries: int = 30, delay: float = 1.0):
    target_db = database or config.DB_NAME
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            return pymssql.connect(
                server=config.DB_HOST,
                port=config.DB_PORT,
                user=config.DB_USER,
                password=config.DB_PASSWORD,
                database=target_db,
                autocommit=True,
                tds_version="7.4",
            )
        except Exception as e:
            last_err = e
            print(f"db: попытка {attempt}/{retries} — {e}")
            time.sleep(delay)
    raise RuntimeError(f"не удалось подключиться к SQL Server: {last_err}")