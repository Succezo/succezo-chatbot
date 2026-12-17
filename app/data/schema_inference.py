"""Schema inference for CSV/JSON/JSONL: encoding, delimiter, column types.

No guessing is hidden: ``preview`` returns the detected encoding,
delimiter, columns and first rows so the UI can show them and the user
can correct the mapping before indexing.
"""

from __future__ import annotations

import csv
import io
import json

import pandas as pd


def detect_encoding(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            raw.decode(enc)
            return enc
        except UnicodeDecodeError:
            continue
    return "utf-8"


def detect_delimiter(sample: str) -> str:
    try:
        return csv.Sniffer().sniff(sample[:4096], delimiters=",;\t|").delimiter
    except Exception:
        return ","


def load_dataframe(filename: str, raw: bytes) -> tuple[pd.DataFrame, dict]:
    """Return (df, info). Supports .csv, .json (list or dict-of-lists),
    and .jsonl (one object per line)."""
    enc = detect_encoding(raw)
    text = raw.decode(enc, errors="replace")
    name = filename.lower()
    if name.endswith(".jsonl"):
        df = pd.read_json(io.StringIO(text), lines=True)
        return df, {"encoding": enc, "format": "jsonl", "columns": list(df.columns)}
    if name.endswith(".json"):
        data = json.loads(text)
        if isinstance(data, dict):
            # dict of lists -> DataFrame; otherwise single-row frame
            if all(isinstance(v, list) for v in data.values()):
                df = pd.DataFrame(data)
            else:
                df = pd.DataFrame([data])
        else:
            df = pd.DataFrame(data)
        return df, {"encoding": enc, "format": "json", "columns": list(df.columns)}
    if name.endswith(".csv"):
        delim = detect_delimiter(text)
        df = pd.read_csv(io.StringIO(text), sep=delim, dtype=str, keep_default_na=False)
        return df, {
            "encoding": enc,
            "format": "csv",
            "delimiter": delim,
            "columns": list(df.columns),
        }
    raise ValueError(f"Unsupported data file: {filename}")


def infer_schema(df: pd.DataFrame) -> list[dict]:
    """Per-column: name, sample values, and a best-effort type label."""
    out = []
    for col in df.columns:
        vals = [str(v) for v in df[col].head(3).tolist()]
        numeric = False
        try:
            pd.to_numeric(df[col].replace("", pd.NA).dropna().head(20))
            numeric = True
        except Exception:
            numeric = False
        out.append(
            {
                "column": str(col),
                "type": "number" if numeric else "text",
                "samples": vals,
                "non_empty": int(df[col].astype(str).str.strip().ne("").sum()),
            }
        )
    return out


def preview(df: pd.DataFrame, n: int = 5) -> list[dict]:
    return df.head(n).astype(str).to_dict(orient="records")
