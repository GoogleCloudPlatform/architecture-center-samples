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

"""Evaluator agent: checks each contract review before it reaches the lawyers.

Runs in the evaluator worker pool, once per reviewed task. The review is
checked in two layers:

1. Deterministic checks in code, which can't be talked out of: every quote must
   appear in the contract (a quote that doesn't is a sign of hallucination),
   and every high-risk finding goes to a lawyer.
2. The evaluator agent, which checks the ratings against the playbook and
   looks for risks that the specialist missed.

A task is approved only if both layers pass. Otherwise it's flagged for a
lawyer, with the reasons, and the job ends as awaiting review.
"""

import json
from typing import Literal

from google.adk.agents import LlmAgent
from google.genai import types
from pydantic import BaseModel

import adk_runner

from .. import logic, playbook
from .shared import MODEL

# Most reviewer notes to keep per contract, so the report stays readable.
MAX_ISSUES = 6


# Output schema: ADK makes the agent return exactly this structure.
class Evaluation(BaseModel):
    verdict: Literal["approved", "needs_review"]
    issues: list[str]


evaluator = LlmAgent(
    name="review_evaluator",
    model=MODEL,
    description="Checks an AI contract review for accuracy and completeness.",
    instruction=(
        "You check an AI review of a contract before lawyers see it. Using the "
        "contract text and the playbook guidance, check that each risk rating follows "
        "the guidance, that no significant risk in the contract was missed, and that "
        "each explanation matches the quoted text. Return needs_review with a short "
        "issue for each problem. Return approved only if the review is accurate and "
        "complete."
    ),
    output_schema=Evaluation,
)


def review(task_input: dict, result: dict) -> dict:
    """Returns {"verdict": "approved" | "needs_review", "issues": [...]} for one contract."""
    findings = result.get("findings", [])
    issues, verdict = [], "approved"

    # Layer 1: deterministic checks.
    missing = logic.unverified_quotes(findings, task_input["text"])
    if missing:
        verdict = "needs_review"
        issues.append("Quoted text not found in the contract for: " + ", ".join(missing))
    if any(f.get("risk") == "high" for f in findings):
        verdict = "needs_review"
        issues.append("High-risk findings require lawyer confirmation.")

    # Layer 2: the agent. It gets the playbook guidance for the clause types in the
    # findings directly (loaded in code), so it doesn't need tools.
    guidance = playbook.get(sorted({f.get("clause_type", "") for f in findings}))
    prompt = json.dumps({"contract": task_input["text"], "review": result, "playbook": guidance})
    out = adk_runner.run_structured(evaluator, [types.Part(text=prompt)])
    if out.get("verdict") != "approved":
        verdict = "needs_review"
    issues += [str(i) for i in out.get("issues", [])]
    return {"verdict": verdict, "issues": issues[:MAX_ISSUES]}
