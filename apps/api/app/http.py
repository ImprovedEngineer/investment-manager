import secrets
from typing import Annotated
from fastapi import Depends, Header
from sqlalchemy.inspection import inspect
from .core import config, jsonable
from .db import session


def authenticated(x_internal_token: Annotated[str | None, Header()] = None):
    if not config().internal_api_token or not secrets.compare_digest(
        x_internal_token or "", config().internal_api_token
    ):
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail="Internal service access only")


DB = Annotated[object, Depends(session)]


Auth = Depends(authenticated)


def serialize(row):
    return jsonable(
        {a.key: getattr(row, a.key) for a in inspect(row).mapper.column_attrs}
    )
