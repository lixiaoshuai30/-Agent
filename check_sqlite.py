import sqlite3

DB_PATH = "travel_new.sqlite"

conn = sqlite3.connect(DB_PATH)
cursor = conn.cursor()


hotel_id = 9

cursor.execute("""
    SELECT id, name, booked, checkin_date, checkout_date
    FROM hotels
    WHERE id = ?
""", (hotel_id,))

print("预订前：", cursor.fetchone())



print("===== 所有表 =====")
cursor.execute("""
    SELECT name
    FROM sqlite_master
    WHERE type = 'table'
    ORDER BY name
""")

for row in cursor.fetchall():
    print(row[0])

print("\n===== hotels 表结构 =====")
cursor.execute("PRAGMA table_info(hotels)")

for row in cursor.fetchall():
    print(row)

print("\n===== hotels 前 10 条数据 =====")



cursor.execute("""
    SELECT id, name, location, booked, checkin_date, checkout_date
    FROM hotels
    LIMIT 10
""")


for row in cursor.fetchall():
    print(row)

print("\n===== flights 表结构 =====")
cursor.execute("PRAGMA table_info(flights)")

for row in cursor.fetchall():
    print(row)

conn.close()
