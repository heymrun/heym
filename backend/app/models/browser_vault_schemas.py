"""What the vault of a browser agent takes and returns. No response has a value."""

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.services.chat_browser.vault import MAX_DESCRIPTION_CHARS, MAX_KEY_CHARS


class VaultEntryUpdate(BaseModel):
    """An entry as it is to be from now on."""

    key: str = Field(max_length=MAX_KEY_CHARS, description="What the value is called.")
    # Its length is checked in the route: a validation error would send the value back.
    value: str | None = Field(
        default=None,
        repr=False,
        description=(
            "The new value. Missing, null, empty or only spaces keeps the saved one: a value is "
            "deleted with its entry only. No response returns it."
        ),
    )
    description: str = Field(
        default="",
        max_length=MAX_DESCRIPTION_CHARS,
        description="What it is for. The AI model reads this and the key, so neither is secret.",
    )
    site: str = Field(
        default="",
        max_length=2_000,
        description=(
            "The website it may be entered on. It is kept as a base address, such as example.com, "
            "which covers https, www, other subdomains and every page. Empty is the agent's own "
            "website, * is every website."
        ),
    )
    shared: bool = Field(
        default=False,
        description="Whether the people the browser agent is shared with use it in their runs.",
    )

    @field_validator("key")
    @classmethod
    def _one_line(cls, key: str) -> str:
        key = " ".join(key.split())
        if not key:
            raise ValueError("Enter a key.")
        return key

    @field_validator("description")
    @classmethod
    def _plain(cls, description: str) -> str:
        return " ".join(description.split())


class VaultEntryCreate(VaultEntryUpdate):
    """A new entry; it needs a value."""


class VaultEntryResponse(BaseModel):
    id: uuid.UUID
    key: str
    description: str
    site: str
    shared: bool
    unreadable: bool = Field(
        default=False,
        description="No configured encryption key reads the value; it has to be entered again.",
    )
    created_at: datetime
    updated_at: datetime
