"""Run the API locally:  uv run python -m app.serve  (PORT defaults to 8000)

psycopg's async mode needs a selector event loop. That's the default on Linux, but
uvicorn picks the Proactor loop on Windows, where the connection pool can't connect.
This entrypoint pins the selector loop everywhere, so local dev works on any OS.
"""

import asyncio
import os
from types import FrameType

import uvicorn
from fastapi import FastAPI

from app import logging_setup
from app.config import get_settings
from app.server import app


class Server(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, application: FastAPI):
        super().__init__(config)
        self.application = application

    def handle_exit(self, sig: int, frame: FrameType | None) -> None:
        super().handle_exit(sig, frame)
        if hasattr(self.application.state, "shutdown"):
            self.application.state.shutdown.set()
            self.application.state.progress.close()


def main() -> None:
    settings = get_settings()
    logging_setup.configure(settings.log_level, settings.log_format)
    config = uvicorn.Config(
        app,
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
        timeout_graceful_shutdown=1,
        # Logging is configured above (JSON or text, with request ids); keep it.
        log_config=None,
        proxy_headers=True,
        forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
    )
    asyncio.run(Server(config, app).serve(), loop_factory=asyncio.SelectorEventLoop)


if __name__ == "__main__":
    main()
