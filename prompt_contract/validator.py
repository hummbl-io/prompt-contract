"""Pure stdlib schema validator and contract enforcement engine."""

from __future__ import annotations

import math
from typing import Any


class InvalidSchemaError(ValueError):
    """A supported schema keyword has an invalid value."""


class ContractViolationError(Exception):
    """Raised when a payload violates the prompt contract schema."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(
            f"Contract violation ({len(errors)} error{'s' if len(errors) > 1 else ''}): {'; '.join(errors)}"
        )


def _is_json_value(value: object) -> bool:
    """Walk each container once, distinguishing cycles from shared children."""
    active: set[int] = set()
    checked: set[int] = set()
    stack = [(value, False)]
    while stack:
        item, leaving = stack.pop()
        if isinstance(item, (dict, list)):
            identity = id(item)
            if leaving:
                active.remove(identity)
                checked.add(identity)
                continue
            if identity in active:
                return False
            if identity in checked:
                continue
            if isinstance(item, dict) and not all(isinstance(k, str) for k in item):
                return False
            active.add(identity)
            stack.append((item, True))
            children = item.values() if isinstance(item, dict) else item
            stack.extend((child, False) for child in children)
        elif isinstance(item, float):
            if not math.isfinite(item):
                return False
        elif item is not None and not isinstance(item, (str, int)):
            return False
    return True


def _enum_equal(value: object, choice: object) -> bool:
    """Compare JSON values without Python's implicit boolean-number equality."""
    pending = [(value, choice)]
    compared: set[tuple[int, int]] = set()
    while pending:
        left, right = pending.pop()
        if isinstance(left, (list, dict)):
            pair = (id(left), id(right))
            if pair in compared:
                continue
            compared.add(pair)
            if isinstance(left, list):
                if not isinstance(right, list) or len(left) != len(right):
                    return False
                pending.extend(zip(left, right))
            else:
                if not isinstance(right, dict) or left.keys() != right.keys():
                    return False
                pending.extend((v, right[k]) for k, v in left.items())
        elif isinstance(left, bool) or isinstance(right, bool):
            if left is not right:
                return False
        elif left != right:
            return False
    return True


_FIELD_TYPES = {"string", "integer", "number", "boolean", "array", "object", "null"}


def check_schema(schema: dict[str, Any]) -> None:
    """Reject malformed supported rules even when an optional field is absent."""
    if not isinstance(schema, dict) or schema.get("type", "object") != "object":
        raise InvalidSchemaError("Expected a schema for a JSON object")
    props = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(props, dict) or not all(isinstance(k, str) for k in props):
        raise InvalidSchemaError("Expected a properties object")
    if not isinstance(required, list) or not all(isinstance(k, str) for k in required):
        raise InvalidSchemaError("Expected a list of required names")
    for spec in props.values():
        if not isinstance(spec, dict):
            raise InvalidSchemaError("Expected a property definition")
        if "type" in spec:
            kind = spec["type"]
            if not isinstance(kind, str) or kind not in _FIELD_TYPES:
                raise InvalidSchemaError("Unsupported property type")
        if "nullable" in spec and not isinstance(spec["nullable"], bool):
            raise InvalidSchemaError("Expected a boolean nullable flag")
        if "enum" in spec:
            choices = spec["enum"]
            if (
                not isinstance(choices, list)
                or not choices
                or not _is_json_value(choices)
            ):
                raise InvalidSchemaError("Expected a nonempty list of JSON enum values")
        for name in ("minimum", "maximum"):
            if name in spec:
                limit = spec[name]
                if (
                    isinstance(limit, bool)
                    or not isinstance(limit, (int, float))
                    or (isinstance(limit, float) and not math.isfinite(limit))
                ):
                    raise InvalidSchemaError("Expected finite numeric bounds")


def validate_payload(
    payload: object,
    schema: dict[str, Any],
    allow_extra_properties: bool = False,
) -> bool:
    """Validate a JSON object against the supported top-level field rules.

    Raises ValueError for a malformed rule or ContractViolationError for bad data.
    Returns True on success.
    """
    check_schema(schema)
    if not isinstance(payload, dict):
        raise ContractViolationError(["Payload must be a JSON object (dictionary)"])

    if not _is_json_value(payload):
        raise ContractViolationError(
            ["Payload must contain only finite, JSON-compatible data"]
        )

    errors: list[str] = []
    props = schema.get("properties", {})
    required = schema.get("required", [])

    # Check required fields
    for req in required:
        if req not in payload:
            errors.append(f"Missing required property: {req!r}")

    # Diagnostics can be logged. Identify declared fields, never submitted values
    # or arbitrary names supplied by the payload.
    if not allow_extra_properties and any(key not in props for key in payload):
        errors.append("Unexpected property not declared in schema")

    for key, spec in props.items():
        if key not in payload:
            continue
        val = payload[key]
        expected_type = spec.get("type")
        label = f"Property {key!r}"
        numeric = isinstance(val, (int, float)) and not isinstance(val, bool)

        if val is None:
            if spec.get("nullable") is True:
                continue
            if expected_type != "null" and (
                expected_type is not None or key in required
            ):
                errors.append(f"{label} cannot be null")
                continue
        elif expected_type == "null":
            errors.append(f"{label} must be null")
        elif expected_type == "string" and not isinstance(val, str):
            errors.append(f"{label} must be a string")
        elif expected_type == "integer" and not (numeric and isinstance(val, int)):
            errors.append(f"{label} must be an integer")
        elif expected_type == "number" and not numeric:
            errors.append(f"{label} must be a number")
        elif expected_type == "boolean" and not isinstance(val, bool):
            errors.append(f"{label} must be a boolean")
        elif expected_type == "array" and not isinstance(val, list):
            errors.append(f"{label} must be a list/array")
        elif expected_type == "object" and not isinstance(val, dict):
            errors.append(f"{label} must be an object/dict")

        if "enum" in spec and not any(_enum_equal(val, item) for item in spec["enum"]):
            errors.append(f"{label} is not in the allowed enum")

        if numeric:
            if "minimum" in spec and val < spec["minimum"]:
                errors.append(f"{label} is below minimum")
            if "maximum" in spec and val > spec["maximum"]:
                errors.append(f"{label} exceeds maximum")

    if errors:
        raise ContractViolationError(errors)

    return True
