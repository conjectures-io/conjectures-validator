"""Execution budgets shared by the verifier and its worker.

Published task bytes remain immutable. Production verification grants at least the
current default budget, including to older tasks committed with a shorter deadline.
Non-production fixtures retain their declared deadlines.
"""

DEFAULT_TIMEOUT_SECONDS = 4 * 60 * 60
MAX_TIMEOUT_SECONDS = DEFAULT_TIMEOUT_SECONDS


# These published counterexamples require over four hours in the production sandbox.
EXTENDED_TASK_IDS = frozenset({
    "fc-v2-borgerdesmitquestion4-conjecture-d5b8b65601e2596acde8e5a8-counterexample",
    "fc-v2-hilbert12lambdageometric-conjecture-c549cfab9bb01beb0d21c5f6-counterexample",
})
EXTENDED_TIMEOUT_SECONDS = 16 * 60 * 60


def verification_timeout_seconds(declared_seconds: int, *, production: bool = True, task_id: str = "") -> int:
    if not production:
        return declared_seconds
    budget = EXTENDED_TIMEOUT_SECONDS if task_id in EXTENDED_TASK_IDS else DEFAULT_TIMEOUT_SECONDS
    return max(declared_seconds, budget)
