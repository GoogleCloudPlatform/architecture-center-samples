# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit tests for adk_tools.py (no Google Cloud libraries needed)."""

import importlib
import pathlib
import sys
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))


def load(env: dict):
    with mock.patch.dict("os.environ", env, clear=False):
        import adk_tools
        return importlib.reload(adk_tools)


class AdkToolsTest(unittest.TestCase):
    def test_requires_mcp_configuration(self):
        tools = load({"STORAGE_MCP_URL": "", "KNOWLEDGE_BASE_URI": "gs://kb/contract_review/"})
        self.assertFalse(tools.using_mcp())
        with self.assertRaises(RuntimeError):
            tools.knowledge_tools()

    def test_mcp_needs_a_gcs_knowledge_base(self):
        tools = load({"STORAGE_MCP_URL": "https://storage.googleapis.com/storage/mcp",
                      "KNOWLEDGE_BASE_URI": ""})
        self.assertFalse(tools.using_mcp())

    def test_mcp_enabled_and_location(self):
        tools = load({"STORAGE_MCP_URL": "https://storage.googleapis.com/storage/mcp",
                      "KNOWLEDGE_BASE_URI": "gs://kb-bucket/contract_review/"})
        self.assertTrue(tools.using_mcp())
        self.assertEqual(tools.knowledge_location(), ("kb-bucket", "contract_review/"))
        self.assertEqual(tools.READ_ONLY_TOOLS, ["list_objects", "read_object"])

    def test_knowledge_location_adds_trailing_slash(self):
        tools = load({"STORAGE_MCP_URL": "https://storage.googleapis.com/storage/mcp",
                      "KNOWLEDGE_BASE_URI": "gs://kb-bucket/contract_review"})
        self.assertEqual(tools.knowledge_location(), ("kb-bucket", "contract_review/"))

        root_tools = load({"STORAGE_MCP_URL": "https://storage.googleapis.com/storage/mcp",
                           "KNOWLEDGE_BASE_URI": "gs://kb-bucket"})
        self.assertEqual(root_tools.knowledge_location(), ("kb-bucket", ""))


if __name__ == "__main__":
    unittest.main()
