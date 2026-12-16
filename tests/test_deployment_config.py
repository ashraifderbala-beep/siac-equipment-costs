import importlib
import os
import tempfile
import unittest
from pathlib import Path

import company_print
import db
import fleet_import


class DeploymentConfigTests(unittest.TestCase):
    def test_database_uses_environment_path_and_creates_parent(self):
        previous_value = os.environ.get("SIAC_DB_PATH")
        previous_database_url = os.environ.get("DATABASE_URL")
        previous_require_database_url = os.environ.get("SIAC_REQUIRE_DATABASE_URL")
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                configured_path = Path(temp_dir) / "persistent" / "test.db"
                os.environ["SIAC_DB_PATH"] = str(configured_path)
                os.environ["DATABASE_URL"] = ""
                os.environ["SIAC_REQUIRE_DATABASE_URL"] = ""
                importlib.reload(db)
                self.assertEqual(db.DB_PATH, configured_path)

                db.init_db()
                self.assertTrue(configured_path.is_file())
        finally:
            if previous_value is None:
                os.environ.pop("SIAC_DB_PATH", None)
            else:
                os.environ["SIAC_DB_PATH"] = previous_value
            if previous_database_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous_database_url
            if previous_require_database_url is None:
                os.environ.pop("SIAC_REQUIRE_DATABASE_URL", None)
            else:
                os.environ["SIAC_REQUIRE_DATABASE_URL"] = previous_require_database_url
            importlib.reload(db)

    def test_data_and_print_template_paths_can_be_configured(self):
        previous_fleet_path = os.environ.get("FLEET_DATA_PATH")
        previous_template_path = os.environ.get("COMPANY_PRINT_TEMPLATE")
        try:
            with tempfile.TemporaryDirectory() as temp_dir:
                fleet_path = Path(temp_dir) / "fleet.json"
                template_path = Path(temp_dir) / "template.xlsx"
                os.environ["FLEET_DATA_PATH"] = str(fleet_path)
                os.environ["COMPANY_PRINT_TEMPLATE"] = str(template_path)
                importlib.reload(fleet_import)
                importlib.reload(company_print)
                self.assertEqual(fleet_import.SOURCE_FILE, fleet_path)
                self.assertEqual(company_print.TEMPLATE_PATH, template_path)
        finally:
            if previous_fleet_path is None:
                os.environ.pop("FLEET_DATA_PATH", None)
            else:
                os.environ["FLEET_DATA_PATH"] = previous_fleet_path
            if previous_template_path is None:
                os.environ.pop("COMPANY_PRINT_TEMPLATE", None)
            else:
                os.environ["COMPANY_PRINT_TEMPLATE"] = previous_template_path
            importlib.reload(fleet_import)
            importlib.reload(company_print)

    def test_local_database_default_remains_relative(self):
        previous_value = os.environ.pop("SIAC_DB_PATH", None)
        previous_database_url = os.environ.get("DATABASE_URL")
        previous_require_database_url = os.environ.get("SIAC_REQUIRE_DATABASE_URL")
        try:
            os.environ["DATABASE_URL"] = ""
            os.environ["SIAC_REQUIRE_DATABASE_URL"] = ""
            importlib.reload(db)
            self.assertEqual(db.DB_PATH, Path("siac_costs.db"))
        finally:
            if previous_value is not None:
                os.environ["SIAC_DB_PATH"] = previous_value
            if previous_database_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous_database_url
            if previous_require_database_url is None:
                os.environ.pop("SIAC_REQUIRE_DATABASE_URL", None)
            else:
                os.environ["SIAC_REQUIRE_DATABASE_URL"] = previous_require_database_url
            importlib.reload(db)


if __name__ == "__main__":
    unittest.main()
