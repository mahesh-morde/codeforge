import io
import click


def test_click_exception_hint_show_and_omit():
    buf_with_hint = io.StringIO()
    err = click.ClickException("Config file unreadable", hint="Run `init` first")
    err.show(file=buf_with_hint)
    assert buf_with_hint.getvalue() == "Error: Config file unreadable\nHint: Run `init` first\n"

    buf_no_hint = io.StringIO()
    plain = click.ClickException("Plain error")
    plain.show(file=buf_no_hint)
    assert buf_no_hint.getvalue() == "Error: Plain error\n"


def test_click_exception_to_dict_payload():
    err = click.ClickException("Missing token", hint="Set API_KEY")
    assert err.to_dict() == {
        "type": "ClickException",
        "exit_code": 1,
        "message": "Missing token",
        "hint": "Set API_KEY",
    }
