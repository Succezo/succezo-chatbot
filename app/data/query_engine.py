"""Safe analytical queries over uploaded tabular data.

Design: the question is matched against a *whitelist* of patterns
(sum / average / count / min / max / top-N, optionally grouped by a
column). The plan is a small dataclass, executed with pandas only —
there is no ``eval``/``exec`` of user text anywhere, and column names
must exist in the DataFrame or the plan is rejected. If no pattern
matches, ``parse_question`` returns None and the caller falls back to
normal RAG. The LLM is only asked to *explain* a computed result, never
to compute it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

_PATTERNS = [
    (r"\btotal\b|\bsum\b", "sum"),
    (r"\baverage\b|\bmean\b|\bavg\b", "mean"),
    (r"\bcount\b|\bhow many\b", "count"),
    (r"\bmax(?:imum)?\b|\bhighest\b|\blargest\b", "max"),
    (r"\bmin(?:imum)?\b|\blowest\b|\bsmallest\b", "min"),
    (r"\btop\s+(\d+)\b", "top_n"),
]


@dataclass
class QueryPlan:
    operation: str
    column: str | None
    group_by: str | None
    top_n: int = 5
    filter_column: str | None = None
    filter_value: str | None = None


def parse_question(question: str, df: pd.DataFrame) -> QueryPlan | None:
    """Match an aggregate question against known columns. Returns None
    for anything that is not a whitelisted aggregate."""
    q = question.lower()
    cols = [str(c) for c in df.columns]
    mentioned = [c for c in cols if c.lower() in q]
    group_by = None
    m = re.search(r"\bby\s+([a-z_][a-z0-9_]*)", q)
    if m and m.group(1) in [c.lower() for c in cols]:
        group_by = next(c for c in cols if c.lower() == m.group(1))
    for pattern, op in _PATTERNS:
        mm = re.search(pattern, q)
        if not mm:
            continue
        numeric = [
            c
            for c in cols
            if pd.api.types.is_numeric_dtype(pd.to_numeric(df[c], errors="coerce"))
            and df[c].astype(str).str.strip().ne("").any()
        ]
        col = next((c for c in mentioned if c in numeric), numeric[0] if numeric else None)
        if op == "count" and not group_by:
            return QueryPlan("count", None, None)
        if op == "top_n":
            return QueryPlan("top_n", col, group_by, top_n=int(mm.group(1)))
        if col is None:
            return None
        return QueryPlan(op, col, group_by)
    return None


def execute(plan: QueryPlan, df: pd.DataFrame) -> dict:
    """Execute a whitelisted plan with pandas only."""
    work = df.copy()
    if plan.column:
        work[plan.column] = pd.to_numeric(work[plan.column], errors="coerce")
    if plan.operation == "count":
        if plan.group_by:
            return {
                "operation": "count",
                "group_by": plan.group_by,
                "result": work.groupby(plan.group_by).size().to_dict(),
            }
        return {"operation": "count", "result": int(len(work))}
    if plan.operation == "top_n":
        sort_col = plan.column or work.columns[0]
        top = work.sort_values(sort_col, ascending=False).head(plan.top_n)
        return {
            "operation": "top_n",
            "column": sort_col,
            "result": top.astype(str).to_dict(orient="records"),
        }
    if plan.group_by:
        grouped = work.groupby(plan.group_by)[plan.column]  # type: ignore[index]
        agg = {"sum": grouped.sum, "mean": grouped.mean, "max": grouped.max, "min": grouped.min}[
            plan.operation
        ]()
        return {
            "operation": plan.operation,
            "column": plan.column,
            "group_by": plan.group_by,
            "result": {str(k): float(v) for k, v in agg.items()},
        }
    val = {
        "sum": work[plan.column].sum,
        "mean": work[plan.column].mean,  # type: ignore[index]
        "max": work[plan.column].max,
        "min": work[plan.column].min,
    }[plan.operation]()
    return {"operation": plan.operation, "column": plan.column, "result": float(val)}
