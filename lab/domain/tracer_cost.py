"""Cost of a turn, worked out on the server from token counts and env rates."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from settings import read_trace_input_usd_per_mtok, read_trace_output_usd_per_mtok


def calculate_cost_usd(input_tokens: Optional[int], output_tokens: Optional[int]) -> Optional[Decimal]:
    """USD for one inference. None when either count is missing: nothing is invented."""
    if input_tokens is None or output_tokens is None:
        return None
    total = (
        Decimal(input_tokens) * Decimal(str(read_trace_input_usd_per_mtok()))
        + Decimal(output_tokens) * Decimal(str(read_trace_output_usd_per_mtok()))
    ) / Decimal(1_000_000)
    return total.quantize(Decimal("0.00000001"))
