import sqlite3, json

conn = sqlite3.connect(r'd:\workspace\rd-knowledge-hub\storage\db\rd_knowledge.db')
conn.row_factory = sqlite3.Row

# 1. Get real experiment sample
print("=== fact_formulas sample ===")
rows = conn.execute("SELECT * FROM fact_formulas LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

# 2. Get real project sample
print("\n=== fact_projects sample ===")
rows = conn.execute("SELECT * FROM fact_projects LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

# 3. Get real failure sample
print("\n=== fact_failures sample ===")
rows = conn.execute("SELECT * FROM fact_failures LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

# 4. Get real test sample
print("\n=== fact_tests sample ===")
rows = conn.execute("SELECT * FROM fact_tests LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

# 5. Get real product sample
print("\n=== dim_products sample ===")
rows = conn.execute("SELECT * FROM dim_products LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

# 6. Get batch sample
print("\n=== fact_batches sample ===")
rows = conn.execute("SELECT * FROM fact_batches LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

# 7. Get materials sample
print("\n=== fact_materials sample ===")
rows = conn.execute("SELECT * FROM fact_materials LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

# 8. Get process_params sample
print("\n=== dim_process_params sample ===")
rows = conn.execute("SELECT * FROM dim_process_params LIMIT 2").fetchall()
for r in rows:
    print(dict(r))

conn.close()
