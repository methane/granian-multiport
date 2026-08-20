from __future__ import annotations

import socket
import sys
from collections.abc import Sequence
from typing import Any

from granian.errors import ConfigurationError
from granian.net import SocketHolder
from granian.server.mp import MPServer, WorkerProcess


class MultiPortServer(MPServer):
    """A Granian multiprocessing server with one TCP port per worker.

    ``ports`` may explicitly select the worker ports.  When it is omitted,
    workers listen on consecutive ports beginning at ``port``.

    This class intentionally builds on Granian's private multiprocessing
    server API.  The package dependency is therefore constrained to the
    Granian minor release against which this implementation is tested.
    """

    def __init__(
        self,
        target: str,
        address: str = "127.0.0.1",
        port: int = 8000,
        *,
        ports: Sequence[int] | None = None,
        **kwargs: Any,
    ) -> None:
        if kwargs.get("uds") is not None:
            raise ConfigurationError("uds")

        configured_workers = kwargs.get("workers")
        if ports is None:
            workers = 1 if configured_workers is None else configured_workers
            ports = tuple(range(port, port + max(1, workers)))
        else:
            ports = tuple(ports)
            if not ports:
                raise ConfigurationError("ports")
            if configured_workers is not None and configured_workers != len(ports):
                raise ConfigurationError("ports")
            workers = len(ports)
            port = ports[0]

        if any(type(value) is not int or not 1 <= value <= 65535 for value in ports):
            raise ConfigurationError("ports")
        if len(set(ports)) != len(ports):
            raise ConfigurationError("ports")

        self.ports = ports
        self._worker_holders: list[Any] = []
        self._worker_sockets: list[socket.socket] = []

        kwargs["workers"] = workers
        super().__init__(target=target, address=address, port=port, **kwargs)

    @property
    def _bind_addr_fmt(self) -> str:
        return ",".join(f"{self.bind_addr}:{port}" for port in self.ports)

    def _init_shared_socket(self) -> None:
        """Bind one listener per worker and pass each worker its socket.

        The listeners are built directly instead of through Granian's
        ``SocketSpec``, which enables ``SO_REUSEPORT`` on supported systems.
        """

        self._worker_holders = []
        self._worker_sockets = []

        try:
            for port in self.ports:
                raw_socket = self._bind_listener(port)
                try:
                    if sys.platform.startswith(("linux", "freebsd")):
                        holder = SocketHolder(raw_socket.fileno(), False, self.backlog)
                    else:
                        holder = SocketHolder(raw_socket.fileno(), False)
                except BaseException:
                    raw_socket.close()
                    raise
                self._worker_holders.append(holder)
                self._worker_sockets.append(raw_socket)
        except BaseException:
            self._close_listener_sockets()
            raise

        # MPServer._spawn_worker reads these three fields.  _spawn_worker below
        # temporarily swaps them for the fields belonging to the requested
        # worker, avoiding a copy of Granian's worker argument list.
        self._ssp = None
        self._shd = self._worker_holders[0]
        self._sso = self._worker_sockets[0]
        self._sfd = self._shd.get_fd()

    def _bind_listener(self, port: int) -> socket.socket:
        addresses = socket.getaddrinfo(
            self.bind_addr,
            port,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
            flags=socket.AI_PASSIVE,
        )
        last_error: OSError | None = None

        for family, sock_type, protocol, _, address in addresses:
            try:
                raw_socket = socket.socket(family, sock_type, protocol)
            except OSError as error:
                last_error = error
                continue
            try:
                raw_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                raw_socket.bind(address)
                raw_socket.listen(self.backlog)
                raw_socket.set_inheritable(True)
            except OSError as error:
                raw_socket.close()
                last_error = error
                continue
            return raw_socket

        if last_error is not None:
            raise last_error
        raise OSError(f"unable to resolve bind address {self.bind_addr!r}")

    def _spawn_worker(self, idx: int, target: Any, callback_loader: Any) -> WorkerProcess:
        original = self._ssp, self._shd, self._sso, self._sfd
        try:
            self._ssp = None
            self._shd = self._worker_holders[idx]
            self._sso = self._worker_sockets[idx]
            self._sfd = self._shd.get_fd()
            return super()._spawn_worker(idx, target, callback_loader)
        finally:
            self._ssp, self._shd, self._sso, self._sfd = original

    def _close_listener_sockets(self) -> None:
        for sock in self._worker_sockets:
            try:
                sock.close()
            except OSError:
                pass
        self._worker_sockets.clear()
        self._worker_holders.clear()

    def _unlink_pidfile(self) -> None:
        self._close_listener_sockets()
        # Prevent MPServer from trying to detach the first socket, which has
        # already been closed above.
        self._sso = None
        super()._unlink_pidfile()
