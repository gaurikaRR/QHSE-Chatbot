import psycopg2
from paths import RESOURCE_DIR

class SelfCheckError(Exception):
    pass

def run_self_check(database_url: str):
    try:
        conn = psycopg2.connect(database_url, connect_timeout=5)
    except Exception as e:
        raise SelfCheckError(f"Cannot connect to database: {e}")

    cur = conn.cursor()

    # 1. Check pgvector extension exists
    cur.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector';")
    if not cur.fetchone():
        try:
            cur.execute("CREATE EXTENSION vector;")
            conn.commit()
        except Exception:
            raise SelfCheckError(
                "pgvector extension is not installed on this Postgres server. "
                "Ask your DB admin to install it, or use the bundled-Postgres installer."
            )

    # 2. Check required tables exist
    required_tables = ["chunks", "users", "ad_role_access_level"]
    cur.execute("""
        SELECT table_name FROM information_schema.tables 
        WHERE table_schema = 'public';
    """)
    existing = {row[0] for row in cur.fetchall()}
    missing = [t for t in required_tables if t not in existing]

    if missing:
        try:
            schema_sql = (RESOURCE_DIR / "schema.sql").read_text()
            cur.execute(schema_sql)
            conn.commit()
        except Exception as e:
            raise SelfCheckError(f"Failed to execute schema.sql migrations: {e}")

    conn.close()