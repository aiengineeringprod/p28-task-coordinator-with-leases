"""Authentication: X-API-Key maps to a principal. Unknown keys are denied by default."""

import hmac
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import APIKeyHeader

from .contracts import Principal
from .errors import DomainError

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def resolve_principal(keys: dict[str, Principal], presented: str | None) -> Principal:
    if presented:
        for configured, principal in keys.items():
            if hmac.compare_digest(presented, configured):
                return principal
    raise DomainError(401, "AUTHENTICATION_REQUIRED", "Provide a valid X-API-Key")


async def authenticate(
    request: Request, key: Annotated[str | None, Depends(api_key_header)]
) -> Principal:
    return resolve_principal(request.app.state.settings.auth_keys, key)


Identity = Annotated[Principal, Depends(authenticate)]
