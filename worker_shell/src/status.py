"""Status file the worker writes for `worker-shell status`."""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class StatusFile:
    def __init__(self, path: Path, **fields: Any) -> None:
        self._path = path
        self._data: dict[str, Any] = {"pid": os.getpid(), "started_at": time.time(), **fields}

    def update(self, **fields: Any) -> None:
        self._data.update(fields, updated_at=time.time())
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data))
            tmp.replace(self._path)
        except OSError as exc:
            log.warning("cannot write status file %s: %s", self._path, exc)

    def get(self, field: str, default: Any = None) -> Any:
        return self._data.get(field, default)

    def bump(self, field: str) -> None:
        self.update(**{field: self._data.get(field, 0) + 1})


def read_status(path: Path) -> dict[str, Any] | None:
    """Returns the status of a live worker process, or None."""
    try:
        data = json.loads(path.read_text())
        os.kill(int(data["pid"]), 0)
    except PermissionError:
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return data
