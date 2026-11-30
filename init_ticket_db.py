import sqlite3
from pathlib import Path

from tools import MOCK_TICKETS
db_path = Path(__file__).with_name("tickets.db")
connection = sqlite3.connect(db_path)

rows = []
for ticket in MOCK_TICKETS.values():
    rows.append((ticket["ticket_id"], ticket["title"], ticket["status"]))

connection.execute("""
    CREATE TABLE IF NOT EXISTS TICKETS(
        ticket_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        status TEXT NOT NULL
    )
""")

connection.executemany(
    "INSERT OR IGNORE INTO tickets VALUES (?, ?, ?)",
    rows,
)
connection.commit()
count = connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
print("工单数", count)
connection.close()