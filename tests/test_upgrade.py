"""MCUboot image selection, activation and reset during an upgrade."""

from pathlib import Path
from types import SimpleNamespace
from typing import BinaryIO

import pytest
from smp.error import MGMT_ERR
from smp.image_management import ImageState
from smpclient.requests.image_management import ImageStatesRead, ImageStatesWrite
from smpclient.requests.os_management import ResetWrite
from typer.testing import CliRunner

from smpmgr import common, main

UpgradeServer = tuple[list[str | tuple[str, int]], dict[str, str | None]]


@pytest.fixture
def upgrade_server(monkeypatch: pytest.MonkeyPatch) -> UpgradeServer:
    events: list[str | tuple[str, int]] = []
    image_hash = bytes(range(32))
    failure: dict[str, str | None] = {"at": None}

    class Client:
        _address = 21
        _transport = object()

    async def connect(client: Client) -> None:
        events.append("connect")

    async def upload(client: Client, file: BinaryIO, slot: int) -> None:
        assert file.read() == b"signed-image"
        events.append(("upload", slot))
        if failure["at"] == "upload":
            raise RuntimeError("upload failed")

    async def request(
        client: Client,
        value: ImageStatesRead | ImageStatesWrite | ResetWrite,
        description: str | None = None,
    ) -> object:
        response: object
        if isinstance(value, ImageStatesRead):
            stage = "read"
            response = value._Response(
                images=[
                    ImageState(slot=0, version="1", hash=bytes(32), active=True),
                    ImageState(slot=1, version="2", hash=image_hash),
                ]
            )
        elif isinstance(value, ImageStatesWrite):
            assert value.hash == image_hash
            stage = "confirm" if value.confirm else "test"
            response = value._Response(images=[])
        else:
            assert isinstance(value, ResetWrite)
            stage = "reset"
            response = value._Response()
        events.append(stage)
        return value._ErrorV1(rc=MGMT_ERR.EUNKNOWN) if failure["at"] == stage else response

    info = SimpleNamespace(get_tlv=lambda kind: SimpleNamespace(value=image_hash))
    monkeypatch.setattr(main.ImageInfo, "load_file", lambda path: info)
    monkeypatch.setattr(main, "get_smpclient", lambda opts: Client())
    monkeypatch.setattr(common, "connect_with_spinner", connect)
    monkeypatch.setattr(main, "upload_with_progress_bar", upload)
    monkeypatch.setattr(main, "smp_request", request)
    return events, failure


@pytest.mark.parametrize("index", [0, 1])
def test_upgrade_marks_each_image_index_before_reset(
    tmp_path: Path, upgrade_server: UpgradeServer, index: int
) -> None:
    events, _ = upgrade_server
    image = tmp_path / "signed.bin"
    image.write_bytes(b"signed-image")
    args = ["--wirepas", "21", "upgrade", str(image)]
    if index:
        args += ["--slot", str(index)]
    result = CliRunner().invoke(main.app, args)
    assert result.exit_code == 0, result.output
    assert events == ["connect", ("upload", index), "read", "test", "reset"]


def test_upgrade_honors_explicit_confirmation(
    tmp_path: Path, upgrade_server: UpgradeServer
) -> None:
    events, _ = upgrade_server
    image = tmp_path / "signed.bin"
    image.write_bytes(b"signed-image")
    result = CliRunner().invoke(main.app, ["--wirepas", "21", "upgrade", "--confirm", str(image)])
    assert result.exit_code == 0, result.output
    assert events == ["connect", ("upload", 0), "confirm", "reset"]


def test_generic_format_keeps_its_default_activation(
    tmp_path: Path, upgrade_server: UpgradeServer
) -> None:
    events, _ = upgrade_server
    image = tmp_path / "generic.bin"
    image.write_bytes(b"signed-image")
    result = CliRunner().invoke(
        main.app, ["--wirepas", "21", "upgrade", "--format", "any", str(image)]
    )
    assert result.exit_code == 0, result.output
    assert events == ["connect", ("upload", 0), "reset"]


@pytest.mark.parametrize("stage", ["upload", "test", "reset"])
def test_upgrade_failure_never_reports_success(
    tmp_path: Path, upgrade_server: UpgradeServer, stage: str
) -> None:
    events, failure = upgrade_server
    failure["at"] = stage
    image = tmp_path / "signed.bin"
    image.write_bytes(b"signed-image")
    result = CliRunner().invoke(main.app, ["--wirepas", "21", "upgrade", str(image)])
    assert result.exit_code == 1
    assert "Upgrade complete" not in result.output
    if stage != "reset":
        assert "reset" not in events
