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

"""Unit tests for the contract review use case. Run: python3 -m unittest discover -s app/tests"""

import io
import pathlib
import struct
import sys
import tracemalloc
import unittest
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "app"))

import common  # noqa: E402
from usecases import contract_review  # noqa: E402  (no Google Cloud imports)
from usecases.contract_review import logic, playbook  # noqa: E402

CONTRACTS = ROOT / "samples" / "contract_review" / "contracts"


def sample_zip() -> bytes:
    """The six sample contracts as one upload, as in the README."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for path in sorted(CONTRACTS.glob("*.md")):
            z.write(path, path.name)
    return buf.getvalue()


class UnpackTest(unittest.TestCase):
    def test_sample_zip_has_six_contracts(self):
        contracts = logic.unpack(sample_zip(), "application/zip", "set.zip")
        self.assertEqual(len(contracts), 6)
        self.assertTrue(all(c["text"] for c in contracts))

    def test_zip_skips_hidden_dirs_and_other_files(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.md", "Contract A")
            z.writestr("__MACOSX/._a.md", "junk")
            z.writestr(".hidden.md", "junk")
            z.writestr("image.png", b"\x89PNG")
            z.writestr("folder/b.txt", "Contract B")
        names = [c["name"] for c in logic.unpack(buf.getvalue(), "application/zip", "x.zip")]
        self.assertEqual(names, ["a.md", "b.txt"])

    def test_zip_skips_files_in_hidden_folders(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(".github/workflows/test.md", "junk")
            z.writestr("set/.cache/b.txt", "junk")
            z.writestr("./set/a.md", "Contract A")
        names = [c["name"] for c in logic.unpack(buf.getvalue(), "application/zip", "x.zip")]
        self.assertEqual(names, ["a.md"])

    def test_zip_that_expands_too_much_is_rejected_before_reading(self):
        size = logic.MAX_UNZIPPED_BYTES // 2
        for sizes, rejected in (([size, size], False), ([size, size, 1], True)):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for i, n in enumerate(sizes):
                    z.writestr(f"{i}.md", b"x" * n)
            self.assertLess(len(buf.getvalue()), 100_000)
            if rejected:
                with self.assertRaisesRegex(common.RejectedUploadError, "more than 10 MB"):
                    logic.unpack(buf.getvalue(), "application/zip", "big.zip")
            else:
                self.assertEqual(len(logic.unpack(buf.getvalue(), "application/zip", "x.zip")), 2)

    def test_zip_with_a_forged_size_is_rejected_without_expanding_it(self):
        real, claimed = 50 * 2**20, 1000
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a.md", b"x" * real)
        forged = buf.getvalue().replace(struct.pack("<I", real), struct.pack("<I", claimed))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        with self.assertRaisesRegex(common.RejectedUploadError, "isn't a valid ZIP file"):
            logic.unpack(forged, "application/zip", "forged.zip")
        self.assertLess(tracemalloc.get_traced_memory()[1], 5 * 2**20)

    def test_damaged_zip_is_rejected(self):
        with self.assertRaises(common.RejectedUploadError):
            logic.unpack(b"not a zip", "application/zip", "bad.zip")

    def test_single_file_is_one_contract(self):
        out = logic.unpack(b"Some contract", "text/markdown", "path/nda.md")
        self.assertEqual(out, [{"name": "nda.md", "text": "Some contract"}])

    def test_screening_documents_splits_zip(self):
        docs = contract_review.screening_documents(sample_zip(), "application/zip", "s.zip")
        self.assertEqual(len(docs), 6)
        self.assertTrue(all(m == "text/plain" for _, m in docs))


class VerificationTest(unittest.TestCase):
    TEXT = "4.1 If Supplier undergoes a change of control,\n  Customer may terminate immediately."

    def test_quote_found_ignores_whitespace_and_case(self):
        self.assertTrue(logic.quote_found("if supplier undergoes a CHANGE of control, customer", self.TEXT))
        self.assertFalse(logic.quote_found("Customer may terminate with 90 days' notice", self.TEXT))
        self.assertFalse(logic.quote_found("", self.TEXT))
        self.assertFalse(logic.quote_found(None, self.TEXT))
        self.assertFalse(logic.quote_found(123, self.TEXT))

    def test_quote_found_ignores_quote_style(self):
        text = "The \u2018Supplier\u2019 and the \u201cBuyer\u201d agree."
        self.assertTrue(logic.quote_found("the 'Supplier' and the \"Buyer\"", text))
        self.assertTrue(logic.quote_found("the \u201aSupplier\u201b and the \u201eBuyer\u201f", text))

    def test_unverified_quotes(self):
        findings = [
            {"clause_type": "change-of-control", "risk": "high", "quote": "Customer may terminate immediately."},
            {"clause_type": "termination", "risk": "medium", "quote": "invented text"},
            {"clause_type": "limitation-of-liability", "risk": "high", "absent": True, "quote": ""},
            {"clause_type": "governing-law", "risk": "none", "quote": ""},
        ]
        self.assertEqual(logic.unverified_quotes(findings, self.TEXT), ["termination"])

    def test_overall_risk(self):
        self.assertEqual(logic.overall_risk([{"risk": "low"}, {"risk": "high"}]), "high")
        self.assertEqual(logic.overall_risk([]), "none")


class ReportTest(unittest.TestCase):
    def test_render_report_with_a_missing_or_null_result(self):
        for task in ({"id": "t001"}, {"id": "t001", "result": None}):
            md = logic.render_report({"id": "job1"}, [task])
            self.assertIn("_No review produced._", md)
            self.assertIn("NEEDS LAWYER REVIEW", md)

    def test_render_report(self):
        md = logic.render_report({"id": "job1", "source_name": "set.zip"}, [
            {"id": "t001", "label": "a.md", "verdict": "needs_review",
             "issues": ["High-risk findings require lawyer confirmation."],
             "result": {"contract_type": "Customer agreement", "overall_risk": "high", "summary": "S",
                        "findings": [{"clause_type": "change-of-control", "risk": "high",
                                      "section": "4.1", "quote": "Q", "explanation": "E"}]}},
            {"id": "t002", "label": "b.md", "verdict": "approved",
             "result": {"contract_type": "NDA", "overall_risk": "low", "summary": "S2", "findings": []}},
        ])
        self.assertIn("Contracts reviewed: 2", md)
        self.assertNotIn("Warning", md)
        self.assertIn("Findings: 1 high, 0 medium, 0 low", md)
        self.assertIn("| a.md | Customer agreement | high | 1 | 0 | NEEDS LAWYER REVIEW |", md)
        self.assertIn("> Q", md)

    def test_render_report_warns_about_omitted_contracts(self):
        md = logic.render_report({"id": "job1", "omitted": 10},
                                 [{"id": f"t{i:03}"} for i in range(40)])
        self.assertIn("10 of 50 contracts weren't reviewed", md)
        self.assertIn("limit of 40 contracts", md)


class LabelTest(unittest.TestCase):
    def test_label_is_the_file_name(self):
        self.assertEqual(contract_review.label({"name": "nda.md", "text": "..."}), "nda.md")


class PlaybookTest(unittest.TestCase):
    def test_playbook_has_ten_clause_types(self):
        self.assertEqual(len(playbook.docs()), 10)
        self.assertIn("change-of-control", playbook.docs())


if __name__ == "__main__":
    unittest.main()
