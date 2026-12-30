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

"""The three ADK agents of the contract review use case, one file per agent.

    coordinator.py  contract_classifier  identifies each contract; one task per contract
    specialist.py   contract_reviewer    reviews one whole contract against the playbook
    evaluator.py    review_evaluator     checks each review before it reaches the lawyers

Each file defines the agent (instructions, output schema, and tools) and the
step that runs it: plan(), work(), or review(). The pipeline calls these steps
through the use case interface in ../__init__.py. Shared settings, such as the
model and the clause types, are in shared.py.

Every specialist instance runs the same contract_reviewer agent, each on a
different contract. That's how the work runs in parallel: the specialist
worker pool scales out, not the number of agent types.
"""

from .coordinator import plan
from .evaluator import review
from .specialist import work

__all__ = ["plan", "work", "review"]
