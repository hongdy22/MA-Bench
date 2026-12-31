"""The reward.json contract, read in one place.

Graders may emit several spellings of "the grader failed" and varying `audit_required`
flags. Every consumer in eval/ reads a trial's rewards through `normalize`, so a fault or
an audit flag means the same thing across all aggregation scripts.
"""
import math

# The contract's primary fault flag plus backward-compatible spellings; any set flag
# marks an infrastructure/grader failure rather than a model score.
FAULT_KEY = "grader_failed"
LEGACY_FAULT_KEYS = ("internal_error", "grader_internal_error", "grader_error", "grader_crashed")
FAULT_KEYS = (FAULT_KEY,) + LEGACY_FAULT_KEYS
# Measurement-completeness flags: present and 0 indicates a grader fault.
COMPLETENESS_KEYS = ("measurement_valid", "measurement_complete", "score_complete")
# Interruptible graders persist earned credit after each stage, so a verifier timeout
# keeps partial credit under audit. Flag at 0 with the stage evidence key present is a
# valid partial score (always audited); without it, the grader failed before persisting.
INTERRUPTIBLE_KEYS = {"grading_complete": "grade_seconds"}
# Not a key: the label for a finite reward outside [0, 1] (a 0-100 legacy scale, 1.02), which
# breaks the contract rather than being missing.
OUT_OF_RANGE = "reward_out_of_range"


def _number(value):
    """A finite float, or None. Booleans are not rewards."""
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def normalize(rewards):
    """One trial's reward dict (legacy or contract) -> the contract's view of it.

    Returns dict(reward, valid, grader_failed, audit_required, fault, partial):
      reward          finite float in [0, 1], or None when the grader produced none
      valid           0/1, or None when the grader does not say
      grader_failed   1 when the grader declared its own fault under any spelling, or wrote a
                      reward outside [0, 1]
      audit_required  1 unless the grader explicitly wrote 0 (fail-safe); always 1 on a fault
                      or a partial score
      fault           which key declared the fault, OUT_OF_RANGE, or None
      partial         1 when an interruptible grader was stopped after persisting earned credit
    """
    rewards = rewards if isinstance(rewards, dict) else {}
    fault = next((k for k in FAULT_KEYS if rewards.get(k)), None)
    if fault is None:
        fault = next((k for k in COMPLETENESS_KEYS
                      if k in rewards and not rewards[k]), None)
    partial = False
    if fault is None:
        stopped = next((k for k in INTERRUPTIBLE_KEYS if k in rewards and not rewards[k]), None)
        if stopped is not None and INTERRUPTIBLE_KEYS[stopped] not in rewards:
            fault = stopped
        partial = stopped is not None and fault is None
    reward = _number(rewards.get("reward"))
    # Out of range is never a score: no mean, whatever else the record says.
    if reward is not None and not 0 <= reward <= 1:
        reward, fault = None, fault or OUT_OF_RANGE
    audit = rewards.get("audit_required", 1)
    flagged = fault is not None or partial or audit not in (0, False, "0")
    valid = rewards.get("valid")
    return {
        "reward": reward,
        "valid": None if valid is None else int(bool(valid)),
        "grader_failed": int(fault is not None),
        "audit_required": int(flagged),
        "fault": fault,
        "partial": int(partial and fault is None),
    }
