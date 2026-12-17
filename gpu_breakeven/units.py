"""Unit wiring: $/1M tokens is not $/1,000 queries.

The two columns coincide at exactly 1,000 tokens per query, which is why the
substitution survives review: a test that only exercises that shape passes on
the buggy implementation.  The conversion is always

    USD per 1,000 queries = USD per 1M tokens * tokens_per_query / 1000

and the second trap is the same error one level up: a *node* rate divided by
*per-GPU* throughput, or a per-GPU price divided by node throughput, is off by
the GPU count.
"""

from __future__ import annotations

#: The shape at which the two units agree. Never hard-code a conversion that
#: assumes this value.
COINCIDENCE_TOKENS_PER_QUERY = 1000.0


def per_1000_queries(price_per_mtok: float, tokens_per_query: float) -> float:
    """Cost of 1,000 queries at ``tokens_per_query`` tokens each."""
    if tokens_per_query <= 0:
        raise ValueError(f"tokens_per_query must be positive, got {tokens_per_query!r}")
    return price_per_mtok * tokens_per_query / COINCIDENCE_TOKENS_PER_QUERY


def per_query(price_per_mtok: float, tokens_per_query: float) -> float:
    return per_1000_queries(price_per_mtok, tokens_per_query) / 1000.0


def per_mtok(node_hourly_rate: float, tokens_per_second: float) -> float:
    """$/1M output tokens from a node rate and measured throughput.

    tokens_per_second must be the throughput of the *same* thing the rate pays
    for: an 8-GPU node's aggregate throughput with an 8-GPU node rate, or one
    GPU's throughput with a per-GPU rate.
    """
    if tokens_per_second <= 0:
        raise ValueError(f"tokens_per_second must be positive, got {tokens_per_second!r}")
    if node_hourly_rate < 0:
        raise ValueError("node_hourly_rate must not be negative")
    return node_hourly_rate / (tokens_per_second * 3600.0) * 1_000_000.0


def per_gpu_hourly_rate(node_hourly_rate: float, gpus_in_node: int) -> float:
    if gpus_in_node <= 0:
        raise ValueError("gpus_in_node must be positive")
    return node_hourly_rate / gpus_in_node


def substitution_error_factor(tokens_per_query: float) -> float:
    """How wrong you are if you read $/1M tokens as $/1,000 queries."""
    return tokens_per_query / COINCIDENCE_TOKENS_PER_QUERY


def hours_per_month(days: float = 365.0, months: float = 12.0) -> float:
    """The calendar convention: 365 d * 24 h / 12 = 730 h."""
    if days <= 0 or months <= 0:
        raise ValueError("days and months must be positive")
    return days * 24.0 / months


def money(value: float, decimals: int = 0) -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}${abs(value):,.{decimals}f}"


def pct(value: float, decimals: int = 1) -> str:
    return f"{value * 100:.{decimals}f}%"
