import os
from pathlib import Path

from dotenv import load_dotenv


def configure_database_environment(secrets_provider):
    load_dotenv(Path(__file__).with_name(".env"), override=False)
    if all(
        os.environ.get(key)
        for key in ("DATABASE_URL", "SIAC_REQUIRE_DATABASE_URL")
    ):
        return

    try:
        secrets = secrets_provider()
    except FileNotFoundError:
        return

    try:
        for key in ("DATABASE_URL", "SIAC_REQUIRE_DATABASE_URL"):
            if not os.environ.get(key):
                value = secrets.get(key)
                if value is not None:
                    os.environ[key] = str(value)
    except FileNotFoundError:
        return
