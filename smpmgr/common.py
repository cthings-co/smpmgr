"""Common CLI helpers from rich, typer, click, etc."""

import asyncio
import inspect
import io
import logging
import sys
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, fields
from typing import Any, Final, Type, TypeVar

import typer
from rich import get_console
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn
from serial import SerialException
from smp.exceptions import SMPBadStartDelimiter
from smpclient import SMPClient
from smpclient.exceptions import SMPClientException, SMPValidationException
from smpclient.generics import SMPRequest, TEr1, TEr2, TRep
from smpclient.transport import SMPTransportDisconnected
from smpclient.transport.ble import SMPBLETransport
from smpclient.transport.serial import BufferParams, SMPSerialTransport
from smpclient.transport.udp import SMPUDPTransport
from smpclient.transport.wirepas import SMPWirepasTransport

logger = logging.getLogger(__name__)

TSMPClient = TypeVar(
    "TSMPClient",
    bound=SMPClient,
)


@dataclass(frozen=True)
class TransportDefinition:
    port: str | None
    ble: str | None
    ip: str | None
    wirepas: int | None = None

    def __post_init__(self) -> None:
        selected = [
            f"--{field.name}" for field in fields(self) if getattr(self, field.name) is not None
        ]
        if len(selected) > 1:
            raise typer.BadParameter(f"Choose one transport; received {', '.join(selected)}.")


@dataclass(frozen=True)
class Options:
    timeout: float
    transport: TransportDefinition
    mtu: int | None
    baudrate: int | None
    line_length: int | None
    line_buffers: int | None
    sink_id: str | None = None
    csma_hops: int | None = None


DEFAULT_LINE_LENGTH: Final = 128
DEFAULT_LINE_BUFFERS: Final = 2


def get_custom_smpclient(options: Options, smp_client_cls: Type[TSMPClient]) -> TSMPClient:
    """Return an `SMPClient` subclass to the chosen transport or raise `typer.Exit`."""
    if options.transport.port is not None:
        logger.info(
            f"Initializing SMPClient with the SMPSerialTransport, {options.transport.port=}"
        )
        line_length = DEFAULT_LINE_LENGTH if options.line_length is None else options.line_length
        line_buffers = (
            DEFAULT_LINE_BUFFERS if options.line_buffers is None else options.line_buffers
        )
        if options.mtu is not None:
            if options.line_length is not None or options.line_buffers is not None:
                typer.echo("--mtu cannot be used with --line-length or --line-buffers.")
                raise typer.Exit(code=1)
            line_length, line_buffers = options.mtu, 1
            typer.echo(
                typer.style(
                    "Warning: --mtu is deprecated for serial transport."
                    " Use --line-length and --line-buffers instead."
                    f" --mtu {options.mtu} has been applied as"
                    f" --line-length {options.mtu} --line-buffers 1.",
                    fg=typer.colors.YELLOW,
                )
            )
        strategy = BufferParams(line_length=line_length, line_buffers=line_buffers)
        try:
            serial_transport = (
                SMPSerialTransport(strategy)
                if options.baudrate is None
                else SMPSerialTransport(strategy, baudrate=options.baudrate)
            )
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="serial transport") from exc
        return smp_client_cls(serial_transport, options.transport.port, options.timeout)
    elif options.transport.ble is not None:
        logger.info(f"Initializing SMPClient with the SMPBLETransport, {options.transport.ble=}")
        return smp_client_cls(
            SMPBLETransport(),
            options.transport.ble,
            options.timeout,
        )
    elif options.transport.ip is not None:
        logger.info(f"Initializing SMPClient with the SMPUDPTransport, {options.transport.ip=}")
        if options.mtu is not None:
            return smp_client_cls(
                SMPUDPTransport(mtu=options.mtu), options.transport.ip, options.timeout
            )
        else:
            return smp_client_cls(SMPUDPTransport(), options.transport.ip, options.timeout)
    elif options.transport.wirepas is not None:
        logger.info(
            f"Initializing SMPClient with SMPWirepasTransport, {options.transport.wirepas=}"
        )
        # Older packaged clients only accept an MTU. Never silently reroute a request.
        kwargs: dict[str, Any] = {}
        if options.sink_id is not None:
            kwargs["sink_id"] = options.sink_id
        if options.csma_hops is not None:
            kwargs["csma_hops"] = options.csma_hops
        if kwargs and not kwargs.keys() <= inspect.signature(SMPWirepasTransport).parameters.keys():
            raise typer.BadParameter("Install cthingsco-smpclient with Wirepas routing support")
        if options.mtu is not None:
            kwargs["mtu"] = options.mtu
        try:
            transport = SMPWirepasTransport(**kwargs)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--mtu") from exc
        return smp_client_cls(transport, str(options.transport.wirepas), options.timeout)
    else:
        typer.echo(
            f"A transport option is required; "
            f"one of [{', '.join(map(lambda x: '--' + x.name, fields(options.transport)))}]."
        )
        typer.echo("See smpmgr --help.")
        raise typer.Exit(code=1)


def get_smpclient(options: Options) -> SMPClient:
    """Return an `SMPClient` to the chosen transport or raise `typer.Exit`."""
    return get_custom_smpclient(options, SMPClient)


def replace_unencodable_output() -> None:
    """Write `?` for what stdout and stderr cannot encode, rather than raising."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")


def spinner_progress(console: Console) -> Progress:
    """A spinner and description that the console can draw."""
    return Progress(
        SpinnerColumn("line" if console.legacy_windows or console.options.ascii_only else "dots"),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    )


def _transport_errors() -> tuple[type[Exception], ...]:
    # Evaluated when an exception is raised. Importing wsctrl up front loads
    # native D-Bus dependencies even for serial, UDP and BLE commands.
    errors = sys.modules.get("wsctrl.exceptions")
    failures = (SMPTransportDisconnected, SMPClientException)
    if errors is None:
        return failures
    return (*failures, errors.SinkCtrlNoComms)


@contextmanager
def report_transport_errors() -> Iterator[None]:
    """Show transport failures without hiding unrelated exceptions."""
    try:
        yield
    except _transport_errors() as exc:
        message = exc.msg if isinstance(exc, SMPValidationException) else str(exc)
        typer.echo(f"Transport error: {message}", err=True)
        raise typer.Exit(code=1) from None


def run_command(smpclient: SMPClient, command: Callable[[], Awaitable[None]]) -> None:
    """Run one command and detach its Wirepas subscription before the loop closes."""

    async def run() -> None:
        await connect_with_spinner(smpclient)
        try:
            await command()
        finally:
            if isinstance(smpclient._transport, SMPWirepasTransport):
                failure = sys.exception()
                try:
                    await smpclient.disconnect()
                except Exception as exc:
                    if failure is None:
                        raise
                    logger.warning("Could not detach the Wirepas sink: %s", exc)

    with report_transport_errors():
        asyncio.run(run())


async def connect_with_spinner(smpclient: SMPClient) -> None:
    """Spin while connecting to the SMP Server; raises `typer.Exit` if connection fails."""
    with report_transport_errors(), spinner_progress(get_console()) as progress:
        connect_task_description = f"Connecting to {smpclient._address}..."
        connect_task = progress.add_task(description=connect_task_description, total=None)
        try:
            await smpclient.connect()
            progress.update(
                connect_task, description=f"{connect_task_description} OK", completed=True
            )
            return
        except asyncio.TimeoutError:
            logger.error("Transport error: connection timeout")
        except ImportError as e:
            if not isinstance(smpclient._transport, SMPWirepasTransport):
                raise
            logger.error("Wirepas transport error: %s", e)
        except SerialException as e:
            logger.error(f"Serial transport error: {e.__class__.__name__} - {e}")

        progress.update(
            connect_task, description=f"{connect_task_description} error", completed=True
        )
        raise typer.Exit(code=1)


async def smp_request(
    smpclient: SMPClient,
    request: SMPRequest[TRep, TEr1, TEr2],
    description: str | None = None,
    timeout_s: float | None = None,
) -> TRep | TEr1 | TEr2:
    with report_transport_errors(), spinner_progress(get_console()) as progress:
        description = description or f"Waiting for response to {request.__class__.__name__}..."
        task = progress.add_task(description=description, total=None)
        try:
            r = await smpclient.request(request, timeout_s)
            progress.update(task, description=f"{description} OK", completed=True)
            return r
        except asyncio.TimeoutError:
            progress.update(task, description=f"{description} timeout", completed=True)
            logger.error("Timeout waiting for response")
            raise typer.Exit(code=1)
        except SMPBadStartDelimiter:
            progress.update(task, description=f"{description} SMP error", completed=True)
            logger.error("Is the device an SMP server?")
            raise typer.Exit(code=1)
        except OSError as e:
            progress.update(task, description=f"{description} OS error", completed=True)
            logger.error(f"Connection to device lost: {e.__class__.__name__} - {e}")
            raise typer.Exit(code=1)
