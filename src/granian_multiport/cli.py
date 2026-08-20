from __future__ import annotations

import copy
import sys
from functools import partial

import click
import granian.cli as granian_cli
from click.core import ParameterSource

from .server import MultiPortServer


def parse_ports(value: str | None) -> tuple[int, ...] | None:
    if value is None:
        return None

    try:
        ports = tuple(int(item.strip(), 10) for item in value.split(","))
    except ValueError:
        raise click.BadParameter("must be a comma-separated list of TCP ports") from None

    if not ports or any(not 1 <= port <= 65535 for port in ports):
        raise click.BadParameter("every port must be between 1 and 65535")
    if len(set(ports)) != len(ports):
        raise click.BadParameter("ports must be unique")
    return ports


@click.pass_context
def _run(ctx: click.Context, ports: str | None, **kwargs: object) -> None:
    if sys.platform == "win32":
        raise click.UsageError("granian-multiport does not support Windows")
    if kwargs["uds"] is not None:
        raise click.UsageError("--uds cannot be combined with multi-port workers")

    parsed_ports = parse_ports(ports)
    if parsed_ports is not None:
        workers_source = ctx.get_parameter_source("workers")
        if workers_source is not ParameterSource.DEFAULT and kwargs["workers"] != len(parsed_ports):
            raise click.UsageError("--workers must match the number of values in --ports")
        kwargs["workers"] = len(parsed_ports)
        kwargs["port"] = parsed_ports[0]

    original_server = granian_cli.Server
    granian_cli.Server = partial(MultiPortServer, ports=parsed_ports)
    try:
        granian_cli.cli.callback(**kwargs)
    finally:
        granian_cli.Server = original_server


def _build_cli() -> click.Command:
    ports_option = click.Option(
        ["--ports"],
        metavar="PORT[,PORT...]",
        help=("Explicit port for each worker. When omitted, --workers N and --port P use P through P+N-1."),
        envvar="GRANIAN_MULTIPORT_PORTS",
    )
    params = [ports_option, *(copy.copy(param) for param in granian_cli.cli.params)]
    return click.Command(
        name="granian-multiport",
        callback=_run,
        params=params,
        help=(
            "Run Granian with one TCP listening port per worker.\n\n"
            "APP is the application target to serve. All ordinary Granian "
            "options are accepted unchanged."
        ),
        context_settings=dict(granian_cli.cli.context_settings),
    )


cli = _build_cli()


def entrypoint() -> None:
    cli(auto_envvar_prefix="GRANIAN")
