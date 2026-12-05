import pytest
import click


def test_choice_aliases_basic_resolution():
    choice = click.Choice(["json", "yaml", "toml"], aliases={"yml": "yaml", "js": "json"})
    assert choice.convert("yml", None, None) == "yaml"
    assert choice.convert("js", None, None) == "json"
    assert choice.convert("yaml", None, None) == "yaml"


def test_choice_aliases_case_insensitive():
    choice = click.Choice(["json", "yaml"], case_sensitive=False, aliases={"YML": "yaml"})
    assert choice.convert("yml", None, None) == "yaml"
    assert choice.convert("YML", None, None) == "yaml"


def test_choice_aliases_invalid_target_raises_value_error():
    with pytest.raises(ValueError, match="unknown choice"):
        click.Choice(["json", "yaml"], aliases={"bad": "xml"})


def test_choice_aliases_rejects_unmapped_input():
    choice = click.Choice(["json", "yaml"], aliases={"yml": "yaml"})
    with pytest.raises(click.BadParameter):
        choice.convert("xml", None, None)
