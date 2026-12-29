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

"""Model Armor screening of incoming documents (use-case agnostic).

Model Armor's native Agent Platform integration (project floor settings,
configured in Terraform) screens the agents' Gemini calls without code, but it
screens text only. Uploaded documents such as PDFs aren't screened inline, so
the coordinator screens every incoming document here with the Model Armor REST
API before any agent reads it.

Enabled when MODEL_ARMOR_TEMPLATE is set to
projects/<project>/locations/<region>/templates/<template_id>.
"""

import base64
import json
import os

TEMPLATE = os.environ.get("MODEL_ARMOR_TEMPLATE", "")
_session = None


def enabled() -> bool:
    return bool(TEMPLATE)


def _authorized_session():
    global _session
    if _session is None:
        import google.auth  # imported lazily so unit tests don't need it
        from google.auth.transport.requests import AuthorizedSession

        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        _session = AuthorizedSession(credentials)
    return _session


def screen_document(content: bytes, mime: str) -> dict:
    """Returns {"blocked": bool, "filters": [names of filters that matched]}."""
    location = TEMPLATE.split("/")[3]
    url = f"https://modelarmor.{location}.rep.googleapis.com/v1/{TEMPLATE}:sanitizeUserPrompt"
    if mime == "application/pdf":
        data = {"byteItem": {"byteDataType": "PDF", "byteData": base64.b64encode(content).decode()}}
    elif mime == "application/zip":
        raise ValueError("ZIP files can't be screened; the use case must split them (screening_documents)")
    else:
        data = {"text": content.decode("utf-8", errors="replace")}
    response = _authorized_session().post(url, json={"userPromptData": data}, timeout=60)
    response.raise_for_status()
    result = response.json().get("sanitizationResult", {})
    filters = [name for name, value in result.get("filterResults", {}).items()
               if '"MATCH_FOUND"' in json.dumps(value)]
    return {"blocked": result.get("filterMatchState") == "MATCH_FOUND", "filters": filters}


# Block reasons in a Gemini response when Model Armor floor settings block a call.
# Gemini doesn't raise an error for a block: it returns a response with no
# content and this block reason, which ADK reports as the event's error_code.
MODEL_ARMOR_BLOCK_REASONS = {"MODEL_ARMOR", "JAILBREAK"}


class ModelArmorBlockedError(Exception):
    """A Gemini call that Model Armor blocked. Not retryable."""

    blocked_by_model_armor = True


def raise_if_blocked(error_code, error_message) -> None:
    """Raises ModelArmorBlockedError if a model response was blocked by Model Armor."""
    code = getattr(error_code, "value", error_code)
    if code is not None and str(code).upper() in MODEL_ARMOR_BLOCK_REASONS:
        raise ModelArmorBlockedError(f"Model Armor blocked the model call ({code}): {error_message or ''}")


# Status codes that a retry can fix: request timeout, throttling, server errors.
RETRYABLE_CODES = {408, 429, 500, 502, 503, 504}
BLOCK_MARKERS = ("model armor", "modelarmor")


def _chain(exc: BaseException) -> list:
    """The error and its causes, because frameworks such as ADK wrap the Gemini
    client's errors."""
    chain, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        chain.append(exc)
        exc = exc.__cause__ or exc.__context__
    return chain


def _status_code(chain: list):
    """The first HTTP status code found in the error chain, or None."""
    for exc in chain:
        code = getattr(exc, "code", None)
        code = getattr(code, "value", code)  # some clients use enums
        if isinstance(code, int) and 100 <= code <= 599:
            return code
    return None


def is_block_error(exc: Exception) -> bool:
    """True if a Gemini call failed because Model Armor floor settings blocked it.

    A block is a ModelArmorBlockedError (raised from the response's block
    reason, see raise_if_blocked), or a client error (4xx) that names Model Armor. Throttling (429),
    timeouts, and server errors are transient and are never treated as blocks,
    even if their message mentions Model Armor, so they're still retried.
    """
    chain = _chain(exc)
    if any(getattr(e, "blocked_by_model_armor", False) for e in chain):
        return True
    code = _status_code(chain)
    if code is not None and (code in RETRYABLE_CODES or not 400 <= code < 500):
        return False
    text = " ".join(str(e) for e in chain).lower()
    return any(marker in text for marker in BLOCK_MARKERS)
