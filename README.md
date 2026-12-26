# prompt-contract

> Compile-time and runtime typecheckers, schema fuzzers, and contract tests for LLM prompts and tool calls.

[![CI](https://github.com/hummbl-io/prompt-contract/actions/workflows/ci.yml/badge.svg)](https://github.com/hummbl-io/prompt-contract/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-MIT_OR_Apache--2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)

`prompt-contract` turns a subset of JSON Schema into prompt instructions and checks structured responses offline. It uses the Python standard library and needs no live LLM API keys.

---

## Features

- **Zero-Dependency Core**: 100% Python 3.11+ standard library.
- **Prompt Compiler**: Converts JSON Schemas into clear, unambiguous system prompt rule blocks with exact types, bounds, and enum constraints.
- **Negative Property Fuzzer**: Automatically generates type-confusion mutations, missing required fields, and unexpected property injection attacks to verify your agent tool handlers.
- **Offline Trace Verification**: Test agent trace histories and recorded outputs in CI/CD without burning API tokens.

---

## Installation

```bash
git clone https://github.com/hummbl-io/prompt-contract.git
cd prompt-contract
python -m pip install .
```

---

## Quickstart

### 1. Compile Schema to Prompt Instructions
```bash
prompt-contract compile --schema weather_schema.json
```

Output:
```markdown
### Output Contract
You MUST return a valid JSON object strictly complying with the following schema rules:

- `city` (MANDATORY, type: `string`): City name
- `is_raining` (MANDATORY, type: `boolean`)
- `temperature_c` (MANDATORY, type: `number`) (Bounds: >= -90.0, <= 60.0)
- `condition` (OPTIONAL, type: `string`). Allowed values: ['sunny', 'cloudy', 'rainy']

**Strict Constraints**:
1. Do NOT include markdown code fences or explanatory prose around the JSON.
2. Extra unspecified properties are FORBIDDEN.
3. Every mandatory field MUST be present with the exact specified type.
```

### 2. Verify Output Payload
```bash
prompt-contract verify --schema weather_schema.json --payload output.json
```

Use a trusted object schema. The verifier checks top-level required fields,
declared types, enums and numeric bounds. Extra properties fail by default.
Use `--allow-extra` to permit them. Nested objects and arrays must contain
JSON data, but the verifier does not apply nested schemas, `items` or `$ref`.

Use one type name per field (`string`, `integer`, `number`, `boolean`,
`array`, `object` or `null`). Use a nonempty list for `enum`, finite numbers
for bounds and a Boolean for `nullable`. The Python compiler and verifier
raise `ValueError` for malformed rules even when the field is absent.
A valid rule with a nonconforming payload raises `ContractViolationError`.

Omit an optional field when its value is missing. To accept an explicit
`null` for a typed field, set `"nullable": true` (a project extension).
The CLI rejects duplicate keys and non-finite numbers in both input files.
When calling `validate_payload` directly, check for duplicate names during
decoding. A Python dictionary cannot preserve duplicate keys.

| Verify exit code | Meaning |
| --- | --- |
| `0` | The payload passed the supported checks. |
| `1` | The CLI could not read the input or apply the schema. |
| `2` | The payload broke a contract rule, or the CLI arguments were invalid. |

Validation errors identify declared fields and rules. They omit submitted
values and undeclared field names. Keep secrets out of schemas because
compiled prompts can include descriptions, allowed values and bounds.

### 3. Generate Adversarial Fuzz Tests
```bash
prompt-contract fuzz --schema weather_schema.json -n 5
```

---

## Python API

```python
from prompt_contract import compile_prompt_contract, validate_payload, ContractViolationError

schema = {
    "type": "object",
    "required": ["action", "status"],
    "properties": {
        "action": {"type": "string"},
        "status": {"type": "string", "enum": ["ok", "error"]}
    }
}

# Compile prompt
prompt_instructions = compile_prompt_contract(schema)

# Validate response
try:
    validate_payload({"action": "deploy", "status": "ok"}, schema)
    print("Valid!")
except ContractViolationError as e:
    print(f"Contract broken: {e.errors}")
```

---

## Security

Please [report security issues privately](SECURITY.md) using synthetic examples.

## License

Dual-licensed under MIT OR Apache-2.0. See [LICENSE](LICENSE), [LICENSE-MIT](LICENSE-MIT) and [LICENSE-APACHE](LICENSE-APACHE).
