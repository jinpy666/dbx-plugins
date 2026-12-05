#!/usr/bin/env python3
"""Regression tests for standalone MCP schema-checker probe classification."""

import importlib.util
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).with_name("mcp_schema_check.py")
SPEC = importlib.util.spec_from_file_location("mcp_schema_check", MODULE_PATH)
CHECKER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(CHECKER)


class UnavailableProbeTests(unittest.TestCase):
    def test_standalone_unavailable_tool_error_is_not_a_schema_failure(self):
        response = {
            "jsonrpc": "2.0",
            "id": 27,
            "result": {
                "content": [{"type": "text", "text": "UNAVAILABLE: scheduler requires resident DBX process"}],
                "isError": True,
                "resultType": "complete",
            },
        }

        self.assertTrue(CHECKER.is_unavailable_result(response))

    def test_regular_parameter_error_is_not_classified_as_unavailable(self):
        response = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "content": [{"type": "text", "text": "targetPath is required"}],
                "isError": True,
                "resultType": "complete",
            },
        }

        self.assertFalse(CHECKER.is_unavailable_result(response))


if __name__ == "__main__":
    unittest.main()
