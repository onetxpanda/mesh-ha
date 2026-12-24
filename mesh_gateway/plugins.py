"""Dynamic Python plugin loader for MeshCore command handlers."""

from __future__ import annotations

import importlib.util
import inspect
import logging
import re
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

SAFE_FILENAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}\.py$")


def command_handler(name: str | None = None, description: str = "") -> Callable:
    """Decorator to mark a sync or async function inside a plugin module as a command handler."""

    def decorator(func: Callable) -> Callable:
        setattr(func, "_meshcore_handler_name", name or func.__name__)
        setattr(func, "_meshcore_handler_description", description or (inspect.getdoc(func) or "").splitlines()[0] if inspect.getdoc(func) else description)
        return func

    return decorator


@dataclass
class PluginContext:
    """Context object passed to every Python plugin handler."""

    command_name: str
    args: str
    argv: list[str]
    raw_text: str
    client: dict[str, Any]
    sender_key: str
    sender_name: str
    snr: float | None = None
    path_len: int | None = None
    authorized_commands: list[dict[str, Any]] = field(default_factory=list)
    gateway_status: dict[str, Any] = field(default_factory=dict)
    ha: Any = None


@dataclass
class LoadedHandler:
    handler_id: str  # "<module_stem>:<handler_name>"
    module_name: str
    handler_name: str
    description: str
    is_async: bool
    file_path: str
    func: Callable[[PluginContext], Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.handler_id,
            "module": self.module_name,
            "name": self.handler_name,
            "description": self.description,
            "is_async": self.is_async,
            "file": Path(self.file_path).name,
        }


class PluginManager:
    def __init__(self, plugins_dir: Path) -> None:
        self.plugins_dir = plugins_dir
        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        self._handlers: dict[str, LoadedHandler] = {}
        self._errors: list[dict[str, str]] = []
        self.reload()

    def reload(self) -> dict[str, Any]:
        new_handlers: dict[str, LoadedHandler] = {}
        new_errors: list[dict[str, str]] = []

        self.plugins_dir.mkdir(parents=True, exist_ok=True)
        for py_file in sorted(self.plugins_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            stem = py_file.stem
            mod_name = f"mesh_gateway_plugin_{stem}"
            try:
                spec = importlib.util.spec_from_file_location(mod_name, py_file)
                if spec is None or spec.loader is None:
                    raise RuntimeError(f"Could not create module spec for {py_file.name}")
                module = importlib.util.module_from_spec(spec)
                # Remove stale module entry before exec
                sys.modules.pop(mod_name, None)
                sys.modules[mod_name] = module
                spec.loader.exec_module(module)

                found_in_module = 0
                # 1. Explicit HANDLERS dict
                explicit = getattr(module, "HANDLERS", None)
                if isinstance(explicit, dict):
                    for hname, func in explicit.items():
                        if callable(func):
                            hid = f"{stem}:{hname}"
                            doc = (inspect.getdoc(func) or "").splitlines()[0] if inspect.getdoc(func) else ""
                            new_handlers[hid] = LoadedHandler(
                                handler_id=hid,
                                module_name=stem,
                                handler_name=str(hname),
                                description=getattr(func, "_meshcore_handler_description", "") or doc,
                                is_async=inspect.iscoroutinefunction(func),
                                file_path=str(py_file),
                                func=func,
                            )
                            found_in_module += 1

                # 2. Decorated @command_handler functions or handle_* functions
                for attr_name, obj in inspect.getmembers(module, inspect.isfunction):
                    if obj.__module__ != mod_name:
                        continue
                    decorated_name = getattr(obj, "_meshcore_handler_name", None)
                    if decorated_name:
                        hname = str(decorated_name)
                    elif attr_name.startswith("handle_"):
                        hname = attr_name[len("handle_") :]
                    else:
                        continue
                    hid = f"{stem}:{hname}"
                    if hid in new_handlers:
                        continue
                    doc = (inspect.getdoc(obj) or "").splitlines()[0] if inspect.getdoc(obj) else ""
                    new_handlers[hid] = LoadedHandler(
                        handler_id=hid,
                        module_name=stem,
                        handler_name=hname,
                        description=getattr(obj, "_meshcore_handler_description", "") or doc,
                        is_async=inspect.iscoroutinefunction(obj),
                        file_path=str(py_file),
                        func=obj,
                    )
                    found_in_module += 1

                logger.info("Loaded plugin %s (%d handler(s))", py_file.name, found_in_module)
            except Exception as exc:
                logger.exception("Failed loading plugin %s", py_file.name)
                new_errors.append(
                    {
                        "file": py_file.name,
                        "error": f"{type(exc).__name__}: {exc}",
                        "traceback": traceback.format_exc(),
                    }
                )

        self._handlers = new_handlers
        self._errors = new_errors
        return self.list_info()

    def get_handler(self, handler_id: str) -> LoadedHandler | None:
        return self._handlers.get(handler_id)

    def list_files(self) -> list[dict[str, Any]]:
        files = []
        for py_file in sorted(self.plugins_dir.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            stat = py_file.stat()
            files.append(
                {
                    "name": py_file.name,
                    "size_bytes": stat.st_size,
                    "handlers": [
                        h.to_dict() for h in self._handlers.values() if Path(h.file_path).name == py_file.name
                    ],
                }
            )
        return files

    def list_info(self) -> dict[str, Any]:
        return {
            "plugins_dir": str(self.plugins_dir),
            "handlers": [h.to_dict() for h in self._handlers.values()],
            "files": self.list_files(),
            "errors": list(self._errors),
        }

    def read_file(self, filename: str) -> str:
        path = self._resolve_safe_file(filename)
        if not path.exists():
            raise FileNotFoundError(f"Plugin file '{filename}' does not exist")
        return path.read_text(encoding="utf-8")

    def write_file(self, filename: str, content: str) -> dict[str, Any]:
        path = self._resolve_safe_file(filename)
        path.write_text(content, encoding="utf-8")
        return self.reload()

    def delete_file(self, filename: str) -> dict[str, Any]:
        path = self._resolve_safe_file(filename)
        if not path.exists():
            raise FileNotFoundError(f"Plugin file '{filename}' does not exist")
        path.unlink()
        return self.reload()

    def _resolve_safe_file(self, filename: str) -> Path:
        if not SAFE_FILENAME_RE.match(filename):
            raise ValueError(
                "Plugin filename must match [a-zA-Z0-9][a-zA-Z0-9_-]*.py (no slashes or leading dots)"
            )
        resolved = (self.plugins_dir / filename).resolve()
        if resolved.parent != self.plugins_dir.resolve():
            raise ValueError("Invalid plugin path")
        return resolved
