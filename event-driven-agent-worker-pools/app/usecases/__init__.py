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

"""Use cases plug into the generic pipeline.

A use case is a package under usecases/ that exposes:

    NAME: str
    SUPPORTED_TYPES: dict[str, str]   # file suffix -> MIME type the coordinator accepts
    OUTPUT_SUFFIX: str                # suffix of the assembled output file
    plan(content: bytes, mime: str, name: str) -> list[dict]  # coordinator: one input per task
    work(task_input: dict) -> dict                          # specialist: task result
    review(task_input: dict, result: dict) -> dict          # evaluator: {"verdict": "approved"|"needs_review", "issues": [...]}
    summarize(result: dict) -> dict                         # small dict of fields to log
    render(job: dict, tasks: list[dict]) -> str             # assembled output (Markdown); each task has
                                                            # id, label, result, verdict, issues (no input)
    warmup(role: str) -> None                               # import dependencies / load data the role needs at startup

Optional:

    screening_documents(content, mime, name) -> list[(bytes, mime)]
                                     # documents for Model Armor to screen (default: the upload)
    label(task_input: dict) -> str   # short name of a task for the report (default: the task ID)

Task inputs are stored in Cloud Storage, not Firestore (claim check), so plan()
can return large inputs such as full documents.

The sample ships with the contract_review use case. To add a custom
use case, copy contract_review or create a new package under usecases/,
implement the required functions, add its knowledge base under
knowledge-base/<name>/, and set use_case in terraform.tfvars.
"""

import importlib

REQUIRED = ("NAME", "SUPPORTED_TYPES", "OUTPUT_SUFFIX", "plan", "work", "review", "summarize",
            "render", "warmup")


def load(name: str):
    module = importlib.import_module(f"usecases.{name}")
    missing = [attr for attr in REQUIRED if not hasattr(module, attr)]
    if missing:
        raise ImportError(f"use case {name!r} is missing {missing}")
    return module
