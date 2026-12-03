-- P48 schema is created by the API at startup (SQLAlchemy create_all, see backend/app/db.py).
-- This file only fixes the session time zone for the database that Compose creates.
ALTER DATABASE p48 SET timezone TO 'UTC';
