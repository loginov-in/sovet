"""Serialize PostgreSQL migrations before starting a new application container."""
from flask_migrate import upgrade
from sqlalchemy import text
from app import create_app, db

app = create_app()
with app.app_context():
    if db.engine.dialect.name != "postgresql":
        raise RuntimeError("Deployment migrations require PostgreSQL")
    with db.engine.connect() as lock:
        lock.execute(text("SET statement_timeout = '120s'"))
        lock.execute(text("SELECT pg_advisory_lock(14092027)"))
        lock.commit()
        try:
            upgrade()
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(14092027)"))
            lock.commit()
