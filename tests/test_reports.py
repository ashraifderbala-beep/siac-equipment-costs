import sqlite3
import tempfile
import unittest
from pathlib import Path

import db
from reports import monthly_records


class ReportQueryTests(unittest.TestCase):
    def test_monthly_records_include_equipment_with_null_source(self):
        con = sqlite3.connect(":memory:")
        try:
            con.executescript(
                """
                CREATE TABLE equipment(id INTEGER, equipment_code TEXT, name TEXT, source TEXT);
                CREATE TABLE projects(id INTEGER, name TEXT);
                CREATE TABLE fuel(
                    id INTEGER, equipment_id INTEGER, project_id INTEGER, date TEXT,
                    liters REAL, meter_reading REAL, source TEXT, issue_no TEXT,
                    supplied_by TEXT, status TEXT
                );
                CREATE TABLE oils(
                    equipment_id INTEGER, project_id INTEGER, date TEXT,
                    item_type TEXT, purpose TEXT, maintenance_type TEXT,
                    source TEXT, issue_no TEXT, quantity REAL, unit_price REAL,
                    total REAL, status TEXT
                );
                CREATE TABLE parts(
                    equipment_id INTEGER, project_id INTEGER, date TEXT,
                    description TEXT, source TEXT, issue_no TEXT, quantity REAL,
                    unit_price REAL, parts_cost REAL, external_repair REAL, status TEXT
                );
                CREATE TABLE operating_cards(
                    equipment_id INTEGER, project_id INTEGER, date TEXT,
                    total_hours REAL, working_hours REAL, repair_hours REAL,
                    standby_hours REAL, overtime_hours REAL, location TEXT,
                    maintenance_items TEXT, status TEXT
                );
                INSERT INTO equipment VALUES(1, 'EQ-1', 'Equipment 1', NULL);
                INSERT INTO fuel VALUES(
                    1, 1, NULL, '2026-03-01', 10, 100, 'مخزن', 'ISS-1',
                    'Operator', 'draft'
                );
                """
            )

            records = monthly_records(con, "2026-03")

            self.assertEqual(len(records["الوقود"]), 1)
            self.assertEqual(records["الوقود"].iloc[0]["equipment_code"], "EQ-1")
        finally:
            con.close()

    def test_monthly_records_support_null_and_project_filters(self):
        previous_path = db.DB_PATH
        previous_postgres_setting = db.IS_POSTGRES
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                db.DB_PATH = Path(temp_dir) / "reports.db"
                db.IS_POSTGRES = False
                db.init_db(seed_default_admin=False)
                con = db.connect()
                try:
                    con.executemany(
                        "INSERT INTO projects(id,name,source) VALUES(?,?, 'manual')",
                        [(1, "Project A"), (2, "Project B")],
                    )
                    con.execute(
                        """
                        INSERT INTO equipment(id,equipment_code,name,source)
                        VALUES(1,'EQ-1','Equipment 1','manual')
                        """
                    )
                    con.executemany(
                        """
                        INSERT INTO fuel(
                            id,equipment_id,project_id,date,liters,meter_reading,created_at
                        ) VALUES(?,1,?,'2026-03-01',10,100,?)
                        """,
                        [
                            (1, 1, "2026-03-01T10:00:00"),
                            (2, 2, "2026-03-02T10:00:00"),
                            (3, None, "2026-03-03T10:00:00"),
                        ],
                    )
                    con.commit()

                    all_projects = monthly_records(con, "2026-03")["الوقود"]
                    project_a = monthly_records(
                        con, "2026-03", project_id=1
                    )["الوقود"]
                finally:
                    con.close()

                self.assertEqual(len(all_projects), 3)
                self.assertEqual(len(project_a), 1)
                self.assertEqual(project_a.iloc[0]["project_id"], 1)
        finally:
            db.DB_PATH = previous_path
            db.IS_POSTGRES = previous_postgres_setting


if __name__ == "__main__":
    unittest.main()
