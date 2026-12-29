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

"""Runs an ADK agent once, in a fresh in-memory session.

Gemini is called on Gemini Enterprise Agent Platform through ADC
(GOOGLE_GENAI_USE_VERTEXAI=TRUE, GOOGLE_CLOUD_PROJECT, GOOGLE_CLOUD_LOCATION).
"""

import asyncio
import os

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from google.genai import types

import model_armor

APP_NAME = "agent-worker-pools"
# Retries for transient model errors, such as 429 (quota) and 5xx, inside the
# Gemini client. Only the failed call is retried, instead of Pub/Sub redelivering
# the whole task and repeating every earlier model and tool call.
MODEL_RETRY_ATTEMPTS = int(os.environ.get("MODEL_RETRY_ATTEMPTS", "5"))


def gemini(model: str):
    """Returns the model for an LlmAgent, with retries configured (or the plain name if disabled)."""
    if MODEL_RETRY_ATTEMPTS <= 1:
        return model
    from google.adk.models import Gemini

    return Gemini(model=model, retry_options=types.HttpRetryOptions(
        attempts=MODEL_RETRY_ATTEMPTS, initial_delay=2, max_delay=60))


async def _run_async(agent: LlmAgent, parts: list) -> str:
    runner = InMemoryRunner(agent=agent, app_name=APP_NAME)
    try:
        session = await runner.session_service.create_session(app_name=APP_NAME, user_id="worker")
        final = ""
        async for event in runner.run_async(
            user_id="worker",
            session_id=session.id,
            new_message=types.Content(role="user", parts=parts),
        ):
            # A blocked call returns no content and a block reason, not an error.
            model_armor.raise_if_blocked(getattr(event, "error_code", None),
                                         getattr(event, "error_message", None))
            if event.is_final_response() and event.content and event.content.parts:
                final = "".join(p.text or "" for p in event.content.parts)
        return final
    finally:
        # Closes the agent's toolsets, such as an MCP connection (see adk_tools.py).
        await runner.close()


def run_structured(agent: LlmAgent, parts: list) -> dict:
    """Runs an agent that has an output_schema and returns its validated output as a dict.

    ADK enforces the schema on the final response (tools stay available during the
    run), so there's no JSON parsing or cleanup to maintain.
    """
    return agent.output_schema.model_validate_json(run(agent, parts)).model_dump()


def run(agent: LlmAgent, parts: list) -> str:
    """Returns the agent's final text response.

    Each Pub/Sub callback runs in its own thread, so each gets its own event loop.
    """
    return asyncio.run(_run_async(agent, parts))
