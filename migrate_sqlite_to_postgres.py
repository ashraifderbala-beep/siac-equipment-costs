import argparse
import hashlib
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import db


TABLES = (
    ("projects", "id"),
    ("users", "id"),
    ("equipment", "id"),
    ("equipment_movements", "id"),
    ("fuel", "id"),
    ("oils", "id"),
    ("parts", "id"),
    ("operating_cards", "id"),
    ("app_meta", "key"),
)
ID_TABLES = tuple(table for table, primary_key in TABLES if primary_key == "id")


class MigrationError(Exception):
    pass


def _sqlite_table_columns(connection, table):
    return [
        row["name"]
        for row in connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    ]


def _normalize_value(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        number = Decimal(str(value))
        if not number.is_finite():
            return {"number": str(number)}
        if number == 0:
            number = Decimal(0)
        return {"number": format(number.normalize(), "f")}
    if isinstance(value, bytes):
        return {"bytes": value.hex()}
    return value


def _hash_cursor(cursor):
    digest = hashlib.sha256()
    while True:
        rows = cursor.fetchmany(1000)
        if not rows:
            break
        for row in rows:
            encoded = json.dumps(
                [
                    _normalize_value(row[index])
                    for index in range(len(row))
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            digest.update(encoded)
            digest.update(b"\n")
    return digest.hexdigest()


def _source_snapshot(connection):
    existing = {
        row["name"]
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    missing = [table for table, _ in TABLES if table not in existing]
    if missing:
        raise MigrationError(
            "قاعدة SQLite تفتقد الجداول المطلوبة: " + ", ".join(missing)
        )

    snapshot = {}
    for table, primary_key in TABLES:
        columns = _sqlite_table_columns(connection, table)
        count = connection.execute(
            f'SELECT COUNT(*) FROM "{table}"'
        ).fetchone()[0]
        cursor = connection.execute(
            f'SELECT * FROM "{table}" ORDER BY "{primary_key}"'
        )
        snapshot[table] = {
            "columns": columns,
            "count": count,
            "hash": _hash_cursor(cursor),
        }
    return snapshot


def _copy_table(source, destination, table, columns, primary_key):
    quoted_columns = ",".join(f'"{column}"' for column in columns)
    placeholders = ",".join("?" for _ in columns)
    insert = f'INSERT INTO "{table}" ({quoted_columns}) VALUES ({placeholders})'
    cursor = source.execute(
        f'SELECT * FROM "{table}" ORDER BY "{primary_key}"'
    )
    while rows := cursor.fetchmany(500):
        destination.executemany(
            insert,
            [
                tuple(row[index] for index in range(len(row)))
                for row in rows
            ],
        )


def _postgres_snapshot(connection, table, primary_key):
    count = connection.execute(
        f'SELECT COUNT(*) FROM "{table}"'
    ).fetchone()[0]
    cursor = connection.execute(
        f'SELECT * FROM "{table}" ORDER BY "{primary_key}"'
    )
    return count, _hash_cursor(cursor)


def migrate(sqlite_path):
    if not db.IS_POSTGRES:
        raise MigrationError(
            "لم يتم ضبط DATABASE_URL؛ عيّنه إلى اتصال PostgreSQL قبل الترحيل."
        )

    source_path = Path(sqlite_path).expanduser().resolve()
    if not source_path.is_file():
        raise MigrationError(f"ملف SQLite غير موجود: {source_path}")

    source_uri = source_path.as_uri() + "?mode=ro"
    source = sqlite3.connect(source_uri, uri=True)
    source.row_factory = sqlite3.Row
    source.execute("PRAGMA query_only = ON")
    integrity = source.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        source.close()
        raise MigrationError("فشل فحص سلامة قاعدة SQLite؛ لم يبدأ الترحيل.")

    try:
        source_snapshot = _source_snapshot(source)
        configured_admins = source.execute(
            """
            SELECT COUNT(*)
            FROM users
            WHERE role='admin' AND active=1
              AND password_hash IS NOT NULL AND password_hash!=''
            """
        ).fetchone()[0]
        if not configured_admins:
            raise MigrationError(
                "لا يوجد حساب مدير نشط بكلمة مرور مهيأة في SQLite؛ "
                "أكمل إعداد المدير محليًا قبل الترحيل."
            )

        destination = db.connect()
        try:
            for table, _ in TABLES:
                exists = destination.execute(
                    "SELECT to_regclass(?) AS relation_name",
                    (f"public.{table}",),
                ).fetchone()["relation_name"]
                if exists:
                    count = destination.execute(
                        f'SELECT COUNT(*) FROM "public"."{table}"'
                    ).fetchone()[0]
                    if count:
                        raise MigrationError(
                            f"جدول الوجهة {table} يحتوي بيانات؛ "
                            "تم إيقاف الترحيل دون استبدالها."
                        )

            for statement in db.POSTGRES_SCHEMA:
                destination.execute(statement)

            for table, primary_key in TABLES:
                source_columns = source_snapshot[table]["columns"]
                destination_columns = [
                    row["column_name"]
                    for row in destination.execute(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema='public' AND table_name=?
                        ORDER BY ordinal_position
                        """,
                        (table,),
                    ).fetchall()
                ]
                if source_columns != destination_columns:
                    raise MigrationError(
                        f"مخطط الجدول {table} لا يطابق قاعدة التطبيق؛ "
                        "لم يتم ترحيل البيانات."
                    )
                _copy_table(
                    source,
                    destination,
                    table,
                    source_columns,
                    primary_key,
                )

            for table in ID_TABLES:
                destination.execute(
                    f"""
                    SELECT setval(
                        pg_get_serial_sequence('public.{table}', 'id'),
                        COALESCE(MAX(id), 1),
                        COUNT(*) > 0
                    )
                    FROM "public"."{table}"
                    """
                )

            for table, primary_key in TABLES:
                target_count, target_hash = _postgres_snapshot(
                    destination, table, primary_key
                )
                expected = source_snapshot[table]
                if target_count != expected["count"] or target_hash != expected["hash"]:
                    raise MigrationError(
                        f"فشل التحقق من الجدول {table}؛ "
                        "سيتم التراجع عن كامل الترحيل."
                    )

            destination.commit()
        except Exception:
            destination.rollback()
            raise
        finally:
            destination.close()
    finally:
        source.close()

    return {table: details["count"] for table, details in source_snapshot.items()}


def main():
    parser = argparse.ArgumentParser(
        description="نسخ قاعدة SIAC SQLite إلى PostgreSQL فارغة مع التحقق من البيانات."
    )
    parser.add_argument(
        "--sqlite",
        default=str(db.DB_PATH),
        help="مسار قاعدة SQLite المصدر (الافتراضي: SIAC_DB_PATH أو siac_costs.db).",
    )
    args = parser.parse_args()

    try:
        counts = migrate(args.sqlite)
    except MigrationError as exc:
        parser.exit(1, f"فشل الترحيل: {exc}\n")
    except Exception as exc:
        parser.exit(
            1,
            "فشل الترحيل؛ لم تُعتمد أي تغييرات على PostgreSQL "
            f"(نوع الخطأ: {type(exc).__name__}). "
            "تحقق من الاتصال والمخطط ثم أعد المحاولة.\n",
        )

    print("اكتمل الترحيل والتحقق. أعداد السجلات:")
    for table, count in counts.items():
        print(f"- {table}: {count}")


if __name__ == "__main__":
    main()
