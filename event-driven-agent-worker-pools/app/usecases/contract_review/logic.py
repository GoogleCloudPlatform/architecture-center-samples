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

"""Pure contract review logic with no Google Cloud dependencies (unit tested)."""

import io
import pathlib
import re
import zipfile

import common

CONTRACT_SUFFIXES = (".md", ".txt")
# Limit on the expanded contracts in one ZIP file. A small ZIP file can expand to
# gigabytes, which would exhaust the coordinator's memory.
MAX_UNZIPPED_BYTES = 10 * 1024 * 1024
RISK_ORDER = {"high": 0, "medium": 1, "low": 2, "none": 3}
WS_RE = re.compile(r"\s+")
# Typographic quotes to their plain equivalents, so quotes match whatever style
# the contract or the model uses.
PLAIN_QUOTES = str.maketrans({
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"',
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'",
})


def unpack(content: bytes, mime: str, name: str) -> list:
    """Returns [{"name", "text"}] for each contract in an upload.

    A ZIP file is a set of contracts (for example, everything the legal team
    received for one acquisition). A single .md or .txt file is one contract.
    Raises RejectedUploadError if a ZIP file is damaged or its contracts are too large in total.
    """
    if mime == "application/zip":
        try:
            return _unzip(content, name)
        except zipfile.BadZipFile as exc:
            raise common.RejectedUploadError(f"{name} isn't a valid ZIP file: {exc}") from exc
    text = content.decode("utf-8", errors="replace").strip()
    return [{"name": pathlib.PurePosixPath(name).name, "text": text}] if text else []


def _unzip(content: bytes, name: str) -> list:
    contracts, total = [], 0
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        for info in sorted(archive.infolist(), key=lambda i: i.filename):
            path = pathlib.PurePosixPath(info.filename)
            hidden = any(part.startswith(".") for part in path.parts)
            if info.is_dir() or hidden or "__MACOSX" in path.parts:
                continue
            if path.suffix.lower() in CONTRACT_SUFFIXES:
                total += info.file_size
                if total > MAX_UNZIPPED_BYTES:
                    raise common.RejectedUploadError(
                        f"The contracts in {name} expand to more than "
                        f"{MAX_UNZIPPED_BYTES // 2**20} MB. Split them into smaller uploads.")
                # Read at most file_size bytes. The size in a ZIP file can be forged, and
                # archive.read() expands the whole file before it notices.
                with archive.open(info) as f:
                    text = f.read(info.file_size).decode("utf-8", errors="replace").strip()
                if text:
                    contracts.append({"name": path.name, "text": text})
    return contracts


def _normalize(text: str) -> str:
    if not isinstance(text, str):
        return ""
    return WS_RE.sub(" ", text.translate(PLAIN_QUOTES)).strip().lower()


def quote_found(quote: str, text: str) -> bool:
    """True if the quote appears in the contract, ignoring whitespace and case."""
    q = _normalize(quote)
    return bool(q) and q in _normalize(text)


def unverified_quotes(findings: list, text: str) -> list:
    """Clause types whose quoted text isn't in the contract (a sign of hallucination)."""
    return [f.get("clause_type", "?") for f in findings
            if f.get("risk") in ("high", "medium", "low") and not f.get("absent")
            and not quote_found(f.get("quote", ""), text)]


def overall_risk(findings: list) -> str:
    risks = [f.get("risk", "none") for f in findings] or ["none"]
    return min(risks, key=lambda r: RISK_ORDER.get(r, 3))


def render_report(job: dict, tasks: list) -> str:
    """Builds the consolidated contract risk report as Markdown. Tasks must be sorted by ID."""
    rows, details = [], []
    counts = {"high": 0, "medium": 0, "low": 0}
    for t in tasks:
        res = t.get("result") or {}
        name = t.get("label") or t["id"]
        findings = sorted(res.get("findings", []), key=lambda f: RISK_ORDER.get(f.get("risk"), 3))
        risky = [f for f in findings if f.get("risk") in counts]
        for f in risky:
            counts[f["risk"]] += 1
        status = "Approved" if t.get("verdict") == "approved" else "NEEDS LAWYER REVIEW"
        high = sum(1 for f in risky if f["risk"] == "high")
        medium = sum(1 for f in risky if f["risk"] == "medium")
        rows.append(f"| {name} | {res.get('contract_type', '?')} | "
                    f"{res.get('overall_risk', '?')} | {high} | {medium} | {status} |")

        details += [f"## {name}", "",
                    f"*Type: {res.get('contract_type', '?')}. Overall risk: "
                    f"{res.get('overall_risk', '?')}. Status: {status}.*", "",
                    res.get("summary") or res.get("blocked") or res.get("failed") or "_No review produced._", ""]
        for f in risky:
            where = "clause missing" if f.get("absent") else (f.get("section") or "section not given")
            details.append(f"- **{f['risk'].upper()}: {f.get('clause_type', '')}** "
                           f"({where}). {f.get('explanation', '')}")
            if f.get("quote") and not f.get("absent"):
                details.append(f"  > {f['quote']}")
        issues = t.get("issues") or []
        if issues:
            details.append("")
            details += [f"- Reviewer note: {issue}" for issue in issues]
        details.append("")

    flagged = sum(1 for t in tasks if t.get("verdict") != "approved")
    omitted = job.get("omitted", 0)
    warning = [
        f"> **Warning:** {omitted} of {len(tasks) + omitted} contracts weren't reviewed, because "
        f"the upload exceeds the limit of {len(tasks)} contracts for each job. Upload the "
        "remaining contracts separately.",
        "",
    ] if omitted else []
    header = [
        f"# Contract risk report: {job.get('source_name', job.get('id', ''))}",
        "",
        *warning,
        f"- Job ID: `{job.get('id', '')}`",
        f"- Contracts reviewed: {len(tasks)}",
        f"- Findings: {counts['high']} high, {counts['medium']} medium, {counts['low']} low",
        f"- Contracts that need lawyer review: {flagged}",
        "",
        "> Draft generated by AI agents to help a legal team prioritize its review. It isn't "
        "legal advice. Contracts marked **NEEDS LAWYER REVIEW** have high-risk findings or "
        "findings that the evaluator couldn't verify.",
        "",
        "| Contract | Type | Overall risk | High | Medium | Status |",
        "|---|---|---|---|---|---|",
    ]
    return "\n".join(header + rows + [""] + details)
