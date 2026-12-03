"""Tests of the pure CSV-analysis helpers used by the csv analyst workflow."""

from __future__ import annotations

import io

import pandas as pd
import pytest

from worker.workflows.csv_analyst import (
    _file_name_from_url,
    _parse_csv,
    _validate_url,
    aggregate_groups,
    apply_filter,
    apply_filters,
    describe_dataframe,
)


def make_df() -> pd.DataFrame:
    return pd.read_csv(
        io.StringIO(
            "region,produit,ventes,quantite,date\n"
            "Nord,A,100,2,2024-01-01\n"
            "Sud,B,250,5,2024-01-02\n"
            "Nord,B,50,1,2024-01-03\n"
            "Est,A,300,6,2024-01-04\n"
            "Sud,A,120,3,2024-01-05\n"
        )
    )


def test_validate_url() -> None:
    assert _validate_url(" https://example.com/data.csv ") == "https://example.com/data.csv"
    with pytest.raises(ValueError, match="URL valide"):
        _validate_url("ftp://example.com/data.csv")
    with pytest.raises(ValueError, match="URL valide"):
        _validate_url("data.csv")


def test_file_name_from_url() -> None:
    assert _file_name_from_url("https://example.com/files/ventes-2024.csv") == "ventes-2024.csv"
    assert _file_name_from_url("https://example.com/") == "data.csv"


def test_parse_csv_semicolons() -> None:
    df = _parse_csv("a;b\n1;2\n3;4\n")
    assert list(df.columns) == ["a", "b"]
    assert len(df) == 2


def test_filter_numeric_and_contains() -> None:
    df = make_df()
    assert int(apply_filter(df, "ventes", "gte", "120").sum()) == 3
    assert int(apply_filter(df, "region", "eq", "Nord").sum()) == 2
    assert int(apply_filter(df, "produit", "contains", "a").sum()) == 3
    assert int(apply_filter(df, "ventes", "between", "100, 250").sum()) == 3
    assert int(apply_filter(df, "region", "in", "Nord|Sud").sum()) == 4


def test_filter_unknown_column_and_op() -> None:
    df = make_df()
    with pytest.raises(ValueError, match="introuvable"):
        apply_filter(df, "inconnue", "eq", "x")
    with pytest.raises(ValueError, match="inconnue"):
        apply_filter(df, "ventes", "divided_by", 2)


def test_apply_filters_chains_and() -> None:
    df = make_df()
    view = apply_filters(
        df,
        [
            {"column": "region", "op": "eq", "value": "Nord"},
            {"column": "ventes", "op": "gt", "value": 60},
        ],
    )
    assert len(view) == 1
    assert view.iloc[0]["produit"] == "A"


def test_aggregate_groups_sum_and_count() -> None:
    df = make_df()
    result = aggregate_groups(
        df,
        ["region"],
        [{"column": "ventes", "func": "sum"}, {"func": "count"}],
        order_by="sum_ventes",
        descending=True,
        limit=10,
    )
    assert result["total_groups"] == 3
    rows = {row["region"]: row for row in result["rows"]}
    assert rows["Nord"]["sum_ventes"] == 150
    assert rows["Sud"]["sum_ventes"] == 370
    assert rows["Est"]["count_rows"] == 1
    assert result["rows"][0]["region"] == "Sud"


def test_aggregate_errors() -> None:
    df = make_df()
    with pytest.raises(ValueError, match="introuvable"):
        aggregate_groups(df, ["pays"], [{"func": "count"}], None, True, 10)
    with pytest.raises(ValueError, match="au moins une agrégation"):
        aggregate_groups(df, ["region"], [], None, True, 10)
    with pytest.raises(ValueError, match="inconnue"):
        aggregate_groups(df, ["region"], [{"column": "ventes", "func": "mode"}], None, True, 10)


def test_describe_dataframe() -> None:
    df = make_df()
    description = {item["name"]: item for item in describe_dataframe(df)}
    assert description["ventes"]["min"] == 50
    assert description["ventes"]["max"] == 300
    assert description["region"]["unique"] == 3
    assert description["date"]["samples"][0] == "2024-01-01"
