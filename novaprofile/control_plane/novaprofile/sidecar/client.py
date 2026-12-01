"""The client for the Rust sidecar.

Why a sidecar at all
--------------------

The control plane is Python, and Python is the right language for the
schema, the generator and the API.  It is the wrong language for three
things that have to be exact and are easy to get subtly wrong:

* comparing a hundred thousand profiles for a collision without
  spending a second on it,
* watching a browser process tree and killing it without leaving
  orphans behind,
* holding a lock across processes.

The sidecar is a small Rust process that does those things.  It speaks
newline-delimited JSON over stdio, and the client below is the only
place in the code base that knows about the wire format.

The fallback
------------

The client falls back to an in-process implementation when the sidecar
binary is not there.  The two implementations must agree exactly -- the
wire format is the contract -- and the tests check that they do, so a
deployment without the binary behaves the same, only slower.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Final

__all__ = [
    "SidecarClient",
    "SidecarError",
    "SidecarUnavailable",
    "binary_path",
    "is_available",
]


class SidecarError(RuntimeError):
    """The sidecar answered with an error."""


class SidecarUnavailable(RuntimeError):
    """The sidecar could not be started."""


#: The name of the sidecar binary.
BINARY_NAME: Final[str] = "nova-sidecar.exe" if sys.platform == "win32" else "nova-sidecar"

#: The environment variable that points at the binary.
BINARY_ENV_VAR: Final[str] = "NOVA_SIDECAR_BINARY"

#: The environment variable that switches the sidecar off.
DISABLE_ENV_VAR: Final[str] = "NOVA_SIDECAR_DISABLE"

#: Where the binary is looked for, relative to the search roots.
_SEARCH_ROOTS: Final[tuple[str, ...]] = (
    "target/release",
    "target/debug",
)

def binary_path() -> Path | None:
    """Return the path of the sidecar binary, if it is there.

    The lookup order is deliberate:

    1. the environment variable, which is how a deployment points at
       a binary it built elsewhere,
    2. the build output next to this repository, which is where
       ``cargo build`` puts it,
    3. the ``PATH``.
    """

    override = os.environ.get(BINARY_ENV_VAR, "").strip()
    if override:
        candidate = Path(override)
        if candidate.is_file():
            return candidate

    here = Path(__file__).resolve()
    # .../novaprofile/control_plane/novaprofile/sidecar/client.py
    #
    # The Rust workspace sits beside the control plane in the
    # repository, and its build output is under ``sidecar/target``.
    # The lookup therefore walks up from the package and tries the
    # workspace's relative path at every level, so it does not depend
    # on how deep the package happens to be installed.
    for parent in here.parents:
        for root in _SEARCH_ROOTS:
            candidate = parent / "sidecar" / root / BINARY_NAME
            if candidate.is_file():
                return candidate
        candidate = parent / "novaprofile" / "sidecar" / "target" / "release" / BINARY_NAME
        if candidate.is_file():
            return candidate

    found = shutil.which(BINARY_NAME)
    if found:
        return Path(found)
    return None


def is_available() -> bool:
    """Whether the sidecar can be used."""

    if os.environ.get(DISABLE_ENV_VAR, "").strip().lower() in {"1", "true", "yes"}:
        return False
    return binary_path() is not None


class SidecarClient:
    """Talks to the sidecar over newline-delimited JSON.

    The client keeps one process alive for the lifetime of the object
    and serialises the requests through a lock, because the sidecar
    handles them in order and the caller may want to keep the order.
    """

    def __init__(self, binary: Path | None = None, *, roots: list[str] | None = None) -> None:
        self._binary = binary or binary_path()
        self._roots = roots or []
        self._process: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._next_id = 1

    # -- lifecycle ---------------------------------------------------------

    @property
    def available(self) -> bool:
        """Whether the sidecar is running."""

        return self._process is not None and self._process.poll() is None

    def start(self) -> None:
        """Start the sidecar process.

        Raises :class:`SidecarUnavailable` when the binary is missing.
        """

        if self.available:
            return
        binary = self._binary
        if binary is None or not binary.is_file():
            raise SidecarUnavailable(
                f"the sidecar binary was not found; looked for {BINARY_NAME}"
            )

        command = [str(binary), *self._roots]
        try:
            self._process = subprocess.Popen(  # noqa: S603 - explicit local binary
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except OSError as error:
            raise SidecarUnavailable(f"the sidecar could not be started: {error}") from error

    def close(self) -> None:
        """Stop the sidecar process."""

        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
            process.wait(timeout=5)
        except Exception:
            try:
                process.kill()
            except Exception:
                pass

    def __enter__(self) -> SidecarClient:
        self.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    # -- requests ----------------------------------------------------------

    def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """Send a request and return the result.

        Raises :class:`SidecarError` when the sidecar reports a failure.
        """

        if not self.available:
            self.start()
        process = self._process
        if process is None or process.stdin is None or process.stdout is None:
            raise SidecarUnavailable("the sidecar is not running")

        with self._lock:
            request_id = self._next_id
            self._next_id += 1
            request = {"id": request_id, "method": method, "params": params or {}}
            try:
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
                line = process.stdout.readline()
            except (BrokenPipeError, OSError) as error:
                raise SidecarUnavailable(f"the sidecar died: {error}") from error

        if not line:
            raise SidecarUnavailable("the sidecar closed the stream")

        try:
            response = json.loads(line)
        except json.JSONDecodeError as error:
            raise SidecarError(f"the sidecar sent something that is not JSON: {error}") from error

        if not response.get("ok"):
            raise SidecarError(str(response.get("error") or "the sidecar failed"))
        return response.get("result")

    # -- the methods the control plane uses --------------------------------

    def core_status(self) -> dict[str, Any]:
        """What the sidecar found on the disk."""

        result = self.call("core.status")
        return result if isinstance(result, dict) else {}

    def signatures(self, document: dict[str, Any]) -> list[dict[str, Any]]:
        """The group signatures of a profile document."""

        result = self.call("collision.signatures", {"document": document})
        return result if isinstance(result, list) else []

    def check_collision(
        self, document: dict[str, Any], profile_id: str = ""
    ) -> dict[str, Any]:
        """Whether a profile document collides with a committed one."""

        result = self.call(
            "collision.check", {"document": document, "profile_id": profile_id}
        )
        return result if isinstance(result, dict) else {}

    def commit(self, document: dict[str, Any], profile_id: str = "") -> int:
        """Record a profile's signatures."""

        result = self.call("collision.commit", {"document": document, "profile_id": profile_id})
        if isinstance(result, dict):
            return int(result.get("recorded", 0))
        return 0

    def reset(self) -> None:
        """Forget every committed signature."""

        self.call("collision.reset")


# --------------------------------------------------------------------------
# A process-wide client
# --------------------------------------------------------------------------

_CLIENT: SidecarClient | None = None
_CLIENT_LOCK = threading.Lock()


def shared_client() -> SidecarClient | None:
    """Return the process-wide sidecar client, if the sidecar is there.

    The client is started on first use and left running; it is a small
    process and it holds the signature registry in memory, which is
    what makes the collision check cheap.
    """

    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is not None:
            return _CLIENT
        if not is_available():
            return None
        client = SidecarClient()
        try:
            client.start()
        except SidecarUnavailable:
            return None
        _CLIENT = client
        return _CLIENT


def shutdown() -> None:
    """Stop the process-wide sidecar client."""

    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is not None:
            _CLIENT.close()
        _CLIENT = None


def iter_chunks(lines: Iterator[str]) -> Iterator[str]:
    """Yield the non-empty lines of an iterator.

    A helper for the tests and for the tooling that reads a sidecar
    transcript.
    """

    for line in lines:
        stripped = line.strip()
        if stripped:
            yield stripped
