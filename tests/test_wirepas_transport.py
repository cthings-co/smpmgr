"""Wirepas transport selection and requests from the CLI."""

import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from rich.text import Text
from smpclient import SMPClient
from smpclient.requests.os_management import EchoWrite, MCUMgrParametersRead
from smpclient.transport.wirepas import SMPWirepasTransport
from typer.testing import CliRunner

from smpmgr import common, main


def test_wirepas_help() -> None:
    result = CliRunner().invoke(main.app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "--wirepas" in Text.from_ansi(result.output).plain


@pytest.mark.parametrize("mtu", [None, 512])
def test_wirepas_custom_client(mtu: int | None) -> None:
    class CustomClient(SMPClient):
        pass

    options = common.Options(
        timeout=10,
        transport=common.TransportDefinition(port=None, ble=None, ip=None, wirepas=0),
        mtu=mtu,
        baudrate=None,
        line_length=None,
        line_buffers=None,
    )
    client = common.get_custom_smpclient(options, CustomClient)
    assert isinstance(client, CustomClient)
    assert isinstance(client._transport, SMPWirepasTransport)
    assert client._transport.mtu == 512
    assert client.address == "0"


def test_serial_default_mtu_is_preserved() -> None:
    options = common.Options(
        timeout=10,
        transport=common.TransportDefinition(port="/dev/test", ble=None, ip=None),
        mtu=None,
        baudrate=None,
        line_length=None,
        line_buffers=None,
    )
    client = common.get_smpclient(options)
    assert client._transport.mtu == common.DEFAULT_LINE_LENGTH * common.DEFAULT_LINE_BUFFERS


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--wirepas", "-1"], "Invalid value"),
        (["--wirepas", str(2**32)], "Invalid value"),
        (["--wirepas", "21", "--mtu", "4096"], "--mtu"),
        (["--wirepas", "21", "--ip", "127.0.0.1"], "Choose one transport"),
    ],
)
def test_invalid_wirepas_options(arguments: list[str], message: str) -> None:
    result = CliRunner().invoke(main.app, [*arguments, "os", "echo", "hello"])
    assert result.exit_code == 2, result.output
    assert message in Text.from_ansi(result.output).plain


def test_missing_wirepas_backend_is_a_cli_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "wsctrl.sink_ctrl", None)
    result = CliRunner().invoke(main.app, ["--wirepas", "21", "os", "echo", "hello"])
    assert result.exit_code == 1, result.output
    assert "Wirepas transport error" in Text.from_ansi(result.output).plain


def test_os_echo_through_simulated_wirepas_sink(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the CLI and client against a simulated Wirepas sink."""
    factory = MagicMock()
    sink = factory.return_value
    calls: list[str] = []

    async def receive() -> SimpleNamespace:
        data = sink.send.call_args.args[0]
        if not calls:
            params = MCUMgrParametersRead.loads(data)
            calls.append("parameters")
            response = params._Response(sequence=params.header.sequence, buf_size=512, buf_count=1)
            payload = response.BYTES
        else:
            echo = EchoWrite.loads(data)
            calls.append(echo.d)
            payload = echo._Response(sequence=echo.header.sequence, r=echo.d).BYTES
        return SimpleNamespace(src=21, src_ep=84, dst_ep=70, payload=payload)

    sink.async_receive = AsyncMock(side_effect=receive)
    monkeypatch.setitem(sys.modules, "wsctrl", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "wsctrl.sink_ctrl", SimpleNamespace(SinkController=factory))
    result = CliRunner().invoke(main.app, ["--wirepas", "21", "os", "echo", "hello wirepas"])
    assert result.exit_code == 0, result.exception
    assert "hello wirepas" in Text.from_ansi(result.output).plain
    assert calls == ["parameters", "hello wirepas"]
    factory.assert_called_once_with(21, ep_src=70, ep_dst=84)
    sink.initialize_sink.assert_called_once_with()
