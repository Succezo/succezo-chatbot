"""CSV/JSON -> searchable documents.

- ``rows_to_documents``: text columns are rendered through a template
  (default: ``"{col}: {value}"`` lines joined), metadata columns become
  chunk metadata, and an ID column enables incremental upsert.
- Q&A mode: when ``qa_mode`` is set with question/answer columns, each row
  becomes one ``Q: ... A: ...`` document — the FAQ shape that retrieves
  best for question-style queries.
- Row grouping: ``group_by`` merges rows sharing a key into one document
  (e.g. all line items of one order) before chunking.
"""

from __future__ import annotations

import pandas as pd


def render_row(row: pd.Series, template: str | None, text_columns: list[str]) -> str:
    if template:
        mapping = {c: ("" if pd.isna(row[c]) else str(row[c])) for c in row.index}
        try:
            return template.format(**mapping)
        except KeyError:
            pass  # fall through to default rendering below
    return "\n".join(f"{c}: {row[c]}" for c in text_columns if str(row[c]).strip())


def rows_to_documents(
    df: pd.DataFrame,
    text_columns: list[str] | None = None,
    metadata_columns: list[str] | None = None,
    id_column: str | None = None,
    template: str | None = None,
    qa_question: str | None = None,
    qa_answer: str | None = None,
    group_by: str | None = None,
    source: str = "data",
) -> list[dict]:
    """Return documents: {text, metadata, doc_id}. ``doc_id`` is stable
    when id_column is given, which is what makes upsert-by-ID possible."""
    text_columns = text_columns or [str(c) for c in df.columns]
    metadata_columns = metadata_columns or []
    docs: list[dict] = []
    if group_by and group_by in df.columns:
        for key, group in df.groupby(group_by, sort=False):
            parts = [render_row(r, template, text_columns) for _, r in group.iterrows()]
            docs.append(
                {
                    "text": "\n---\n".join(parts),
                    "metadata": {"source": source, group_by: str(key)},
                    "doc_id": f"{source}:{group_by}:{key}",
                }
            )
        return docs
    for i, (_, row) in enumerate(df.iterrows()):
        if qa_question and qa_answer and qa_question in row and qa_answer in row:
            text = f"Q: {row[qa_question]}\nA: {row[qa_answer]}"
        else:
            text = render_row(row, template, text_columns)
        if not text.strip():
            continue
        meta = {"source": source, "row": i}
        for c in metadata_columns:
            if c in row:
                meta[c] = str(row[c])
        doc_id = (
            f"{source}:{row[id_column]}" if id_column and id_column in row else f"{source}:row:{i}"
        )
        docs.append({"text": text, "metadata": meta, "doc_id": doc_id})
    return docs
