import os
import unittest
from unittest.mock import Mock, patch

from database_config import configure_database_environment


class DatabaseConfigTests(unittest.TestCase):
    def test_environment_values_take_precedence_over_streamlit_secrets(self):
        configured = {
            "DATABASE_URL": "postgresql://from-environment",
            "SIAC_REQUIRE_DATABASE_URL": "false",
        }
        with patch.dict(os.environ, configured):
            provider = Mock(return_value={
                "DATABASE_URL": "postgresql://from-secrets",
                "SIAC_REQUIRE_DATABASE_URL": "true",
            })
            with patch("database_config.load_dotenv"):
                configure_database_environment(provider)

        provider.assert_not_called()

    def test_streamlit_secrets_fill_missing_environment_values(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DATABASE_URL", None)
            os.environ.pop("SIAC_REQUIRE_DATABASE_URL", None)
            with patch("database_config.load_dotenv"):
                configure_database_environment(
                    lambda: {
                        "DATABASE_URL": "postgresql://from-secrets",
                        "SIAC_REQUIRE_DATABASE_URL": True,
                    }
                )
            self.assertEqual(os.environ["DATABASE_URL"], "postgresql://from-secrets")
            self.assertEqual(os.environ["SIAC_REQUIRE_DATABASE_URL"], "True")

    def test_streamlit_secrets_replace_empty_env_placeholder(self):
        with patch.dict(
            os.environ,
            {"DATABASE_URL": "", "SIAC_REQUIRE_DATABASE_URL": ""},
        ):
            with patch("database_config.load_dotenv"):
                configure_database_environment(
                    lambda: {
                        "DATABASE_URL": "postgresql://from-secrets",
                        "SIAC_REQUIRE_DATABASE_URL": "true",
                    }
                )
            self.assertEqual(os.environ["DATABASE_URL"], "postgresql://from-secrets")
            self.assertEqual(os.environ["SIAC_REQUIRE_DATABASE_URL"], "true")

    def test_missing_local_secrets_file_is_ignored(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DATABASE_URL", None)
            os.environ.pop("SIAC_REQUIRE_DATABASE_URL", None)
            with patch("database_config.load_dotenv"):
                configure_database_environment(
                    lambda: (_ for _ in ()).throw(FileNotFoundError())
                )
            self.assertNotIn("DATABASE_URL", os.environ)

    def test_missing_secrets_file_does_not_override_local_database_url(self):
        with patch.dict(
            os.environ,
            {"DATABASE_URL": "postgresql://from-env"},
        ):
            os.environ.pop("SIAC_REQUIRE_DATABASE_URL", None)
            secrets = Mock()
            secrets.get.side_effect = FileNotFoundError()
            with patch("database_config.load_dotenv"):
                configure_database_environment(lambda: secrets)
            self.assertEqual(os.environ["DATABASE_URL"], "postgresql://from-env")


if __name__ == "__main__":
    unittest.main()
