from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from core.errors import ErrorCode
from db import CALL_URL_MAX_LENGTH, KEY_NAME_MAX_LENGTH

# Postgres text rejects NUL characters, so inputs refuse them with a 422
NO_NUL_PATTERN = r"^[^\x00]*$"
NoNulStr = Annotated[str, StringConstraints(pattern=NO_NUL_PATTERN)]
# Key name, spaces trimmed, never blank
KeyName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=KEY_NAME_MAX_LENGTH,
        pattern=NO_NUL_PATTERN,
    ),
]
# An http or https URL without spaces
WebUrl = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        max_length=CALL_URL_MAX_LENGTH,
        pattern=r"^https?://[^\s\x00]+$",
    ),
]


class DocModel(BaseModel):
    """A model the API shows; the docstring under each field documents it."""

    model_config = ConfigDict(use_attribute_docstrings=True)


class ApiError(DocModel):
    """The reply of a refused admin or auth request."""

    detail: str
    """What went wrong."""


class ErrorDetail(DocModel):
    """What went wrong."""

    code: ErrorCode
    """A stable error code; branch on this. Every value is in `ErrorCode`."""
    message: str
    """Readable detail; it can change."""


class ErrorReply(DocModel):
    """A failed scraper request."""

    success: bool = False
    """Always false."""
    call_id: int | None
    """The call log id; null for a bad client key, a refused request that never ran,
    a crawl poll or cancel, or a failed log write."""
    error: ErrorDetail
    """What went wrong."""


class ValidationIssue(DocModel):
    """1 problem with the request."""

    loc: list[str | int]
    """Where it is: `body`, `query`, or `path`, then the field."""
    msg: str
    """What is wrong."""
    type: str
    """Pydantic's error type, such as `missing`, `enum`, or `string_too_short`."""


class ValidationErrorOut(DocModel):
    """The reply of a request whose fields fail validation."""

    detail: list[ValidationIssue]
    """Every problem found."""


class Health(DocModel):
    """Server and database state."""

    status: str
    """`ok`: the server and Postgres answer. `error`: Postgres does not answer; the
    HTTP status is 503."""
    database: str
    """`ok`: Postgres answers. `unreachable`: Postgres does not answer."""
