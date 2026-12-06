"""Private transport envelope; identity is never a model-supplied tool argument."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TOKEN_META = "capyiot/userToken"
CORRELATION_META = "capyiot/correlationId"


class QueryReply(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    data: dict
    completeness: Literal["COMPLETE", "INCOMPLETE", "UNKNOWN"]
    freshness: Literal["UNKNOWN", "INSUFFICIENT", "FRESH"]
    truncated: bool = Field(strict=True)
    effectiveArguments: dict
    userId: str
    authorizationVersion: int = Field(ge=0, strict=True)
