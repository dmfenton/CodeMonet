"""Production entrypoint: uvicorn without reload.

Development runs `python -m code_monet.main`, which reloads on file changes.
"""

from __future__ import annotations

import uvicorn

from code_monet.config import settings
from code_monet.main import app


def main() -> None:
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        # A stream still open on SIGTERM must not hold the exit past the container's 30 s stop
        # grace period; saving state (code_monet.shutdown) needs the rest of it.
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
