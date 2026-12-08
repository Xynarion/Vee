"""Safety texts Vee sends when a turn cannot go the normal way. Nothing here confirms a write."""

from __future__ import annotations

# The model answered, but not in the Judge/Plan/Say format. No tools ran.
VALIDATION_FAILED_TEXT = (
    "I could not turn that into a clear decision, so I changed nothing. "
    "Please say it again in one short message."
)

# The plan was valid, but a write failed. The whole plan was rolled back.
TOOL_PLAN_FAILED_TEXT = (
    "I could not save those changes because the tools failed, so nothing was written. "
    "Please try again."
)

# The model could not be reached or returned nothing.
INFERENCE_FAILED_TEXT = (
    "I could not think that through just now, so I changed nothing. "
    "Please try again in a moment."
)

# Something unexpected broke before a decision existed.
TURN_ERROR_TEXT = (
    "Something went wrong on my side, so I changed nothing. Please try again."
)
