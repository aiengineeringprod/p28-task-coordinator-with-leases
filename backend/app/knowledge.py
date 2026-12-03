"""Allowlisted source reader for the Code Explained tab. Nothing outside this map is served."""

from pathlib import Path

from .errors import DomainError

APP_ROOT = Path(__file__).resolve().parent

SOURCE_MODULES: dict[str, str] = {
    "contracts": "contracts.py",
    "rules": "leases/rules.py",
    "common": "leases/common.py",
    "acquire": "leases/acquire.py",
    "renew": "leases/renew.py",
    "release": "leases/release.py",
    "reclaim": "leases/reclaim.py",
    "fenced_write": "leases/fenced_write.py",
    "service": "service.py",
    "policy": "policy.py",
    "scenarios": "scenarios.py",
    "store": "store.py",
    "main": "main.py",
}


def read_source(module: str) -> tuple[str, str]:
    relative = SOURCE_MODULES.get(module)
    if relative is None:
        raise DomainError(404, "SOURCE_NOT_ALLOWED", "That module is not on the allowlist")
    path = APP_ROOT / relative
    if not path.exists():
        raise DomainError(404, "SOURCE_NOT_FOUND", "The module is not available in this image")
    return relative, path.read_text(encoding="utf-8")
