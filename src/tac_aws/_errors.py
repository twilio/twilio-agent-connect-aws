"""Describe failures for logs without request or response content."""

from typing import get_args

from pydantic import BaseModel, ValidationError
from pydantic_core.core_schema import ErrorType

try:
    from botocore.exceptions import ClientError
except ImportError:  # botocore comes with the AWS extras
    ClientError = None

# Built-in pydantic messages come from the schema. Validator-raised ones can repeat the input.
_SCHEMA_MESSAGE_TYPES = frozenset(get_args(ErrorType)) - {"value_error", "assertion_error"}


def _field_names() -> set[str]:
    """Field names and aliases of every loaded pydantic model."""
    names: set[str] = set()
    models: list[type[BaseModel]] = [BaseModel]
    while models:
        model = models.pop()
        models.extend(model.__subclasses__())
        for name, field in model.model_fields.items():
            names.add(name)
            names.update(a for a in (field.alias, field.validation_alias) if isinstance(a, str))
    return names


def _location(loc: tuple[str | int, ...], field_names: set[str]) -> str:
    """List indexes and field names; anything else, such as a dict key, can be caller data."""
    return ".".join(
        str(part) if isinstance(part, int) or part in field_names else "*" for part in loc
    )


def describe_error(error: BaseException) -> str:
    """Describe a failure for logs, mirroring the core SDK's ``describe_error``.

    Validation errors give each field location and, for built-in checks, the
    message; validator messages and dict keys can repeat the input, so they're left out.
    AWS errors give the operation, status and error code, never the message,
    which can repeat the request. Other errors give their type and message.
    """
    if isinstance(error, ValidationError):
        field_names = _field_names()
        return "; ".join(
            f"{_location(err['loc'], field_names)}: "
            f"{err['msg'] if err['type'] in _SCHEMA_MESSAGE_TYPES else err['type']}"
            for err in error.errors(include_input=False, include_url=False)
        )
    if ClientError is not None and isinstance(error, ClientError):
        status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        code = error.response.get("Error", {}).get("Code")
        return f"{error.operation_name}: status {status}, error code {code}"
    return f"{type(error).__name__}: {error}"


def _hides_content(error: BaseException) -> bool:
    return isinstance(error, ValidationError) or (
        ClientError is not None and isinstance(error, ClientError)
    )


def traceback_is_safe(error: BaseException) -> bool:
    """False if the traceback, chained causes included, repeats what ``describe_error`` leaves out."""
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        if _hides_content(current):
            return False
        seen.add(id(current))
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return True
