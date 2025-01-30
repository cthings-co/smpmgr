from typing import cast

import typer
from rich import print
from smpclient.requests.os_management import EchoWrite, ResetWrite

from smpmgr.common import Options, get_smpclient, run_command, smp_request

app = typer.Typer(name="os", help="The SMP OS Management Group.")


@app.command()
def echo(ctx: typer.Context, message: str) -> None:
    """Request that the SMP Server echo the given message."""

    options = cast(Options, ctx.obj)
    smpclient = get_smpclient(options)

    async def f() -> None:
        r = await smp_request(smpclient, EchoWrite(d=message))  # type: ignore
        print(r)

    run_command(smpclient, f)


@app.command()
def reset(ctx: typer.Context) -> None:
    """Request that the SMP Server reset the device."""

    options = cast(Options, ctx.obj)
    smpclient = get_smpclient(options)

    async def f() -> None:
        r = await smp_request(smpclient, ResetWrite())  # type: ignore
        print(r)

    run_command(smpclient, f)
