"""Action executors for MeshCore commands: builtin, template, shell, and plugin."""

from __future__ import annotations

import asyncio
import inspect
import os
import platform
import shlex
import time
from datetime import datetime, timezone
from typing import Any

import psutil

from mesh_gateway.ha_client import HomeAssistantClient
from mesh_gateway.plugins import PluginContext, PluginManager

BUILTIN_HANDLERS: dict[str, str] = {
    "ping": "Reply with pong and RF signal info (SNR / hops)",
    "help": "List commands allowed for the calling client's roles",
    "whoami": "Return client name, key prefix, and assigned roles",
    "status": "Concise host CPU, RAM, disk, load, and uptime summary",
    "time": "Current UTC and local server time",
}


class _SafeFormatDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _format_uptime(boot_time: float) -> str:
    secs = max(0, int(time.time() - boot_time))
    days, rem = divmod(secs, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {mins}m"
    return f"{mins}m"


class ActionExecutor:
    def __init__(
        self,
        plugin_manager: PluginManager,
        ha_client: HomeAssistantClient | None = None,
    ) -> None:
        self.plugin_manager = plugin_manager
        self.ha_client = ha_client

    async def execute(
        self,
        command: dict[str, Any],
        ctx: PluginContext,
        command_prefix: str = "!",
    ) -> str:
        action_type = command["action_type"]
        config = command.get("config") or {}

        if action_type == "builtin":
            return await self._run_builtin(config, ctx, command_prefix)
        if action_type == "template":
            return self._run_template(config, ctx)
        if action_type == "shell":
            return await self._run_shell(config, ctx)
        if action_type == "plugin":
            return await self._run_plugin(config, ctx)
        if action_type == "homeassistant":
            return await self._run_homeassistant(config, ctx)
        raise ValueError(f"Unsupported action_type: {action_type}")

    async def _run_builtin(
        self,
        config: dict[str, Any],
        ctx: PluginContext,
        command_prefix: str,
    ) -> str:
        handler = str(config.get("handler", "ping")).strip().lower()

        if handler == "ping":
            parts = ["pong"]
            meta = []
            if ctx.snr is not None:
                meta.append(f"SNR {ctx.snr:.1f}dB")
            if ctx.path_len is not None:
                if ctx.path_len in (0, 255):
                    meta.append("direct")
                else:
                    meta.append(f"{ctx.path_len} hop{'s' if ctx.path_len != 1 else ''}")
            if meta:
                parts.append(f"({', '.join(meta)})")
            return " ".join(parts)

        if handler == "help":
            allowed = ctx.authorized_commands
            if ctx.args:
                target = ctx.args.split()[0].lstrip(command_prefix).lower()
                for c in allowed:
                    if c["name"].lower() == target:
                        desc = c.get("description") or c["action_type"]
                        return f"{command_prefix}{c['name']}: {desc}"
                return f"No allowed command named '{target}'."
            if not allowed:
                return "No commands are assigned to your roles."
            names = ", ".join(f"{command_prefix}{c['name']}" for c in allowed)
            return f"Allowed ({len(allowed)}): {names}"

        if handler == "whoami":
            roles = [r["name"] for r in ctx.client.get("roles", [])]
            role_str = ", ".join(roles) if roles else "none"
            prefix = ctx.client.get("pubkey_prefix") or ctx.sender_key[:12]
            return f"{ctx.client.get('name', ctx.sender_name)} ({prefix}) | Roles: {role_str}"

        if handler == "status":
            cpu = await asyncio.to_thread(psutil.cpu_percent, 0.1)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            try:
                load1 = os.getloadavg()[0]
                load_str = f"Load {load1:.2f}"
            except OSError:
                load_str = ""
            up = _format_uptime(psutil.boot_time())
            mem_used_gb = mem.used / (1024**3)
            mem_tot_gb = mem.total / (1024**3)
            parts = [
                f"CPU {cpu:.0f}%",
                f"RAM {mem.percent:.0f}% ({mem_used_gb:.1f}/{mem_tot_gb:.0f}G)",
                f"Disk {disk.percent:.0f}%",
            ]
            if load_str:
                parts.append(load_str)
            parts.append(f"Up {up}")
            return " | ".join(parts)

        if handler == "time":
            now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
            now_local = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            return f"UTC {now_utc} | Local {now_local}"

        raise ValueError(f"Unknown builtin handler '{handler}'")

    def _run_template(self, config: dict[str, Any], ctx: PluginContext) -> str:
        template_text = str(config.get("text", ""))
        mapping = self._build_template_vars(ctx, shell_quote=False)
        return template_text.format_map(_SafeFormatDict(mapping))

    async def _run_shell(self, config: dict[str, Any], ctx: PluginContext) -> str:
        cmd_template = str(config.get("command", "")).strip()
        if not cmd_template:
            raise ValueError("Shell command template is empty")

        use_shell = bool(config.get("shell", True))
        allow_args = bool(config.get("allow_args", False))
        cwd_raw = str(config.get("cwd") or "").strip()
        cwd = cwd_raw if (cwd_raw and os.path.isdir(cwd_raw)) else None
        timeout = max(1, min(120, int(config.get("timeout_seconds", 15))))
        max_output_chars = max(64, min(8000, int(config.get("max_output_chars", 600))))
        extra_env = config.get("env") if isinstance(config.get("env"), dict) else {}

        env = os.environ.copy()
        for k, v in extra_env.items():
            env[str(k)] = str(v)
        env["MESHCORE_SENDER_NAME"] = ctx.sender_name
        env["MESHCORE_SENDER_KEY"] = ctx.sender_key
        env["MESHCORE_COMMAND"] = ctx.command_name
        env["MESHCORE_ARGS"] = ctx.args if allow_args else ""

        effective_ctx = ctx
        if not allow_args:
            effective_ctx = PluginContext(
                command_name=ctx.command_name,
                args="",
                argv=[],
                raw_text=ctx.raw_text,
                client=ctx.client,
                sender_key=ctx.sender_key,
                sender_name=ctx.sender_name,
                snr=ctx.snr,
                path_len=ctx.path_len,
                authorized_commands=ctx.authorized_commands,
                gateway_status=ctx.gateway_status,
            )

        if use_shell:
            mapping = self._build_template_vars(effective_ctx, shell_quote=True)
            rendered = cmd_template.format_map(_SafeFormatDict(mapping))
            proc = await asyncio.create_subprocess_shell(
                rendered,
                cwd=cwd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        else:
            mapping = self._build_template_vars(effective_ctx, shell_quote=False)
            raw_tokens = shlex.split(cmd_template)
            argv: list[str] = []
            for tok in raw_tokens:
                if tok == "{argv}" and allow_args:
                    argv.extend(effective_ctx.argv)
                else:
                    argv.append(tok.format_map(_SafeFormatDict(mapping)))
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise TimeoutError(f"Command timed out after {timeout}s")

        stdout = stdout_b.decode("utf-8", errors="replace").strip()
        stderr = stderr_b.decode("utf-8", errors="replace").strip()

        if proc.returncode != 0:
            err_msg = stderr or stdout or f"exit code {proc.returncode}"
            output = f"ERR({proc.returncode}): {err_msg}"
        else:
            output = stdout if stdout else (stderr if stderr else "OK")

        if len(output) > max_output_chars:
            output = output[: max_output_chars - 3].rstrip() + "..."
        return output

    async def _run_plugin(self, config: dict[str, Any], ctx: PluginContext) -> str:
        plugin_id = str(config.get("plugin", "")).strip()
        if not plugin_id:
            raise ValueError("No plugin handler configured")
        handler = self.plugin_manager.get_handler(plugin_id)
        if handler is None:
            raise ValueError(f"Plugin handler '{plugin_id}' not found (try reloading plugins)")

        timeout = max(1, min(120, int(config.get("timeout_seconds", 15))))
        if handler.is_async or inspect.iscoroutinefunction(handler.func):
            result = await asyncio.wait_for(handler.func(ctx), timeout=timeout)
        else:
            result = await asyncio.wait_for(asyncio.to_thread(handler.func, ctx), timeout=timeout)

        if result is None:
            return ""
        return str(result)

    async def _run_homeassistant(self, config: dict[str, Any], _ctx: PluginContext) -> str:
        if self.ha_client is None:
            raise RuntimeError("Home Assistant client is not initialized")

        operation = str(config.get("operation", "get_entity")).strip().lower()
        if operation == "get_entity":
            entities = config.get("entities")
            if not entities and config.get("entity_id"):
                entities = [
                    {
                        "entity_id": config.get("entity_id"),
                        "label": config.get("label", ""),
                        "attribute": config.get("attribute", ""),
                    }
                ]
            include_name = bool(config.get("include_name", True))
            separator = str(config.get("separator", " | "))
            return await self.ha_client.get_entities_formatted(
                entities=entities or [],
                include_name=include_name,
                separator=separator,
            )

        if operation == "command_ack":
            entity_id = str(config.get("entity_id", "")).strip()
            action = str(config.get("action", "toggle")).strip()
            ack_text = str(config.get("ack_text", ""))
            read_back_state = bool(config.get("read_back_state", True))
            read_back_delay_ms = int(config.get("read_back_delay_ms", 300))
            return await self.ha_client.run_action(
                entity_id=entity_id,
                action=action,
                ack_text=ack_text,
                read_back_state=read_back_state,
                read_back_delay_ms=read_back_delay_ms,
            )

        raise ValueError(f"Unsupported Home Assistant operation: {operation}")

    @staticmethod
    def _build_template_vars(ctx: PluginContext, shell_quote: bool) -> dict[str, str]:
        now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
        now_local = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        roles = ", ".join(r["name"] for r in ctx.client.get("roles", []))

        def q(val: str) -> str:
            return shlex.quote(val) if shell_quote else val

        data: dict[str, str] = {
            "sender_name": q(ctx.sender_name),
            "sender_key": q(ctx.sender_key),
            "sender_prefix": q(ctx.sender_key[:12]),
            "roles": q(roles),
            "command": q(ctx.command_name),
            "args": ctx.args,
            "args_quoted": shlex.quote(ctx.args),
            "time_utc": now_utc,
            "time_local": now_local,
            "hostname": platform.node(),
            "snr": f"{ctx.snr:.1f}" if ctx.snr is not None else "n/a",
            "path_len": str(ctx.path_len) if ctx.path_len is not None else "n/a",
        }
        for i in range(10):
            val = ctx.argv[i] if i < len(ctx.argv) else ""
            data[f"arg{i}"] = q(val)
        return data
