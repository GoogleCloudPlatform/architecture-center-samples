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

"""Knowledge tools for the specialist agents (use-case agnostic).

By default, the specialist reads the use case's knowledge base through the
Google-managed Cloud Storage remote MCP server (STORAGE_MCP_URL). Only the
read-only tools are exposed to the agent (list_objects and read_object), and
access is governed by IAM: the specialist's service account needs the MCP Tool
User role and read access to the knowledge bucket, nothing else. There's no MCP
server to build or run.

A fresh toolset is created for each agent run: each Pub/Sub callback runs in its
own thread and event loop, MCP sessions belong to one event loop, and the access
token is refreshed if needed. The ADK runner closes the toolset after the run.
"""

import os
import threading

MCP_URL = os.environ.get("STORAGE_MCP_URL", "")
KNOWLEDGE_BASE_URI = os.environ.get("KNOWLEDGE_BASE_URI", "")
READ_ONLY_TOOLS = ["list_objects", "read_object"]
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

_lock = threading.Lock()
_credentials = None


def using_mcp() -> bool:
    return bool(MCP_URL and KNOWLEDGE_BASE_URI.startswith("gs://"))


def knowledge_location() -> tuple:
    """Returns (bucket, prefix) of the knowledge base, for example ("kb-bucket", "contract_review/")."""
    bucket, _, prefix = KNOWLEDGE_BASE_URI.removeprefix("gs://").partition("/")
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    return bucket, prefix


def _access_token() -> str:
    global _credentials
    import google.auth
    from google.auth.transport.requests import Request

    with _lock:
        if _credentials is None:
            _credentials, _ = google.auth.default(scopes=SCOPES)
        if not _credentials.valid:
            _credentials.refresh(Request())
        return _credentials.token


def knowledge_tools() -> list:
    """Tools for one agent run: the read-only Cloud Storage MCP toolset."""
    if not using_mcp():
        raise RuntimeError("Set STORAGE_MCP_URL and KNOWLEDGE_BASE_URI (gs://...) to use the knowledge tools.")
    from google.adk.tools.mcp_tool import McpToolset, StreamableHTTPConnectionParams

    return [McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=MCP_URL, headers={"Authorization": f"Bearer {_access_token()}"}),
        tool_filter=READ_ONLY_TOOLS,
    )]
