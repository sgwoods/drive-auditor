"""Requests to an owner, as files that people hand over themselves. Changes here are local notes only. Every fix is a job, with a preview."""

from __future__ import annotations

import base64
import binascii
from typing import Annotated, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import asks
from ..deps import Reader, Slug, writer

router = APIRouter(prefix="/api/asks")


class Picked(BaseModel):
    ids: list[asks.FileId] = Field(min_length=1, max_length=asks.MOST_ITEMS)


class NewAsk(BaseModel):
    owner: asks.Address
    note: Annotated[str, Field(max_length=2000)] = ""
    items: list[asks.Item] = Field(min_length=1, max_length=asks.MOST_ITEMS)


class SaveAsk(BaseModel):
    note: Annotated[str, Field(max_length=2000)] = ""  # Only for an answer.


class OpenAsk(BaseModel):
    data: Annotated[str, Field(max_length=asks.MOST_BYTES * 4 // 3 + 4)]
    code: Annotated[str, Field(max_length=60)] = ""


class Declined(BaseModel):
    numbers: list[Annotated[int, Field(ge=0, lt=asks.MOST_ITEMS)]] = Field(min_length=1, max_length=asks.MOST_ITEMS)
    declined: bool


@router.get("")
def everything(conn: Reader) -> list[dict[str, Any]]:
    return asks.everything(conn)


@router.post("/options")
def options(body: Picked, conn: Reader) -> list[dict[str, Any]]:
    """Only reads. It's a POST because a long list doesn't fit in an address."""
    return asks.options(conn, body.ids)


@router.post("", status_code=201)
def create(body: NewAsk, slug: Slug) -> dict[str, Any]:
    with writer(slug) as conn:
        return asks.create(conn, body.owner, body.note, body.items)


@router.post("/open")
def open_file(body: OpenAsk, slug: Slug) -> dict[str, Any]:
    try:
        data = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError):
        raise asks.AskError("This file couldn't be read.") from None
    with writer(slug) as conn:
        return asks.open_file(conn, data, body.code)


@router.post("/{ask_id}/file")
def save(ask_id: str, body: SaveAsk, slug: Slug) -> dict[str, Any]:
    """The file goes to the browser's downloads. Nothing is written or sent from here."""
    with writer(slug) as conn:
        saved = asks.save(conn, ask_id, body.note)
    return {**saved, "data": base64.b64encode(saved["data"]).decode()}


@router.put("/{ask_id}/declined", status_code=204)
def decline(ask_id: str, body: Declined, slug: Slug) -> None:
    with writer(slug) as conn:
        asks.decline(conn, ask_id, body.numbers, body.declined)


@router.delete("/{ask_id}", status_code=204)
def remove(ask_id: str, slug: Slug) -> None:
    with writer(slug) as conn:
        asks.remove(conn, ask_id)
