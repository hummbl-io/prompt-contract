"""Offline verification of synthetic JSON inputs and diagnostic output."""

import json
import math
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from prompt_contract import (
    ContractViolationError,
    compile_prompt_contract,
    validate_payload,
)
from prompt_contract.cli import main

SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "number", "minimum": 0, "maximum": 5},
        "label": {"type": "string", "enum": ["ok"]},
        "details": {"type": "object"},
    },
}


class CommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.schema = Path(temp.name) / "schema.json"
        self.payload = Path(temp.name) / "payload.json"
        self.schema.write_text(json.dumps(SCHEMA), encoding="utf-8")

    def verify(self, raw, *options):
        self.payload.write_text(raw, encoding="utf-8")
        return self.invoke("verify", "--payload", str(self.payload), *options)

    def invoke(self, command, *options):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            status = main([command, "--schema", str(self.schema), *options])
        self.assertNotIn("Traceback", err.getvalue())
        if status:
            self.assertEqual(out.getvalue(), "")
        return status, err.getvalue()

    def test_valid_object_and_allow_extra(self):
        self.assertEqual(self.verify('{"score": 5, "label": "ok"}'), (0, ""))
        self.assertEqual(self.verify('{"extra": true}', "--allow-extra"), (0, ""))
        self.assertEqual(self.verify("[]")[0], 2)

    def test_duplicate_names_after_decoding(self):
        for raw in ('{"score":1,"score":2}', r'{"details":{"x":1,"\u0078":2}}'):
            with self.subTest(raw=raw):
                status, error = self.verify(raw)
                self.assertEqual(status, 1)
                self.assertIn("duplicate object key", error)

    def test_non_finite_input_including_extras(self):
        for value in ("NaN", "Infinity", "-Infinity", "1e400"):
            with self.subTest(value=value):
                status, error = self.verify(
                    '{"extra":[' + value + "]}", "--allow-extra"
                )
                self.assertEqual(status, 1)
                self.assertIn("non-finite number", error)

    def test_invalid_schema_input(self):
        for raw in (
            '{"properties":{"x":{},"x":{}}}',
            '{"minimum":NaN}',
            "[]",
            '{"type":"array"}',
            '{"properties":{"x":null}}',
            '{"required":"x"}',
        ):
            self.schema.write_text(raw, encoding="utf-8")
            with self.subTest(raw=raw):
                self.assertEqual(self.invoke("compile")[0], 1)
                self.assertEqual(self.verify("{}")[0], 1)

    def test_invalid_rules_fail_even_with_optional_field_omitted(self):
        for rule in (
            {"type": "strng"},
            {"type": ["string"]},
            {"type": {}},
            {"enum": "ok"},
            {"enum": {"x": 1}},
            {"enum": []},
            {"enum": 3},
            {"minimum": False},
            {"maximum": "4"},
            {"nullable": "true"},
        ):
            with self.subTest(rule=rule):
                schema = {"properties": {"optional": rule}}
                self.schema.write_text(json.dumps(schema), encoding="utf-8")
                self.assertEqual(self.invoke("compile")[0], 1)
                self.assertEqual(self.verify("{}")[0], 1)
                with self.assertRaises(ValueError):
                    validate_payload({}, schema)
                with self.assertRaises(ValueError):
                    compile_prompt_contract(schema)

    def test_deep_json_within_decoder_limits(self):
        nested = "[" * 600 + "1" + "]" * 600
        self.assertEqual(self.verify('{"details":{"items":' + nested + "}}"), (0, ""))

    def test_read_errors(self):
        self.assertEqual(self.invoke("verify", "--payload", str(self.payload))[0], 1)
        self.payload.write_bytes(b"\xff")
        self.assertEqual(self.invoke("verify", "--payload", str(self.payload))[0], 1)
        status, error = self.verify('{"label":')
        self.assertEqual(status, 1)
        self.assertIn("line 1, column", error)

    def test_rejected_values_and_unknown_keys_stay_out_of_stderr(self):
        raw = '{"score":987654,"label":"SYNTHETIC_VALUE","SYNTHETIC_KEY":1}'
        status, error = self.verify(raw)
        self.assertEqual(status, 2)
        self.assertIn("maximum", error)
        self.assertIn("enum", error)
        self.assertIn("Unexpected property", error)
        self.assertNotIn("SYNTHETIC", error)
        self.assertNotIn("987654", error)


class PayloadTests(unittest.TestCase):
    def test_reused_list_is_checked_once_per_call(self):
        class CountingList(list):
            visits = 0

            def __iter__(self):
                self.visits += 1
                return super().__iter__()

        shared = CountingList([1])
        data = {"details": {"first": shared, "again": [shared, shared]}}
        self.assertTrue(validate_payload(data, SCHEMA))
        self.assertEqual(shared.visits, 1)
        shared.append(math.nan)
        with self.assertRaises(ContractViolationError):
            validate_payload(data, SCHEMA)
        self.assertEqual(shared.visits, 2)

    def test_deep_enum_equality_and_boolean_mismatch(self):
        value, same, other = 1, 1.0, True
        for _ in range(1200):
            value, same, other = [value], [same], [other]
        schema = {"properties": {"field": {"enum": [same]}}}
        self.assertTrue(validate_payload({"field": value}, schema))
        with self.assertRaises(ContractViolationError):
            validate_payload({"field": other}, schema)

    def test_nonfinite_bounds_and_cyclic_choices_rejected(self):
        cycle = []
        cycle.append(cycle)
        for spec in ({"minimum": math.inf}, {"maximum": math.nan}, {"enum": cycle}):
            with self.assertRaises(ValueError):
                validate_payload({}, {"properties": {"optional": spec}})

    def test_optional_does_not_imply_nullable(self):
        self.assertTrue(validate_payload({}, SCHEMA))
        with self.assertRaises(ContractViolationError):
            validate_payload({"label": None}, SCHEMA)
        for required in ([], ["label"]):
            schema = {
                "required": required,
                "properties": {"label": {"type": "string", "nullable": True}},
            }
            self.assertTrue(validate_payload({"label": None}, schema))

    def test_null_only_field(self):
        schema = {"required": ["value"], "properties": {"value": {"type": "null"}}}
        self.assertTrue(validate_payload({"value": None}, schema))
        with self.assertRaises(ContractViolationError):
            validate_payload({"value": 0}, schema)

    def test_non_json_values(self):
        for value in (math.nan, math.inf, -math.inf, [math.nan], {1: "text"}, object()):
            with self.subTest(value=value), self.assertRaises(ContractViolationError):
                validate_payload({"extra": value}, SCHEMA, allow_extra_properties=True)
        cycle = []
        cycle.append(cycle)
        with self.assertRaises(ContractViolationError):
            validate_payload({"details": {"cycle": cycle}}, SCHEMA)

    def test_enum_distinguishes_booleans_from_numbers(self):
        for choice, value in ((1, True), (False, 0), ({"list": [1]}, {"list": [True]})):
            schema = {"properties": {"option": {"enum": [choice]}}}
            with self.subTest(choice=choice), self.assertRaises(ContractViolationError):
                validate_payload({"option": value}, schema)
            self.assertTrue(validate_payload({"option": choice}, schema))
        self.assertTrue(
            validate_payload({"n": 1.0}, {"properties": {"n": {"enum": [1]}}})
        )

    def test_exception_keeps_declared_name_and_hides_values(self):
        with self.assertRaises(ContractViolationError) as caught:
            validate_payload({"score": -987654, "label": "SYNTHETIC_VALUE"}, SCHEMA)
        self.assertIn("score", str(caught.exception))
        self.assertNotIn("SYNTHETIC", str(caught.exception))
        self.assertNotIn("987654", str(caught.exception))
