"""Company progress memory.

Layout:
  domain/       — pure logic and value types, no database (snapshots, recurrence, plate)
  db.py         — engine, session, init_db
  models/       — SQLAlchemy schema (Alembic imports Base here)
  repository/ — relational reads and writes (users, messages, ingress)
"""
