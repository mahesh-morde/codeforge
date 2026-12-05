import click
from click.testing import CliRunner


def test_runner_regression_output_and_exit_code():
    @click.command()
    def hello():
        click.echo("hi")

    res = CliRunner().invoke(hello)
    assert res.exit_code == 0
    assert res.output == "hi\n"
