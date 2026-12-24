"""Example Python plugin handlers for MeshCore Command Gateway.

Any `.py` file placed in the configured `plugins/` directory (not starting with `_`) is
automatically discovered. Export handlers via `@command_handler(...)`,
functions named `handle_<name>(ctx)`, or a `HANDLERS = {...}` mapping.

Handlers may be synchronous or `async def` and receive a `PluginContext`.
"""

from __future__ import annotations

import platform
from datetime import datetime, timezone

from mesh_gateway.plugins import PluginContext, command_handler


@command_handler("echo", "Echo back the arguments sent with the command")
def echo(ctx: PluginContext) -> str:
    if not ctx.args:
        return f"Echo ({ctx.sender_name}): <empty>"
    return f"Echo: {ctx.args}"


@command_handler("sysinfo", "Return concise host OS and Python runtime info")
def sysinfo(ctx: PluginContext) -> str:
    now = datetime.now(timezone.utc).strftime("%H:%M:%SZ")
    return (
        f"Host {platform.node()} | {platform.system()} {platform.release()} | "
        f"Py {platform.python_version()} | {now}"
    )
