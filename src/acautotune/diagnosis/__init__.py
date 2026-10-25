"""The causal knowledge base: symptom -> mechanism -> change.

The rules are data, so a mechanic can edit them; the playbook is the thing
that turns a complaint into one prescription at a time. The classifier
decides a symptom from a session's measurements, the resolver turns a rule's
candidate into one signed change in one car's own units, the verifier
checks a prediction against the session that followed it, and the atlas
remembers what the car did.
"""

from .atlas import Atlas, AtlasError, Measure, Response
from .classify import Diagnosis, Symptom, diagnose
from .playbook import Complaint, Playbook, Prescription, apply_order, order_key
from .prescribe import Change, Resolution, resolve, resolve_plan, watched
from .rules import Candidate, Rule, RuleError, Signature, default_rules, load_rules
from .verify import Verification, verify

__all__ = [
    "Atlas",
    "AtlasError",
    "Candidate",
    "Change",
    "Complaint",
    "Diagnosis",
    "Measure",
    "Playbook",
    "Prescription",
    "Resolution",
    "Response",
    "Rule",
    "RuleError",
    "Signature",
    "Symptom",
    "Verification",
    "apply_order",
    "default_rules",
    "diagnose",
    "load_rules",
    "order_key",
    "resolve",
    "resolve_plan",
    "verify",
    "watched",
]
