from collections.abc import Iterable, Mapping
from typing import Any


class ConfigurationProblem(ValueError):
    """A user-facing problem with static text, never with request or provider values."""

    def __init__(self, field: str, problem: str) -> None:
        super().__init__(f"{field}: {problem}")


def configuration_error_detail(errors: Iterable[Mapping[str, Any]], default_field: str) -> str:
    problems = []
    for error in errors:
        kind = error["type"]
        path = error["loc"]
        if kind in {"extra_forbidden", "invalid_key"}:
            # The key itself is supplied by the caller, not a schema field.
            path = path[:-1]
        field = ".".join(map(str, path)) or default_field
        problem = "Invalid value" if kind in {"value_error", "assertion_error"} else error["msg"]
        problems.append(f"{field}: {problem}")
    return "; ".join(problems)
