"""Graceful shutdown management for the Drawing Agent server."""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


@dataclass
class ShutdownManager:
    """Coordinates graceful shutdown of server components.

    uvicorn owns SIGTERM and SIGINT and runs this through the lifespan's exit. A handler
    installed here would replace uvicorn's, and the server would ignore the signal.

    Handles:
    - WebSocket connection draining
    - State persistence via cleanup callbacks
    """

    drain_timeout: float = 5.0  # Max time for WebSocket drain

    _shutdown_event: asyncio.Event = field(default_factory=asyncio.Event)
    _connections: set[WebSocket] = field(default_factory=set)
    _connections_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    _cleanup_callbacks: list[Callable[[], Coroutine[Any, Any, None]]] = field(default_factory=list)

    async def register_connection(self, conn: WebSocket) -> None:
        """Register a WebSocket connection for graceful close."""
        async with self._connections_lock:
            self._connections.add(conn)

    async def unregister_connection(self, conn: WebSocket) -> None:
        """Unregister a WebSocket connection."""
        async with self._connections_lock:
            self._connections.discard(conn)

    def add_cleanup_callback(self, callback: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Add a callback to run during shutdown."""
        self._cleanup_callbacks.append(callback)

    @property
    def is_shutting_down(self) -> bool:
        """Check if shutdown has been initiated."""
        return self._shutdown_event.is_set()

    async def drain_connections(self) -> None:
        """Gracefully close all WebSocket connections."""
        async with self._connections_lock:
            connections_to_close = list(self._connections)

        if not connections_to_close:
            logger.info("No WebSocket connections to drain")
            return

        logger.info(f"Draining {len(connections_to_close)} WebSocket connection(s)")

        close_tasks = [self._close_connection(conn) for conn in connections_to_close]

        if close_tasks:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*close_tasks, return_exceptions=True),
                    timeout=self.drain_timeout,
                )
                logger.info("All WebSocket connections closed")
            except TimeoutError:
                logger.warning(f"WebSocket drain timed out after {self.drain_timeout}s")

    async def _close_connection(self, conn: WebSocket) -> None:
        """Close a single WebSocket connection gracefully."""
        try:
            await conn.close(code=1001, reason="Server shutting down")
        except Exception as e:
            logger.debug(f"Error closing WebSocket: {e}")
        finally:
            await self.unregister_connection(conn)

    async def run_cleanup_callbacks(self) -> None:
        """Run all registered cleanup callbacks."""
        if not self._cleanup_callbacks:
            return

        logger.info(f"Running {len(self._cleanup_callbacks)} cleanup callback(s)")

        for callback in self._cleanup_callbacks:
            try:
                await callback()
            except Exception as e:
                logger.error(f"Cleanup callback failed: {e}")

    async def shutdown(self) -> None:
        """Execute full graceful shutdown sequence.

        Order:
        1. Signal shutdown event
        2. Drain WebSocket connections
        3. Run cleanup callbacks (state save, etc.)
        """
        logger.info("=== Graceful shutdown started ===")

        self._shutdown_event.set()

        # Step 1: Drain WebSocket connections
        logger.info("Step 1/2: Draining WebSocket connections")
        await self.drain_connections()

        # Step 2: Run cleanup callbacks
        logger.info("Step 2/2: Running cleanup callbacks")
        await self.run_cleanup_callbacks()

        logger.info("=== Graceful shutdown completed ===")


# Singleton instance
shutdown_manager = ShutdownManager()
