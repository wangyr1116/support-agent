import sqlite3
from pathlib import Path

from tools import MOCK_TICKETS
db_path = Path(__file__).with_name("tickets.db")
connection = sqlite3.connect(db_path)

rows = []
for ticket in MOCK_TICKETS.values():
    rows.append((ticket["ticket_id"], ticket["title"], ticket["status"], ticket["category"]))

connection.execute("""
    CREATE TABLE IF NOT EXISTS TICKETS(
        ticket_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        status TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'general'
    )
""")

if not any(row[1] == "category" for row in connection.execute("PRAGMA table_info(tickets)")):
    connection.execute("ALTER TABLE tickets ADD COLUMN category TEXT NOT NULL DEFAULT 'general'")

connection.executemany(
    """
    INSERT INTO tickets (ticket_id, title, status, category) VALUES (?, ?, ?, ?)
    ON CONFLICT(ticket_id) DO UPDATE SET category = excluded.category
    WHERE tickets.category = 'general'
    """,
    rows,
)
connection.commit()
count = connection.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
print("工单数", count)
connection.close()
