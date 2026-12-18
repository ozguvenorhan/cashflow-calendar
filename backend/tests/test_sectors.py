import pytest

from app.sectors import CURATED, THEMES, from_nasdaq, tags_for


def test_every_group_used_is_a_known_theme_and_nothing_is_listed_twice():
    for symbol, tags in CURATED.items():
        assert tags, symbol
        assert set(tags) <= set(THEMES), (symbol, tags)
        assert len(tags) == len(set(tags)), symbol
    assert len(THEMES) == len(set(THEMES))


def test_the_brief_examples():
    assert tags_for("NVDA") == ["AI", "Chips"]            # one company, two groups
    assert tags_for("ANT") == ["AI", "Software & cloud"]
    assert "AI" not in tags_for("QCOM") and tags_for("QCOM") == ["Chips"]


def test_tags_come_back_in_theme_order():
    assert tags_for("AMZN") == ["AI", "Software & cloud", "Internet & e-commerce"]  # not the order they were typed in
    assert tags_for("amzn") == tags_for("AMZN")  # case doesn't matter


def test_curated_wins_over_what_nasdaq_says():
    # NASDAQ files Anthropic and Strategy under generic software, which isn't how people think of them
    assert tags_for("ANT", "Technology", "Computer Software: Prepackaged Software") == ["AI", "Software & cloud"]
    assert tags_for("MSTR", "Technology", "Computer Software: Prepackaged Software") == ["Finance & payments"]


@pytest.mark.parametrize(
    "sector, industry, expected",
    [
        ("Technology", "Semiconductors", ["Chips"]),
        ("Technology", "Computer Software: Prepackaged Software", ["Software & cloud"]),
        ("Technology", "Computer Software: Programming, Data Processing", ["Software & cloud"]),
        ("Technology", "Electronic Components", ["Hardware"]),
        ("Telecommunications", "Telecommunications Equipment", ["Hardware"]),
        ("Health Care", "Biotechnology: Biological Products (No Diagnostic Substances)", ["Health care"]),
        ("Utilities", "Electric Utilities: Central", ["Energy & power"]),
        ("Basic Materials", "Major Chemicals", ["Industrials & services"]),
        ("Industrials", "Auto Manufacturing", ["Autos & mobility"]),
        ("Industrials", "Military/Government/Technical", ["Defense & space"]),
        ("Consumer Discretionary", "Department/Specialty Retail Stores", ["Consumer & leisure"]),
        ("Consumer Discretionary", "Catalog/Specialty Distribution", ["Internet & e-commerce"]),
        ("Finance", "Major Banks", ["Finance & payments"]),
        ("Something New", "Whatever", []),
        (None, None, []),
    ],
)
def test_fallback_guess_from_nasdaq_sector_and_industry(sector, industry, expected):
    assert from_nasdaq(sector, industry) == expected


def test_an_unlisted_stock_uses_the_fallback_and_an_unknown_one_has_no_groups():
    assert tags_for("RIVN", "Industrials", "Auto Manufacturing") == ["Autos & mobility"]
    assert tags_for("ZZZZ") == []
