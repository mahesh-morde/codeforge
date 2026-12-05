import io
import click


def test_click_exception_regression_str_and_exit_code():
    err = click.ClickException("Simple failure")
    assert str(err) == "Simple failure"
    assert err.exit_code == 1
    buf = io.StringIO()
    err.show(file=buf)
    assert buf.getvalue() == "Error: Simple failure\n"
