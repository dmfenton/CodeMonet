"""The production entrypoint stops cleanly when Docker sends SIGTERM."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
# Production requires a workload identity token at startup (nothing here calls Anthropic) and logs
# to files under /app/data, which only the image has.
PROGRAM = """
import logging
from types import SimpleNamespace
import code_monet.logging_config
code_monet.logging_config.setup_production_logging = lambda: logging.basicConfig(level="INFO")
import code_monet.main
code_monet.main.anthropic_wif_configuration = lambda: SimpleNamespace(
    identity_token_available=lambda: True)
from code_monet.serve import main
main()
"""


def test_sigterm_runs_the_graceful_shutdown(tmp_path: Path) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    log = tmp_path / "server.log"
    env = {
        **os.environ,
        "CODE_MONET_ENV": "none",
        "DEV_MODE": "false",
        "HOST": "127.0.0.1",
        "PORT": str(port),
        "JWT_SECRET": "synthetic-secret-for-the-shutdown-test",
        "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path}/test.db",
        "PRERENDER_DIR": str(tmp_path / "site"),
        "PYTHONPATH": str(SERVER),
    }
    with log.open("w") as output:
        server = subprocess.Popen(
            [sys.executable, "-c", PROGRAM], cwd=SERVER, env=env, stdout=output, stderr=output
        )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 30
        while True:
            try:
                opener.open(f"http://127.0.0.1:{port}/health", timeout=1).close()
                break
            except OSError:
                assert server.poll() is None, log.read_text()
                assert time.monotonic() < deadline, log.read_text()
                time.sleep(0.1)
        server.send_signal(signal.SIGTERM)
        server.wait(timeout=10)
    finally:
        server.kill()
        server.wait()
    assert "Graceful shutdown completed" in log.read_text()
