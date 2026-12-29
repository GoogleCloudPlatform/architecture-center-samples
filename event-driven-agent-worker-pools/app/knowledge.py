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

"""Knowledge bases that Terraform deploys to Cloud Storage (use-case agnostic).

Terraform uploads the Markdown files in knowledge-base/<use_case>/ to the
knowledge bucket and passes their location in KNOWLEDGE_BASE_URI
(gs://<bucket>/<use_case>/). Updating a knowledge base is a `terraform apply`;
it doesn't rebuild the image. Without KNOWLEDGE_BASE_URI (for example, in unit
tests), the files are read from the local knowledge-base/<use_case>/ directory.

The agents read the knowledge base through the Cloud Storage remote MCP server
(see adk_tools.py). This module is for code that needs documents by ID, such as
the evaluator's deterministic checks. For large knowledge bases, consider a
managed retrieval service such as Vertex AI Search.
"""

import os
import pathlib
import threading

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


class KnowledgeBase:
    """Loads a use case's knowledge base once per worker instance."""

    def __init__(self, use_case: str):
        self.use_case = use_case
        self._docs = None
        self._lock = threading.Lock()

    def _load(self) -> dict:
        uri = os.environ.get("KNOWLEDGE_BASE_URI", "")
        if uri:
            from google.cloud import storage  # imported lazily so tests don't need it

            bucket_name, _, prefix = uri.removeprefix("gs://").partition("/")
            blobs = storage.Client().list_blobs(bucket_name, prefix=prefix)
            return {pathlib.Path(b.name).stem: b.download_as_text()
                    for b in blobs if b.name.endswith(".md")}
        local = REPO_ROOT / "knowledge-base" / self.use_case
        return {p.stem: p.read_text(encoding="utf-8") for p in sorted(local.glob("*.md"))}

    def docs(self) -> dict:
        if self._docs is None:
            with self._lock:
                if self._docs is None:
                    self._docs = self._load()
        return self._docs

    def get(self, ids: list) -> list:
        d = self.docs()
        return [{"id": i, "text": d[i]} for i in ids if i in d]
