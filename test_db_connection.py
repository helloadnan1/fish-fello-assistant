import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()
conn = psycopg2.connect(os.environ["DATABASE_URL"])
cur = conn.cursor()
cur.execute("SELECT fish_id, name_en, stock_kg FROM stock_items;")
for row in cur.fetchall():
    print(row)
conn.close()