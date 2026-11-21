import os
import pyodbc


def get_connection(database: str = "gis_pipeline") -> pyodbc.Connection:
    server = f"{os.getenv('DB_HOST', 'db')},1433"
    return pyodbc.connect(
        f"DRIVER={{ODBC Driver 18 for SQL Server}};"
        f"SERVER={server};"
        f"DATABASE={database};"
        f"UID=sa;PWD={os.getenv('DB_PASSWORD')};"
        "TrustServerCertificate=yes;"
        "Encrypt=yes;",
        autocommit=True,
    )