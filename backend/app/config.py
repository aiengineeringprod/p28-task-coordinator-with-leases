"""Runtime configuration. Secrets arrive via the environment, never from source."""

import json
import os
from dataclasses import dataclass, field

from .contracts import Principal


@dataclass(frozen=True)
class Settings:
    database_url: str
    auth_keys: dict[str, Principal] = field(default_factory=dict)
    default_lease_seconds: int = 10
    min_lease_seconds: int = 1
    max_lease_seconds: int = 120

    @classmethod
    def from_env(cls) -> "Settings":
        keys = json.loads(os.environ["AUTH_KEYS"])
        if not isinstance(keys, dict) or not keys:
            raise ValueError("AUTH_KEYS must be a non-empty object")
        if any(len(key) < 32 or key.startswith("replace-") for key in keys):
            raise ValueError("Every API key must be random and at least 32 characters")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            auth_keys={key: Principal.model_validate(value) for key, value in keys.items()},
            default_lease_seconds=int(os.getenv("DEFAULT_LEASE_SECONDS", "10")),
            max_lease_seconds=int(os.getenv("MAX_LEASE_SECONDS", "120")),
        )
