import importlib
import os
import tempfile
import unittest
from pathlib import Path

import db
import fleet_import
from streamlit.testing.v1 import AppTest


class OilEntryTests(unittest.TestCase):
    def test_oil_total_updates_before_save_and_saved_total_is_correct(self):
        keys = (
            "DATABASE_URL",
            "SIAC_REQUIRE_DATABASE_URL",
            "SIAC_DB_PATH",
            "FLEET_DATA_PATH",
        )
        previous_values = {key: os.environ.get(key) for key in keys}
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                os.environ["DATABASE_URL"] = ""
                os.environ["SIAC_REQUIRE_DATABASE_URL"] = ""
                os.environ["SIAC_DB_PATH"] = str(Path(temp_dir) / "oil-test.db")
                os.environ["FLEET_DATA_PATH"] = str(
                    Path(temp_dir) / "missing-fleet.json"
                )
                importlib.reload(db)
                importlib.reload(fleet_import)
                db.init_db()

                con = db.connect()
                project_id = con.execute(
                    "INSERT INTO projects(name,source) VALUES('Test project','manual')"
                ).lastrowid
                con.execute(
                    """
                    INSERT INTO equipment(equipment_code,name,project_id,source)
                    VALUES('TEST-1','Test equipment',?,'manual')
                    """,
                    (project_id,),
                )
                con.commit()
                con.close()

                app = AppTest.from_file(
                    str(Path(__file__).resolve().parents[1] / "app.py")
                )
                app.session_state["auth_user"] = {
                    "username": "admin",
                    "display_name": "Admin",
                    "role": "admin",
                    "active": 1,
                    "project_id": None,
                }
                app.run(timeout=60)
                self.assertFalse(app.exception)

                next(
                    widget for widget in app.radio
                    if widget.label == "نوع الحركة"
                ).set_value("الزيوت والشحوم")
                app.run(timeout=60)
                next(
                    widget for widget in app.number_input
                    if widget.label == "الكمية"
                ).set_value(6.0)
                next(
                    widget for widget in app.number_input
                    if widget.label == "سعر الوحدة"
                ).set_value(182.63)
                app.run(timeout=60)

                total_metric = next(
                    metric for metric in app.metric if metric.label == "الإجمالي"
                )
                self.assertEqual(total_metric.value, "1,095.78")
                con = db.connect()
                self.assertEqual(
                    con.execute("SELECT COUNT(*) FROM oils").fetchone()[0], 0
                )
                con.close()

                app.button(key="save_oil_movement").click().run(timeout=60)
                self.assertFalse(app.exception)
                con = db.connect()
                saved = con.execute(
                    "SELECT quantity,unit_price,total FROM oils"
                ).fetchone()
                con.close()
                self.assertEqual(tuple(saved), (6.0, 182.63, 1095.78))
        finally:
            for key, value in previous_values.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            importlib.reload(db)
            importlib.reload(fleet_import)


if __name__ == "__main__":
    unittest.main()
