"""Review playbook for the contract review use case (knowledge-base/contract_review/)."""

from knowledge import KnowledgeBase

_kb = KnowledgeBase("contract_review")
docs = _kb.docs
get = _kb.get
