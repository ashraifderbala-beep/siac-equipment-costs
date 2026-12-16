import hashlib
import json
import os
from datetime import date
from pathlib import Path

from db import IS_POSTGRES, connect


SOURCE_FILE = Path(os.environ.get("FLEET_DATA_PATH", "fleet_data.json")).expanduser()
SHEET_NAME = "====== Fleet ======="
REQUIRED_COLUMNS = {
    "Equipment Name": "name",
    "Equipment Type": "equipment_type",
    "Equipment Model": "model",
    "License No.": "license_no",
    "Equipment Code": "equipment_code",
    "Plant Type": "plant_type",
    "Project Name": "project_name",
    "Status": "status",
}


def _text(value):
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.upper() in {"N/A", "NA", "NONE"} else text


def _read_records(source):
    with source.open("r", encoding="utf-8") as file:
        workbook = json.load(file)
    if SHEET_NAME not in workbook:
        raise ValueError(f"لم يُعثر على الشيت {SHEET_NAME} في ملف الاستيراد.")

    sheet_rows = workbook[SHEET_NAME]
    header_index = next(
        (
            index
            for index, row in enumerate(sheet_rows)
            if "Equipment Code" in row
        ),
        None,
    )
    if header_index is None:
        raise ValueError("لم يُعثر على عمود Equipment Code في شيت الأسطول.")

    headers = sheet_rows[header_index]
    column_indexes = {
        field: headers.index(source_name)
        for source_name, field in REQUIRED_COLUMNS.items()
        if source_name in headers
    }
    if "equipment_code" not in column_indexes:
        raise ValueError("عمود كود المعدة غير موجود في شيت الأسطول.")

    records = []
    seen_codes = set()
    skipped = 0
    for row in sheet_rows[header_index + 1 :]:
        record = {
            field: _text(row[index]) if index < len(row) else ""
            for field, index in column_indexes.items()
        }
        code = record.get("equipment_code", "")
        if not code:
            continue
        if code in seen_codes:
            skipped += 1
            continue
        seen_codes.add(code)
        record.setdefault("name", "")
        record.setdefault("equipment_type", "")
        record.setdefault("model", "")
        record.setdefault("license_no", "")
        record.setdefault("plant_type", "")
        record.setdefault("project_name", "")
        record.setdefault("status", "")
        records.append(record)
    return records, skipped


def import_fleet_if_changed(force=False):
    if not SOURCE_FILE.exists():
        return None

    digest = hashlib.sha256(SOURCE_FILE.read_bytes()).hexdigest()
    con = connect()
    con.execute("BEGIN")
    previous = con.execute(
        "SELECT value FROM app_meta WHERE key='fleet_source_sha256'"
    ).fetchone()
    if not force and previous and previous["value"] == digest:
        con.rollback()
        con.close()
        return None

    records, skipped = _read_records(SOURCE_FILE)
    created_projects = 0
    inserted = 0
    updated = 0
    moved = 0
    try:
        for record in records:
            project_id = None
            project_name = record["project_name"]
            if project_name:
                project = con.execute(
                    "SELECT id FROM projects WHERE name=?", (project_name,)
                ).fetchone()
                if project:
                    project_id = project["id"]
                    con.execute(
                        "UPDATE projects SET source='fleet_master' WHERE id=?",
                        (project_id,),
                    )
                else:
                    cursor = con.execute(
                        "INSERT INTO projects(name,source) VALUES(?, 'fleet_master') RETURNING id",
                        (project_name,),
                    )
                    project_id = cursor.fetchone()["id"]
                    created_projects += 1

            existing = con.execute(
                "SELECT id,project_id FROM equipment WHERE equipment_code=?",
                (record["equipment_code"],),
            ).fetchone()
            if existing:
                equipment_id = existing["id"]
                previous_project_id = existing["project_id"]
                con.execute(
                    """
                    UPDATE equipment
                    SET name=?, equipment_type=?, model=?, license_no=?, plant_type=?,
                        project_id=?, status=?, source='fleet_master'
                    WHERE id=?
                    """,
                    (
                        record["name"] or "بدون اسم",
                        record["equipment_type"],
                        record["model"],
                        record["license_no"],
                        record["plant_type"],
                        project_id,
                        record["status"],
                        equipment_id,
                    ),
                )
                updated += 1
                if previous_project_id != project_id:
                    con.execute(
                        """
                        INSERT INTO equipment_movements(
                            equipment_id,from_project_id,to_project_id,moved_at,note,created_by
                        ) VALUES(?,?,?,?,?,?)
                        """,
                        (
                            equipment_id,
                            previous_project_id,
                            project_id,
                            date.today().isoformat(),
                            "تحديث إسناد المعدة من قاعدة الأسطول",
                            "استيراد قاعدة الأسطول",
                        ),
                    )
                    moved += 1
            else:
                con.execute(
                    """
                    INSERT INTO equipment(
                        equipment_code,name,equipment_type,model,license_no,
                        plant_type,project_id,status,source
                    ) VALUES(?,?,?,?,?,?,?,?, 'fleet_master')
                    """,
                    (
                        record["equipment_code"],
                        record["name"] or "بدون اسم",
                        record["equipment_type"],
                        record["model"],
                        record["license_no"],
                        record["plant_type"],
                        project_id,
                        record["status"],
                    ),
                )
                inserted += 1

        if IS_POSTGRES:
            con.execute(
                """
                INSERT INTO app_meta(key,value) VALUES('fleet_source_sha256',?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (digest,),
            )
        else:
            con.execute(
                "INSERT OR REPLACE INTO app_meta(key,value) VALUES('fleet_source_sha256',?)",
                (digest,),
            )
        con.commit()
    except Exception:
        con.rollback()
        con.close()
        raise
    con.close()
    return {
        "inserted": inserted,
        "updated": updated,
        "projects": created_projects,
        "moved": moved,
        "skipped": skipped,
    }
