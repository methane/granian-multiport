from typing import ClassVar

from click.testing import CliRunner

from granian_multiport import cli as cli_module


class FakeServer:
    calls: ClassVar[list[tuple[str, dict[str, object]]]] = []

    def __init__(self, target, **kwargs):
        self.calls.append((target, kwargs))

    def serve(self):
        pass


def test_cli_uses_explicit_ports(monkeypatch):
    FakeServer.calls.clear()
    monkeypatch.setattr(cli_module, "MultiPortServer", FakeServer)

    result = CliRunner().invoke(
        cli_module.cli,
        ["--ports", "9000,9010,9020", "demo:app", "--interface", "asginl", "--no-log"],
    )

    assert result.exit_code == 0, result.output
    target, kwargs = FakeServer.calls.pop()
    assert target == "demo:app"
    assert kwargs["ports"] == (9000, 9010, 9020)
    assert kwargs["workers"] == 3
    assert kwargs["port"] == 9000


def test_cli_rejects_worker_count_mismatch():
    result = CliRunner().invoke(
        cli_module.cli,
        ["--ports", "9000,9010", "--workers", "3", "demo:app"],
    )

    assert result.exit_code == 2
    assert "--workers must match" in result.output


def test_cli_rejects_uds(tmp_path):
    result = CliRunner().invoke(
        cli_module.cli,
        ["--uds", str(tmp_path / "app.sock"), "demo:app"],
    )

    assert result.exit_code == 2
    assert "--uds cannot be combined" in result.output


def test_cli_help_documents_multiport_mode():
    result = CliRunner().invoke(cli_module.cli, ["--help"])

    assert result.exit_code == 0
    assert "--ports PORT[,PORT...]" in result.output
    assert "--backpressure" in result.output
