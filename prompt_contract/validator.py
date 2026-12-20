"""Pure stdlib schema validator and contract enforcement engine."""

from __future__ import annotations

import math
from typing import Any


class ContractViolationError(Exception):
    """Raised when a payload violates the prompt contract schema."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(f"Contract violation ({len(errors)} error{'s' if len(errors) > 1 else ''}): {'; '.join(errors)}")


def _is_json_value(value: object) -> bool:
    """Check Python inputs too, including nested and explicitly allowed extra data."""
    if isinstance(value, float):
        return math.isfinite(value)
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _is_json_value(v) for k, v in value.items())
    return value is None or isinstance(value, (str, int, bool))


def _enum_equal(value: object, choice: object) -> bool:
    # Python equates True with 1 and False with 0, even inside containers.
    if isinstance(value, bool) or isinstance(choice, bool):
        return value is choice
    if isinstance(value, list) and isinstance(choice, list):
        return len(value) == len(choice) and all(
            _enum_equal(a, b) for a, b in zip(value, choice)
        )
    if isinstance(value, dict) and isinstance(choice, dict):
        return value.keys() == choice.keys() and all(
            _enum_equal(v, choice[k]) for k, v in value.items()
        )
    return value == choice


def validate_payload(
    payload: object,
    schema: dict[str, Any],
    allow_extra_properties: bool = False,
) -> bool:
    """Validate a JSON object against the supported top-level field rules.

    Raises ContractViolationError if any rule is broken.
    Returns True on success.
    """
    if not isinstance(payload, dict):
        raise ContractViolationError(["Payload must be a JSON object (dictionary)"])

    try:
        valid_json = _is_json_value(payload)
    except RecursionError:
        valid_json = False
    if not valid_json:
        raise ContractViolationError(["Payload must contain only finite, JSON-compatible data"])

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
            if expected_type != "null" and (expected_type is not None or key in required):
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
