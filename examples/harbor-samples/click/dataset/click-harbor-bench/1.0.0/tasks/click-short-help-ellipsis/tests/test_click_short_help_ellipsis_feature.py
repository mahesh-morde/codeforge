from click.utils import format_short_help


def test_format_short_help_custom_ellipsis():
    res = format_short_help("Configure automated pipeline steps carefully", max_length=24, ellipsis="…")
    assert res.endswith("…")
    assert len(res) <= 24


def test_format_short_help_multi_sentence():
    res = format_short_help("Build artifacts. Verify integrity.", max_length=60, first_sentence_only=False)
    assert res == "Build artifacts. Verify integrity."


def test_format_short_help_narrow_width_returns_ellipsis():
    assert format_short_help("Hello world", max_length=2, ellipsis="...") == "..."
