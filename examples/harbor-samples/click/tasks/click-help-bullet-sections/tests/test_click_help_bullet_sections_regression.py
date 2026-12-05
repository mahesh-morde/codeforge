import click


def test_help_formatter_regression_write_dl():
    fmt = click.HelpFormatter(width=60)
    fmt.write_dl([("-v", "Enable verbose output")])
    assert "-v" in fmt.getvalue()
    assert "Enable verbose output" in fmt.getvalue()
