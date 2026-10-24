"""The causal knowledge base: symptom -> mechanism -> change.

The rules are data, so a mechanic can edit them; the playbook is the thing
that turns a complaint into one prescription at a time.
"""

from .playbook import Complaint, Playbook, Prescription, apply_order, order_key
from .rules import Candidate, Rule, RuleError, default_rules, load_rules

__all__ = [
    "Candidate",
    "Complaint",
    "Playbook",
    "Prescription",
    "Rule",
    "RuleError",
    "apply_order",
    "default_rules",
    "load_rules",
    "order_key",
]
