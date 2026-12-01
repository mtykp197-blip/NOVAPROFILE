"""The client for the Rust sidecar."""

from __future__ import annotations

from .client import (
    SidecarClient,
    SidecarError,
    SidecarUnavailable,
    binary_path,
    is_available,
    iter_chunks,
    shared_client,
    shutdown,
)

__all__ = [
    "SidecarClient",
    "SidecarError",
    "SidecarUnavailable",
    "binary_path",
    "is_available",
    "iter_chunks",
    "shared_client",
    "shutdown",
]
