import pytest
from granian.errors import ConfigurationError

from granian_multiport import server as server_module
from granian_multiport.server import MultiPortServer


def test_consecutive_ports():
    server = MultiPortServer("demo:app", port=8100, workers=3, log_enabled=False)

    assert server.ports == (8100, 8101, 8102)
    assert server.workers == 3


def test_explicit_ports_set_worker_count():
    server = MultiPortServer("demo:app", ports=(8100, 8200, 8300), log_enabled=False)

    assert server.ports == (8100, 8200, 8300)
    assert server.workers == 3
    assert server.bind_port == 8100


@pytest.mark.parametrize(
    "ports",
    [(), (0,), (65536,), (8100, 8100), (True,)],
)
def test_invalid_ports(ports):
    with pytest.raises(ConfigurationError):
        MultiPortServer("demo:app", ports=ports, log_enabled=False)


def test_explicit_ports_must_match_explicit_workers():
    with pytest.raises(ConfigurationError):
        MultiPortServer("demo:app", ports=(8100, 8200), workers=3, log_enabled=False)


@pytest.mark.parametrize(
    ("platform", "expected_holder_backlog"),
    [("linux", 1024), ("freebsd14", 1024), ("darwin", None)],
)
def test_listeners_are_bound_in_parent_without_reuseport(monkeypatch, platform, expected_holder_backlog):
    class FakeHolder:
        def __init__(self, fd, uds, backlog=None):
            self.fd = fd
            self.backlog = backlog

        def get_fd(self):
            return self.fd

    class FakeSocket:
        next_fd = 100

        def __init__(self, family, sock_type, protocol):
            self.fd = self.next_fd
            type(self).next_fd += 1
            self.options = []
            self.address = None
            self.backlog = None
            self.inheritable = False
            self.closed = False

        def fileno(self):
            return self.fd

        def setsockopt(self, level, option, value):
            self.options.append((level, option, value))

        def bind(self, address):
            self.address = address

        def listen(self, backlog):
            self.backlog = backlog

        def set_inheritable(self, inheritable):
            self.inheritable = inheritable

        def close(self):
            self.closed = True

    def fake_getaddrinfo(address, port, **kwargs):
        return [(server_module.socket.AF_INET, server_module.socket.SOCK_STREAM, 0, "", (address, port))]

    monkeypatch.setattr(server_module, "SocketHolder", FakeHolder)
    monkeypatch.setattr(server_module.sys, "platform", platform)
    monkeypatch.setattr(server_module.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(server_module.socket, "socket", FakeSocket)
    server = MultiPortServer("demo:app", ports=(8100, 8200), log_enabled=False)

    server._init_shared_socket()

    assert server._ssp is None
    assert [holder.get_fd() for holder in server._worker_holders] == [100, 101]
    assert [holder.backlog for holder in server._worker_holders] == [expected_holder_backlog] * 2
    assert [sock.address for sock in server._worker_sockets] == [("127.0.0.1", 8100), ("127.0.0.1", 8200)]
    assert all(
        sock.options == [(server_module.socket.SOL_SOCKET, server_module.socket.SO_REUSEADDR, 1)]
        for sock in server._worker_sockets
    )
    assert all(sock.inheritable for sock in server._worker_sockets)
