"""Describe failures for logs without request or response content."""

from pydantic import ValidationError

try:
    from botocore.exceptions import ClientError
except ImportError:  # botocore comes with the AWS extras
    ClientError = None


def describe_error(error: BaseException) -> str:
    """Describe a failure for logs, mirroring the core SDK's ``describe_error``.

    Validation errors give each field location and message, never the input.
    AWS errors give the operation, status and error code, never the message,
    which can repeat the request. Other errors give their type and message.
    """
    if isinstance(error, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
            for err in error.errors(include_input=False, include_url=False)
        )
    if ClientError is not None and isinstance(error, ClientError):
        status = error.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        code = error.response.get("Error", {}).get("Code")
        return f"{error.operation_name}: status {status}, error code {code}"
    return f"{type(error).__name__}: {error}"


def traceback_is_safe(error: BaseException) -> bool:
    """False for errors whose traceback repeats what ``describe_error`` leaves out."""
    return not isinstance(error, ValidationError) and not (
        ClientError is not None and isinstance(error, ClientError)
    )
