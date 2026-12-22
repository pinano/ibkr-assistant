"""
Unit tests for src/flex.py date-override download helpers:
- build_flex_params: SendRequest query-param construction (fd/td override)
- available_archives: local Flex Query archive listing

These tests replicate the exact helper logic inline because src/flex.py
imports ibflex and src.config, which are not installed in the
non-Docker test environment.
"""
import os

import pytest


# ---------------------------------------------------------------------------
# Inline replicas of the pure helpers from src/flex.py
# ---------------------------------------------------------------------------

def build_flex_params(token, query_id, from_date=None, to_date=None):
    """Build SendRequest query params, with optional fd/td date-range override.

    IBKR Flex Web Service v3: fd/td (YYYYMMDD) must be sent together and
    override the date range defined in the query template.
    """
    params = {"v": "3", "t": token, "q": str(query_id)}
    if from_date and to_date:
        params["fd"] = from_date
        params["td"] = to_date
    return params


def available_archives(directory, limit=5):
    """Return the most recent archived Flex Query XML filenames (newest first)."""
    try:
        files = [f for f in os.listdir(directory) if f.endswith('.xml')]
    except OSError:
        return []
    files.sort(reverse=True)
    return files[:limit]


def archive_path(dirname, local_date):
    """Inline replica of src/flex.py archive_path()."""
    return os.path.join(dirname, f'../flex_queries/{local_date}.xml')


# ---------------------------------------------------------------------------
# build_flex_params tests
# ---------------------------------------------------------------------------

class TestBuildFlexParams:
    """Tests for SendRequest param construction with fd/td override."""

    def test_base_params_no_dates(self):
        params = build_flex_params("tok", "123")
        assert params == {"v": "3", "t": "tok", "q": "123"}

    def test_date_override_adds_fd_td(self):
        params = build_flex_params("tok", "123", "20261221", "20261221")
        assert params["fd"] == "20261221"
        assert params["td"] == "20261221"
        assert params["v"] == "3"
        assert params["q"] == "123"

    def test_single_date_adds_nothing(self):
        # fd and td must be sent together — a lone date adds no override
        params = build_flex_params("tok", "123", "20261221", None)
        assert "fd" not in params and "td" not in params
        params = build_flex_params("tok", "123", None, "20261221")
        assert "fd" not in params and "td" not in params

    def test_query_id_coerced_to_str(self):
        params = build_flex_params("tok", 123456)
        assert params["q"] == "123456"

    def test_range_override(self):
        params = build_flex_params("tok", "123", "20260101", "20260131")
        assert params["fd"] == "20260101"
        assert params["td"] == "20260131"


# ---------------------------------------------------------------------------
# available_archives tests
# ---------------------------------------------------------------------------

class TestAvailableArchives:
    """Tests for local Flex Query archive listing."""

    def test_lists_xml_newest_first(self, tmp_path):
        for name in ["20261218.xml", "20261215.xml", "20261217.xml"]:
            (tmp_path / name).write_text("<xml/>")
        result = available_archives(str(tmp_path))
        assert result == ["20261218.xml", "20261217.xml", "20261215.xml"]

    def test_respects_limit(self, tmp_path):
        for i in range(8):
            (tmp_path / f"2026120{i}.xml").write_text("<xml/>")
        result = available_archives(str(tmp_path), limit=5)
        assert len(result) == 5
        assert result[0] == "20261207.xml"

    def test_missing_directory_returns_empty(self):
        assert available_archives("/nonexistent/dir/for/flex/test") == []

    def test_empty_directory_returns_empty(self, tmp_path):
        assert available_archives(str(tmp_path)) == []

    def test_ignores_non_xml_files(self, tmp_path):
        (tmp_path / "20261218.xml").write_text("<xml/>")
        (tmp_path / "notes.txt").write_text("hello")
        (tmp_path / "20261217.xml.bak").write_text("<xml/>")
        result = available_archives(str(tmp_path))
        assert result == ["20261218.xml"]


# ---------------------------------------------------------------------------
# archive_path tests
# ---------------------------------------------------------------------------

class TestArchivePath:
    """Tests for local archive path construction."""

    def test_points_to_flex_queries_dir(self):
        src_dir = os.path.join(os.sep, "app", "src")
        path = archive_path(src_dir, "20261221")
        assert path == os.path.join(src_dir, "..", "flex_queries", "20261221.xml")

    def test_parent_matches_available_archives_dir(self):
        # The router's existence check and the error-hint listing must
        # point at the same folder.
        src_dir = os.path.join(os.sep, "app", "src")
        path = archive_path(src_dir, "20261221")
        assert os.path.dirname(os.path.abspath(path)) == os.path.abspath(
            os.path.join(src_dir, "..", "flex_queries")
        )


# ---------------------------------------------------------------------------
# fmt_num / format_currency tests
# ---------------------------------------------------------------------------

def fmt_num(val, precision=2):
    """Inline replica of src/flex.py fmt_num: thousands grouping with the
    European decimal comma ('1.054.893,21')."""
    try:
        f = float(val)
        return ('{:,.' + str(precision) + 'f}').format(
            round(f, precision)).replace('.', '@').replace(',', '.').replace('@', ',')
    except (ValueError, TypeError):
        return val


def format_currency(currency_code, val, precision=2):
    """Inline replica of src/flex.py format_currency: sign before symbol."""
    if val is None:
        return "—"
    if not currency_code:
        return fmt_num(val, precision)
    symbols = {
        "USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥",
        "CAD": "C$", "AUD": "A$", "CHF": "CHF", "SEK": "kr",
    }
    symbol = symbols.get(currency_code.upper(), currency_code)
    sign = "-" if val < 0 else ""
    formatted_val = fmt_num(abs(val), precision)
    if len(symbol) == 1 or symbol == "kr":
        return f"{sign}{symbol}{formatted_val}"
    return f"{symbol} {sign}{formatted_val}"


class TestFmtNum:
    """7-figure cash values must gain thousands separators."""

    def test_grouping(self):
        assert fmt_num(1054893.21) == "1.054.893,21"

    def test_small_value_unchanged(self):
        assert fmt_num(0.7) == "0,70"

    def test_negative_value(self):
        assert fmt_num(-0.7) == "-0,70"

    def test_non_numeric_passthrough(self):
        assert fmt_num("abc") == "abc"

    def test_none_passthrough(self):
        assert fmt_num(None) is None


class TestFormatCurrency:
    """Negative money reads sign-first: -$0,70, not $-0,70."""

    def test_negative_sign_before_symbol(self):
        assert format_currency("USD", -0.7) == "-$0,70"

    def test_positive_grouped(self):
        assert format_currency("USD", 1054893.21) == "$1.054.893,21"

    def test_multi_char_symbol_sign_between(self):
        assert format_currency("CHF", -5.0) == "CHF -5,00"

    def test_no_currency_falls_back_to_fmt_num(self):
        assert format_currency("", 5.0) == "5,00"

    def test_none_value_em_dash(self):
        assert format_currency("USD", None) == "—"
