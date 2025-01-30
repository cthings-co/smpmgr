"""Wirepas transport selection and requests from the CLI."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from rich.text import Text
from smpclient import SMPClient
from smpclient.requests.image_management import ImageUploadWrite
from smpclient.requests.os_management import EchoWrite, MCUMgrParametersRead, ResetWrite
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
        transport=common.TransportDefinition(port=None, ble=None, ip=None, wirepas=22),
        mtu=mtu,
        baudrate=None,
        line_length=None,
        line_buffers=None,
    )
    client = common.get_custom_smpclient(options, CustomClient)
    assert isinstance(client, CustomClient)
    assert isinstance(client._transport, SMPWirepasTransport)
    assert client._transport.mtu == 512
    assert client.address == "22"


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        (["--ip", "localhost", "--csma-hops", "2"], "require --wirepas"),
        (["--port", "tty", "--sink-id", "sink1"], "require --wirepas"),
        (["--wirepas", "21", "--sink-id", " "], "--sink-id"),
        (["--wirepas", "21", "--csma-hops", "0"], "Invalid value"),
        (["--wirepas", "21", "--csma-hops", "16"], "Invalid value"),
        (["--wirepas", "-1"], "Invalid value"),
        (["--wirepas", "0"], "Invalid value"),
        (["--wirepas", str(0x80000000)], "unicast"),
        (["--wirepas", str(2**32)], "Invalid value"),
        (["--wirepas", "21", "--mtu", "4096"], "--mtu"),
        (["--wirepas", "21", "--timeout", "nan"], "--timeout"),
        (["--wirepas", "21", "--timeout", "inf"], "--timeout"),
        (["--wirepas", "21", "--timeout", "0"], "--timeout"),
        (["--wirepas", "21", "--timeout", "-2"], "--timeout"),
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
    sink.close.assert_called_once_with()
    factory.assert_called_once()
    assert factory.call_args.args == (21,)
    assert factory.call_args.kwargs.get("sink_ids", ("sink0",)) == ("sink0",)
    assert not factory.call_args.kwargs.get("is_unack_csma_ca", False)
    assert factory.call_args.kwargs["ep_src"] == 70 and factory.call_args.kwargs["ep_dst"] == 84
    sink.initialize_sink.assert_called_once_with()


def test_wirepas_route_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = MagicMock()

    def create(*, sink_id: str, csma_hops: int) -> MagicMock:
        assert (sink_id, csma_hops) == ("sink1", 2)
        return transport

    monkeypatch.setattr(common, "SMPWirepasTransport", create)
    options = common.Options(
        timeout=5,
        transport=common.TransportDefinition(port=None, ble=None, ip=None, wirepas=22),
        mtu=None,
        baudrate=None,
        line_length=None,
        line_buffers=None,
        sink_id="sink1",
        csma_hops=2,
    )
    assert common.get_custom_smpclient(options, SMPClient)._transport is transport


def test_legacy_client_rejects_explicit_route(monkeypatch: pytest.MonkeyPatch) -> None:
    def legacy(mtu: int = 512) -> None:
        pytest.fail("A requested route cannot fall back to the default sink")

    monkeypatch.setattr(common, "SMPWirepasTransport", legacy)
    result = CliRunner().invoke(
        main.app, ["--wirepas", "21", "--sink-id", "sink1", "--csma-hops", "2", "os", "echo", "hi"]
    )
    assert result.exit_code == 2, result.output
    assert "routing support" in Text.from_ansi(result.output).plain


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        (["--wirepas", "21"], 15.0),
        (["--wirepas", "21", "--timeout", "2"], 2.0),
        (["--ip", "localhost"], 2.0),
    ],
)
def test_transport_timeout(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str], expected: float
) -> None:
    connect = AsyncMock(side_effect=asyncio.TimeoutError)
    monkeypatch.setattr(common.SMPClient, "connect", connect)
    create = MagicMock(wraps=SMPClient)
    monkeypatch.setattr(common, "SMPClient", create)
    result = CliRunner().invoke(main.app, [*arguments, "os", "echo", "hello"])
    assert isinstance(result.exception, SystemExit)
    assert create.call_args.args[2] == expected


@pytest.mark.parametrize("stage", ["connect", "request", "upload", "request_and_close"])
def test_failed_sink_is_a_cli_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stage: str
) -> None:
    class SinkCtrlNoComms(Exception):
        pass

    factory = MagicMock()
    sink = factory.return_value
    monkeypatch.setitem(sys.modules, "wsctrl", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "wsctrl.sink_ctrl", SimpleNamespace(SinkController=factory))
    monkeypatch.setitem(
        sys.modules, "wsctrl.exceptions", SimpleNamespace(SinkCtrlNoComms=SinkCtrlNoComms)
    )
    if stage == "connect":
        message = "No selected sink is available"
        sink.initialize_sink.side_effect = SinkCtrlNoComms(message)
    else:
        message = "Sink sink0 rejected send"
        sink.send.side_effect = [None, SinkCtrlNoComms(message)]
        if stage == "request_and_close":
            sink.close.side_effect = SinkCtrlNoComms("Cleanup failed")

    async def receive() -> SimpleNamespace:
        params = MCUMgrParametersRead.loads(sink.send.call_args.args[0])
        response = params._Response(sequence=params.header.sequence, buf_size=512, buf_count=1)
        return SimpleNamespace(src=21, src_ep=84, dst_ep=70, payload=response.BYTES)

    sink.async_receive = receive
    args = ["os", "echo", "hello"]
    if stage == "upload":
        image = tmp_path / "test.bin"
        image.write_bytes(bytes(1024))
        args = ["upgrade", "--format=any", str(image)]
    result = CliRunner().invoke(main.app, ["--wirepas", "21", *args])
    assert result.exit_code == 1
    assert isinstance(result.exception, SystemExit), result.exception
    assert message in Text.from_ansi(result.output).plain
    assert "Traceback" not in result.output
    assert sink.send.call_count == (0 if stage == "connect" else 2)
    sink.close.assert_called_once_with()


@pytest.mark.parametrize("loss", ["request", "reply", "persistent"])
def test_upgrade_loses_tenth_packet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, loss: str
) -> None:
    """Drive the real CLI and SMP transport, including an actual receive deadline."""
    factory = MagicMock()
    sink = factory.return_value
    monkeypatch.setitem(sys.modules, "wsctrl.sink_ctrl", SimpleNamespace(SinkController=factory))
    image = tmp_path / "firmware.bin"
    firmware = bytes(range(256)) * 24
    image.write_bytes(firmware)
    stored = bytearray()
    attempts: list[int] = []
    resets = 0

    async def receive() -> SimpleNamespace:
        nonlocal resets
        frame = sink.send.call_args.args[0]
        if sink.send.call_count == 1:
            params = MCUMgrParametersRead.loads(frame)
            payload = params._Response(
                sequence=params.header.sequence, buf_size=512, buf_count=1
            ).BYTES
        elif len(stored) == len(firmware):
            reset = ResetWrite.loads(frame)
            resets += 1
            payload = reset._Response(sequence=reset.header.sequence).BYTES
        else:
            chunk = ImageUploadWrite.loads(frame)
            attempts.append(chunk.off)
            drop = sink.send.call_count == 10 or (
                loss == "persistent" and sink.send.call_count > 10
            )
            if (not drop or loss == "reply") and chunk.off == len(stored):
                stored.extend(chunk.data)
            if drop:
                await asyncio.Event().wait()
            payload = chunk._Response(sequence=chunk.header.sequence, off=len(stored)).BYTES
        return SimpleNamespace(src=21, src_ep=84, dst_ep=70, payload=payload)

    sink.async_receive = receive
    result = CliRunner().invoke(
        main.app, ["--wirepas", "21", "--timeout", "0.2", "upgrade", "--format=any", str(image)]
    )
    sink.close.assert_called_once_with()
    if loss == "persistent":
        assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
        assert sink.send.call_count == 13 and resets == 0
        assert "Upgrade complete" not in result.output
    else:
        assert result.exit_code == 0, result.exception
        assert stored == firmware and resets == 1
        assert attempts[8] == attempts[9]
        assert "Upgrade complete" in result.output


def test_rejected_oversized_echo_detaches_sink(monkeypatch: pytest.MonkeyPatch) -> None:
    factory = MagicMock()
    sink = factory.return_value
    monkeypatch.setitem(sys.modules, "wsctrl.sink_ctrl", SimpleNamespace(SinkController=factory))

    async def receive() -> SimpleNamespace:
        params = MCUMgrParametersRead.loads(sink.send.call_args.args[0])
        response = params._Response(sequence=params.header.sequence, buf_size=64, buf_count=1)
        return SimpleNamespace(src=21, src_ep=84, dst_ep=70, payload=response.BYTES)

    sink.async_receive = receive
    result = CliRunner().invoke(main.app, ["--wirepas", "21", "os", "echo", "x" * 100])
    assert result.exit_code == 1 and isinstance(result.exception, SystemExit)
    assert "maximum is 64" in result.output
    assert "Traceback" not in result.output
    sink.send.assert_called_once()
    sink.close.assert_called_once_with()
