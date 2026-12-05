import click


def test_help_formatter_write_bullets_wrapping_and_indent():
    fmt = click.HelpFormatter(width=40)
    with fmt.section("Features"):
        fmt.write_bullets([
            "First concise item",
            "Second item that is definitely long enough to wrap onto another line cleanly",
        ])
    out = fmt.getvalue()
    assert "Features:" in out
    lines = out.splitlines()
    bullet_lines = [ln for ln in lines if ln.startswith("  - ") or ln.startswith("    ")]
    assert len(bullet_lines) >= 3
    assert all(len(ln) <= 40 for ln in bullet_lines)


def test_help_formatter_write_kv_list_alignment():
    fmt = click.HelpFormatter(width=50)
    fmt.write_kv_list([("Repo", "click"), ("VersionTag", "8.5.1-verified")])
    out = fmt.getvalue()
    assert "Repo      : click" in out
    assert "VersionTag: 8.5.1-verified" in out


def test_help_formatter_empty_inputs():
    fmt = click.HelpFormatter(width=50)
    fmt.write_bullets([])
    fmt.write_kv_list([])
    assert fmt.getvalue() == ""
