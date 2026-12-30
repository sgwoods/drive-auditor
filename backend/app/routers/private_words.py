"""The words that mark something as private. They are settings on this computer, and changing them changes nothing in Drive."""

from __future__ import annotations

from contextlib import ExitStack
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import auth, config, private_words, sync
from ..deps import Reader, Slug, writer

router = APIRouter(prefix="/api/private-words")


class Word(BaseModel):
    word: Annotated[str, Field(max_length=60)]
    on: bool


@router.get("")
def words(conn: Reader) -> dict[str, Any]:
    settings = config.load_settings()
    found = private_words.counts(conn, settings)
    return {"words": [{"word": word, "added": word in settings.private_words_added, "count": found.get(word, 0)}
                      for word in sorted(private_words.chosen(settings))],
            "removed": sorted(word for word in settings.private_words_removed if word in settings.sensitive_words)}


@router.put("", status_code=204)
def change(body: Word, slug: Slug) -> None:
    settings = config.load_settings()
    known = settings.sensitive_words + settings.private_words_added
    word = body.word if body.word in known else private_words.tidy(body.word)
    if word not in known and (len(word) < 2 or not private_words.PLAIN.fullmatch(word)):
        raise HTTPException(400, "Use a word or short phrase of letters and numbers, at least two characters long.")
    with ExitStack() as held:
        # The words are shared by every account, so each one is locked before anything is saved.
        accounts = [held.enter_context(writer(meta["slug"])) for meta in auth.list_profiles() if config.db_path(meta["slug"]).exists()]
        settings = config.load_settings()
        added = [one for one in settings.private_words_added if one != word]
        removed = [one for one in settings.private_words_removed if one != word]
        if body.on and word not in settings.sensitive_words:
            added.append(word)
        elif not body.on and word in settings.sensitive_words:
            removed.append(word)
        config.save_settings({"private_words_added": added, "private_words_removed": removed})
        settings = config.load_settings()
        for conn in accounts:
            sync.rescore(conn, settings)
