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
