import time
from contextlib import contextmanager
from app import config


def get_connection(database: str | None = None, retries: int = 30, delay: float = 1.0, autocommit: bool = True):
    import pymssql
    target_db = database or config.DB_NAME
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            conn = pymssql.connect(
                server=config.DB_HOST,
                port=config.DB_PORT,
                user=config.DB_USER,
                password=config.DB_PASSWORD,
                database=target_db,
                autocommit=autocommit,
                tds_version="7.4",
            )
            try:
                # The filtered index on dbo.well requires these session options for writes.
                with conn.cursor() as cur:
                    cur.execute('''
                        SET ANSI_NULLS ON;
                        SET ANSI_PADDING ON;
                        SET ANSI_WARNINGS ON;
                        SET ARITHABORT ON;
                        SET CONCAT_NULL_YIELDS_NULL ON;
                        SET NUMERIC_ROUNDABORT OFF;
                        SET QUOTED_IDENTIFIER ON;
                    ''')
            except BaseException:
                conn.close()
                raise
            return conn
        except Exception as e:
            last_err = e
            print(f"db: попытка {attempt}/{retries} — {e}")
            if attempt < retries:
                time.sleep(delay)
    raise RuntimeError(f"не удалось подключиться к SQL Server: {last_err}")

@contextmanager
def connection(database=None, **options):
    conn = get_connection(database=database, autocommit=True, **options)
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(database=None, **options):
    conn = get_connection(database=database, autocommit=False, **options)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
