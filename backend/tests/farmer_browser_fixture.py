"""Run a local browser test backend with disposable data and no external AI calls."""
from os import environ

import uvicorn

from backend.app.database import connect, prepare
from backend.app.main import create_app
from backend.app.seed import seed
from backend.app.settings import Settings
from backend.tests.test_workflow import StubEngine


def main():
    settings = Settings()
    if not settings.database.startswith("plantation_browser_test_"):
        raise SystemExit("A disposable browser test database is required.")
    settings.origins = ("http://127.0.0.1:5178",)
    settings.tree_provider = "mock"
    with connect(settings) as client:
        db = client[settings.database]
        prepare(db)
        seed(db, environ["PLANTATION_TEST_PASSWORD"], environ["PLANTATION_TEST_PASSWORD"])
        try:
            uvicorn.run(create_app(settings, StubEngine()), host="127.0.0.1", port=8008)
        finally:
            client.drop_database(settings.database)


if __name__ == "__main__":
    main()
