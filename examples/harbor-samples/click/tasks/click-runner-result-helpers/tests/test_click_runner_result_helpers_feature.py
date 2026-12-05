import json
import pytest
import click
from click.testing import CliRunner


def test_result_json_parsing_and_error():
    @click.command()
    def cmd():
        click.echo(json.dumps({"ok": True, "count": 3}))

    res = CliRunner().invoke(cmd)
    assert res.assert_exit_code(0) is res
    assert res.json() == {"ok": True, "count": 3}

    @click.command()
    def bad_cmd():
        click.echo("not valid json")

    bad_res = CliRunner().invoke(bad_cmd)
    with pytest.raises(ValueError, match="Failed to parse Result stdout as JSON"):
        bad_res.json()


def test_result_stdout_lines_and_assert_exit_code_failure():
    @click.command()
    def lines_cmd():
        click.echo("  alpha  ")
        click.echo("")
        click.echo("  beta  ")

    res = CliRunner().invoke(lines_cmd)
    assert res.stdout_lines(strip=True, skip_empty=True) == ["alpha", "beta"]
    with pytest.raises(AssertionError, match="Expected exit code 2, got 0"):
        res.assert_exit_code(2)
