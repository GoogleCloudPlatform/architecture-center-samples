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

"""Unit tests for Model Armor block detection in model_armor.py."""

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

import model_armor  # noqa: E402  (no Google Cloud imports at module load)


class ApiError(Exception):
    """Mimics client errors that expose an HTTP status code as `code`."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class BlockErrorTest(unittest.TestCase):
    def test_client_error_naming_model_armor_is_a_block(self):
        exc = ApiError(400, "Blocked by Model Armor floor setting: prompt injection detected")
        self.assertTrue(model_armor.is_block_error(exc))

    def test_wrapped_error_is_detected_through_the_cause(self):
        try:
            try:
                raise ApiError(400, "Request blocked by Model Armor")
            except ApiError as inner:
                raise RuntimeError("agent run failed") from inner
        except RuntimeError as outer:
            self.assertTrue(model_armor.is_block_error(outer))

    def test_throttling_is_never_a_block(self):
        exc = ApiError(429, "Resource exhausted while calling Model Armor")
        self.assertFalse(model_armor.is_block_error(exc))

    def test_server_error_is_never_a_block(self):
        self.assertFalse(model_armor.is_block_error(ApiError(503, "Model Armor unavailable")))

    def test_other_client_errors_are_not_blocks(self):
        self.assertFalse(model_armor.is_block_error(ApiError(403, "Permission denied")))
        self.assertFalse(model_armor.is_block_error(ApiError(404, "Model not found")))

    def test_message_without_status_code_falls_back_to_text(self):
        self.assertTrue(model_armor.is_block_error(ValueError("blocked by modelarmor")))
        self.assertFalse(model_armor.is_block_error(ValueError("timeout")))

    def test_enum_status_codes_are_supported(self):
        class Code:
            value = 400

        exc = ApiError(Code(), "Model Armor blocked the response")
        self.assertTrue(model_armor.is_block_error(exc))


class BlockReasonTest(unittest.TestCase):
    """Gemini reports a Model Armor block as a response block reason, not an error."""

    def test_model_armor_block_reason_raises_a_block_error(self):
        with self.assertRaises(model_armor.ModelArmorBlockedError) as ctx:
            model_armor.raise_if_blocked("MODEL_ARMOR", "Prompt injection detected")
        self.assertTrue(model_armor.is_block_error(ctx.exception))

    def test_enum_block_reason_and_jailbreak_are_supported(self):
        class Reason:
            value = "JAILBREAK"

        with self.assertRaises(model_armor.ModelArmorBlockedError):
            model_armor.raise_if_blocked(Reason(), None)

    def test_wrapped_block_error_is_detected(self):
        try:
            try:
                model_armor.raise_if_blocked("MODEL_ARMOR", "")
            except model_armor.ModelArmorBlockedError as inner:
                raise RuntimeError("agent run failed") from inner
        except RuntimeError as outer:
            self.assertTrue(model_armor.is_block_error(outer))

    def test_other_or_no_block_reason_does_nothing(self):
        model_armor.raise_if_blocked(None, None)
        model_armor.raise_if_blocked("SAFETY", "unsafe")
        model_armor.raise_if_blocked("STOP", None)


if __name__ == "__main__":
    unittest.main()
