"""Serial CLI framing options and compatibility with the legacy MTU option."""

import pytest
from rich.text import Text
from smpclient.transport.serial import SMPSerialTransport
from typer.testing import CliRunner

from smpmgr import common, main


@pytest.mark.parametrize(
    ("length", "buffers", "legacy_mtu", "expected_mtu", "capacity"),
    [
        (None, None, None, 256, 169),
        (64, None, None, 128, 73),
        (None, 3, None, 384, 255),
        (64, 3, None, 192, 111),
        (16, 2, None, 32, 1),
        (None, None, 64, 64, 35),
    ],
)
def test_serial_framing(
    length: int | None,
    buffers: int | None,
    legacy_mtu: int | None,
    expected_mtu: int,
    capacity: int,
    capsys: pytest.CaptureFixture[str],
) -> None:
    options = common.Options(
        timeout=10,
        transport=common.TransportDefinition(port="/dev/test", ble=None, ip=None),
        mtu=legacy_mtu,
        baudrate=9600,
        line_length=length,
        line_buffers=buffers,
    )
    transport = common.get_smpclient(options)._transport
    assert isinstance(transport, SMPSerialTransport)
    assert transport._conn.baudrate == 9600
    assert (transport.mtu, transport.max_unencoded_size) == (expected_mtu, capacity)
    transport.initialize(512)
    assert (transport.mtu, transport.max_unencoded_size) == (expected_mtu, capacity)
    assert ("--mtu is deprecated" in capsys.readouterr().out) == (legacy_mtu is not None)


@pytest.mark.parametrize(
    ("args", "code", "message"),
    [
        (["--line-length", "7"], 2, "must be >= 8"),
        (["--line-length", "15", "--line-buffers", "2"], 2, "too small"),
        (["--line-buffers", "0"], 2, "line_buffers (0)"),
        (["--mtu", "8"], 2, "too small"),
        (["--mtu", "64", "--line-length", "64"], 1, "--mtu cannot be used"),
        (["--mtu", "64", "--line-buffers", "1"], 1, "--mtu cannot be used"),
    ],
)
def test_invalid_serial_options(args: list[str], code: int, message: str) -> None:
    result = CliRunner().invoke(main.app, ["--port", "/dev/test", *args, "os", "echo", "hi"])
    assert result.exit_code == code, result.output
    assert message in Text.from_ansi(result.output).plain
