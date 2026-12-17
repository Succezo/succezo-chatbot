import pandas as pd

from app.data.query_engine import execute, parse_question


def _df():
    return pd.DataFrame(
        {"name": ["A", "B", "C"], "price": [10, 20, 30], "category": ["x", "x", "y"]}
    )


def test_sum_and_top_n():
    df = _df()
    plan = parse_question("What is the total price?", df)
    assert plan and plan.operation == "sum"
    assert execute(plan, df)["result"] == 60.0
    plan = parse_question("Show top 2 by price", df)
    assert plan and plan.operation == "top_n" and plan.top_n == 2


def test_no_eval_for_unknown_questions():
    assert parse_question("Tell me a story about widgets", _df()) is None
    assert parse_question("Drop the table", _df()) is None
