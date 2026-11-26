"""Run the API locally:  uv run python -m app.serve  (PORT defaults to 8000)

psycopg's async mode needs a selector event loop. That's the default on Linux, but
uvicorn picks the Proactor loop on Windows, where the connection pool can't connect.
This entrypoint pins the selector loop everywhere, so local dev works on any OS.
"""

import asyncio
import os

import uvicorn


def main() -> None:
    config = uvicorn.Config(
        "app.server:app",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8000")),
    )
    asyncio.run(uvicorn.Server(config).serve(), loop_factory=asyncio.SelectorEventLoop)


if __name__ == "__main__":
    main()
