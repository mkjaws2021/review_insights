"""Tests for the command line: output, exit codes, and how failures are shown."""

from typing import TYPE_CHECKING

import pytest
from pytest import raises

from review_insights.cli import main
from review_insights.config import HOME_VARIABLE

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = """
[repositories.web-app]
provider = "github"
project = "my-organization/web-app"
"""


def run(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> int | str | None:
    """Run the command line and return its exit code."""
    monkeypatch.setattr("sys.argv", ["review-insights", *arguments])
    with raises(SystemExit) as caught:
        main()
    return caught.value.code


def test_valid_config_lists_its_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Checking the file in the home directory shows what was understood from it."""
    (tmp_path / "config.toml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv(HOME_VARIABLE, str(tmp_path))
    assert run(monkeypatch, "config", "check") == 0
    assert "web-app: my-organization/web-app on github" in capsys.readouterr().out


def test_bad_config_is_one_line_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bad configuration file exits with code 2 and one line on standard error."""
    path = tmp_path / "other.toml"
    path.write_text(CONFIG.replace("github", "svn"), encoding="utf-8")
    assert run(monkeypatch, "config", "check", "--config", str(path)) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("Error: ")
    assert captured.err.count("\n") == 1
