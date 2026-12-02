"""Smoke checks executed inside the frozen Linux executable."""

from importlib import import_module

import typer

app = typer.Typer(name="check")


@app.command()
def wirepas() -> None:
    """Load the real sink and its native D-Bus dependencies without connecting."""
    controller = import_module("wsctrl.sink_ctrl").SinkController
    assert callable(controller)
