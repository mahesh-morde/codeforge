from click.utils import _make_default_short_help


def test_short_help_regression_abbreviations():
    text = "Compare A vs. other outputs. Ignore second sentence."
    assert _make_default_short_help(text, max_length=45) == "Compare A vs. other outputs."
