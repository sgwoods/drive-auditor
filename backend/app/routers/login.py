"""Whether Drive Auditor starts when the owner logs in. One setting for this Mac, not for each account."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from .. import login

router = APIRouter(prefix="/api")


class Choice(BaseModel):
    on: bool


@router.get("/login-start")
def get_login_start() -> dict[str, bool]:
    return login.status()


@router.put("/login-start")
def set_login_start(body: Choice) -> dict[str, bool]:
    if body.on:
        login.turn_on()
    else:
        login.turn_off()
    return login.status()
