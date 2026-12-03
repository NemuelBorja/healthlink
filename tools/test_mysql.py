from database import get_db

conn = get_db()

try:
    cursor = conn.cursor()

    cursor.execute("SELECT DATABASE()")
    print("Database:", cursor.fetchone()[0])

    conn.rollback()
    cursor.close()

finally:
    conn.close()