import click


def test_choice_regression_default_behavior():
    choice = click.Choice(["red", "green", "blue"])
    assert choice.convert("red", None, None) == "red"
    assert choice.to_info_dict()["choices"] == ("red", "green", "blue")
