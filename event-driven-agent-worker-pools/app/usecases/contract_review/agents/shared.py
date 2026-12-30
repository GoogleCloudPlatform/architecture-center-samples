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

"""Settings shared by the contract review agents."""

import os

import adk_runner

# The Gemini model for every agent in this worker pool (the MODEL env var is set
# per worker pool in Terraform, so each agent type can use a different model).
# adk_runner.gemini() adds retries for transient model errors.
MODEL = adk_runner.gemini(os.environ.get("MODEL", "gemini-3.8-flash"))

# The clause types that the specialist reviews. Each one has a guidance file in
# the playbook: knowledge-base/contract_review/<clause type>.md.
CLAUSE_TYPES = [
    "change-of-control", "assignment", "termination", "limitation-of-liability",
    "indemnification", "exclusivity-non-compete", "auto-renewal", "governing-law",
    "confidentiality", "data-protection",
]
