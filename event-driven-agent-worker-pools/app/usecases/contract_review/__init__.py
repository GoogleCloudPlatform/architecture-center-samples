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

"""Sample use case: contract risk review before an acquisition.

Before a company buys another company, its legal team checks that company's
contracts for risks, such as clauses that let a customer cancel if the company
changes owners, unlimited liability, or exclusivity commitments. The team
uploads the contracts (one file, or a ZIP file with many) and the agents review
every contract in parallel:

coordinator  contract classifier  unpacks the upload, identifies each contract (one task each)
specialist   contract reviewer    reviews one whole contract against the team's playbook
evaluator    review evaluator     verifies quotes and ratings; flags contracts for lawyer review

The agents are built with the Agent Development Kit (ADK), one file per agent
in agents/ (coordinator.py, specialist.py, evaluator.py). They're imported
lazily, so the pure parts of this package can be unit tested without Google
Cloud libraries.
"""

from . import logic

NAME = "contract_review"
SUPPORTED_TYPES = {".zip": "application/zip", ".md": "text/markdown", ".txt": "text/plain"}
OUTPUT_SUFFIX = "risk-report.md"


def warmup(role: str) -> None:
    """Imports the agents at worker startup, so dependency errors fail fast.

    Only the specialist and evaluator read the playbook (and only they can read
    the knowledge bucket), so only they load it.
    """
    from . import agents, playbook  # noqa: F401
    if role in ("specialist", "evaluator"):
        playbook.docs()


def screening_documents(content: bytes, mime: str, name: str) -> list:
    """Documents for Model Armor to screen: each contract in the upload."""
    return [(c["text"].encode(), "text/plain") for c in logic.unpack(content, mime, name)]


def plan(content: bytes, mime: str, name: str = "contract.md") -> list:
    contracts = logic.unpack(content, mime, name)
    if not contracts:
        return []
    from . import agents
    return agents.plan(contracts)


def work(task_input: dict) -> dict:
    from . import agents
    return agents.work(task_input)


def review(task_input: dict, result: dict) -> dict:
    from . import agents
    return agents.review(task_input, result)


def label(task_input: dict) -> str:
    """The contract's file name, shown in the report."""
    return task_input.get("name", "")


def summarize(result: dict) -> dict:
    findings = result.get("findings", [])
    return {
        "overall_risk": result.get("overall_risk"),
        "high": sum(1 for f in findings if f.get("risk") == "high"),
        "medium": sum(1 for f in findings if f.get("risk") == "medium"),
    }


def render(job: dict, tasks: list) -> str:
    return logic.render_report(job, tasks)
