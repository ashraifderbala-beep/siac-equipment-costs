import os
import sqlite3
from pathlib import Path


DB_PATH = Path(os.environ.get("SIAC_DB_PATH", "siac_costs.db")).expanduser()


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_db():
    con = connect()
    con.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            display_name TEXT NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('operator','admin','reviewer')),
            password_hash TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            code TEXT,
            active INTEGER DEFAULT 1,
            source TEXT NOT NULL DEFAULT 'manual'
        );
        CREATE TABLE IF NOT EXISTS equipment (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_code TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            equipment_type TEXT,
            model TEXT,
            license_no TEXT,
            plant_type TEXT,
            project_id INTEGER,
            status TEXT,
            source TEXT NOT NULL DEFAULT 'manual',
            FOREIGN KEY(project_id) REFERENCES projects(id)
        );
        CREATE TABLE IF NOT EXISTS equipment_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id INTEGER NOT NULL,
            from_project_id INTEGER,
            to_project_id INTEGER,
            moved_at TEXT NOT NULL,
            note TEXT,
            created_by TEXT,
            FOREIGN KEY(equipment_id) REFERENCES equipment(id),
            FOREIGN KEY(from_project_id) REFERENCES projects(id),
            FOREIGN KEY(to_project_id) REFERENCES projects(id)
        );
        CREATE TABLE IF NOT EXISTS fuel (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id INTEGER NOT NULL,
            project_id INTEGER,
            date TEXT NOT NULL,
            liters REAL DEFAULT 0,
            meter_reading REAL DEFAULT 0,
            source TEXT,
            issue_no TEXT,
            supplied_by TEXT,
            status TEXT DEFAULT 'draft',
            approved_by TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(equipment_id) REFERENCES equipment(id),
            FOREIGN KEY(project_id) REFERENCES projects(id)
        );
        CREATE TABLE IF NOT EXISTS oils (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id INTEGER NOT NULL,
            project_id INTEGER,
            date TEXT NOT NULL,
            item_type TEXT,
            purpose TEXT,
            maintenance_type TEXT,
            source TEXT,
            issue_no TEXT,
            quantity REAL DEFAULT 0,
            unit_price REAL DEFAULT 0,
            total REAL DEFAULT 0,
            status TEXT DEFAULT 'draft',
            approved_by TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(equipment_id) REFERENCES equipment(id),
            FOREIGN KEY(project_id) REFERENCES projects(id)
        );
        CREATE TABLE IF NOT EXISTS parts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id INTEGER NOT NULL,
            project_id INTEGER,
            date TEXT NOT NULL,
            description TEXT,
            source TEXT,
            issue_no TEXT,
            quantity REAL DEFAULT 0,
            unit_price REAL DEFAULT 0,
            parts_cost REAL DEFAULT 0,
            external_repair REAL DEFAULT 0,
            status TEXT DEFAULT 'draft',
            approved_by TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(equipment_id) REFERENCES equipment(id),
            FOREIGN KEY(project_id) REFERENCES projects(id)
        );
        CREATE TABLE IF NOT EXISTS operating_cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id INTEGER NOT NULL,
            project_id INTEGER,
            date TEXT NOT NULL,
            total_hours REAL DEFAULT 0,
            working_hours REAL DEFAULT 0,
            repair_hours REAL DEFAULT 0,
            standby_hours REAL DEFAULT 0,
            overtime_hours REAL DEFAULT 0,
            location TEXT,
            maintenance_items TEXT,
            status TEXT DEFAULT 'draft',
            approved_by TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(equipment_id) REFERENCES equipment(id),
            FOREIGN KEY(project_id) REFERENCES projects(id)
        );
        CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    for table, column, definition in (
        ("projects", "source", "TEXT NOT NULL DEFAULT 'legacy'"),
        ("equipment", "source", "TEXT NOT NULL DEFAULT 'legacy'"),
        ("users", "password_hash", "TEXT"),
        ("users", "active", "INTEGER NOT NULL DEFAULT 1"),
        ("users", "project_id", "INTEGER REFERENCES projects(id) ON DELETE SET NULL"),
    ):
        existing_columns = {
            row["name"] for row in con.execute(f"PRAGMA table_info({table})").fetchall()
        }
        if column not in existing_columns:
            con.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
            )
    user_columns = {
        row["name"]: row for row in con.execute("PRAGMA table_info(users)").fetchall()
    }
    if (
        user_columns["password_hash"]["notnull"]
        or "legacy" in str(user_columns["password_hash"]["dflt_value"]).lower()
        or user_columns["active"]["type"].upper() != "INTEGER"
        or "legacy" in str(user_columns["active"]["dflt_value"]).lower()
    ):
        con.execute("ALTER TABLE users RENAME TO users_legacy_migration")
        con.execute(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                display_name TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('operator','admin','reviewer')),
                password_hash TEXT,
                active INTEGER NOT NULL DEFAULT 1,
                project_id INTEGER REFERENCES projects(id) ON DELETE SET NULL
            )
            """
        )
        con.execute(
            """
            INSERT INTO users(
                id,username,display_name,role,password_hash,active,project_id
            )
            SELECT id,username,display_name,role,
                   CASE WHEN password_hash='legacy' THEN NULL ELSE password_hash END,
                   CASE WHEN active IS NULL OR active='legacy'
                        THEN 1 ELSE CAST(active AS INTEGER) END,
                   project_id
            FROM users_legacy_migration
            """
        )
        con.execute("DROP TABLE users_legacy_migration")
    con.execute(
        "INSERT OR IGNORE INTO users(username, display_name, role) VALUES (?, ?, ?)",
        ("admin", "مدير النظام", "admin"),
    )
    con.commit()
    con.close()
