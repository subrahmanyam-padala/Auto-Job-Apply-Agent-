"""Run an isolated, seeded application for browser tests."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from sqlalchemy import event


def main() -> None:
    with TemporaryDirectory(prefix=".e2e-", dir=Path("frontend").resolve()) as temp:
        os.environ.update({
            "DATABASE_URL": f"sqlite:///{Path(temp, 'browser.sqlite3').as_posix()}",
            "GEMINI_API_KEY": "", "GMAIL_CLIENT_ID": "", "APP_ENV": "testing", "DEBUG": "false",
            "SECRET_KEY": "isolated-runner-with-synthetic-data-only",
            "WEB_DIST_DIR": str(Path("frontend/dist").resolve()),
            "UPLOAD_DIR": str(Path(temp, "uploads")),
        })
        from backend.app.db.base import Base
        from backend.app.db.session import engine
        from backend.app.demo import DEMO_EMAIL, seed
        from backend.app.main import app

        @event.listens_for(engine, "connect")
        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys = ON")

        try:
            Base.metadata.create_all(engine)
            seed(DEMO_EMAIL, "demo-browser-password")
            uvicorn.run(app, host="127.0.0.1", port=8199, access_log=False, log_level="warning")
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
