"""Tests for loading and validating the configuration file."""

from typing import TYPE_CHECKING

import pytest
from pytest import mark, raises

from review_insights.config import HOME_VARIABLE, Config, home_directory, load_config
from review_insights.errors import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

REPOSITORY = """
[repositories.service]
provider = "gitlab"
project = "group/service"
"""


def load(directory: Path, text: str) -> Config:
    """Load configuration from `text`."""
    path = directory / "config.toml"
    path.write_text(text, encoding="utf-8")
    return load_config(path)


def test_omitted_settings_get_their_defaults(tmp_path: Path) -> None:
    """A file with only a repository learns from everyone and needs two occurrences."""
    config = load(tmp_path, REPOSITORY)
    assert config.analysis.authors == ()
    assert config.analysis.minimum_occurrences == 2
    assert config.repositories["service"].base_url is None


def test_base_url_loses_its_trailing_slash(tmp_path: Path) -> None:
    """Paths can be appended to the base URL without doubling the slash."""
    config = load(tmp_path, f'{REPOSITORY}base_url = "https://gitlab.example.com/"')
    assert config.repositories["service"].base_url == "https://gitlab.example.com"


@mark.parametrize(
    ("text", "key"),
    [
        ('[repositories.a]\nprovider = "svn"\nproject = "x/y"', "repositories.a.provider"),
        ('[repositories.a]\nprovider = "github"\nproject = "x"', "owner/name"),
        ('[repositories.a]\nprovider = "github"\nproject = "x/"', "repositories.a.project"),
        (f'{REPOSITORY}base_url = "http://git.example.com"', "repositories.service.base_url"),
        ('[repositories.a]\nprovider = "gitlab"\nproject = " "', "repositories.a.project"),
        (
            '[repositories.a]\nprovider = "gitlab"\nproject = "https://gitlab.com/x/y"',
            "repositories.a.project",
        ),
        (f'{REPOSITORY}base_url = "https://host:port"', "repositories.service.base_url"),
        (f'{REPOSITORY}base_url = "https://"', "repositories.service.base_url"),
        (f"{REPOSITORY}[analysis]\nminimum_occurrences = 0", "analysis.minimum_occurrences"),
        (f'{REPOSITORY}[analysis]\nauthor = ["me"]', "analysis.author"),
        ("[analysis]", "repositories"),
        ("[repositories]", "repositories"),
    ],
)
def test_invalid_setting_is_named(tmp_path: Path, text: str, key: str) -> None:
    """An invalid setting is rejected with enough to find it in the file."""
    with raises(ConfigError, match=key):
        load(tmp_path, text)


@mark.parametrize(
    "line",
    [
        'token = "hunter2"',
        'base_url = "https://me:hunter2@[bad"',
        'base_url = "https://me:hunter2@git.example.com"',
        'provder = "hunter2"',
    ],
)
def test_rejected_value_is_not_repeated(tmp_path: Path, line: str) -> None:
    """A rejected value stays out of the error, since it may be a credential."""
    with raises(ConfigError) as caught:
        load(tmp_path, REPOSITORY + line)
    assert "hunter2" not in str(caught.value)


def test_token_in_the_file_points_to_the_environment(tmp_path: Path) -> None:
    """A token in the file is rejected with the place it belongs."""
    with raises(ConfigError, match="GITLAB_TOKEN"):
        load(tmp_path, f'{REPOSITORY}token = "hunter2"')


def test_byte_order_mark_is_ignored(tmp_path: Path) -> None:
    """A file saved by a Windows editor that adds a byte order mark still loads."""
    assert "service" in load(tmp_path, f"\ufeff{REPOSITORY}").repositories


def test_nested_gitlab_group_is_a_valid_project(tmp_path: Path) -> None:
    """GitLab projects may sit several groups deep."""
    config = load(tmp_path, REPOSITORY.replace("group/service", "group/sub.group/my-service"))
    assert config.repositories["service"].project == "group/sub.group/my-service"


def test_missing_file_is_a_config_error(tmp_path: Path) -> None:
    """A missing file is reported with the path that was tried."""
    with raises(ConfigError, match=r"absent\.toml"):
        load_config(tmp_path / "absent.toml")


def test_malformed_toml_is_a_config_error(tmp_path: Path) -> None:
    """A syntax error is reported with its line."""
    with raises(ConfigError, match="line 3"):
        load(tmp_path, "[analysis]\n\nauthors = oops\n")


def test_home_directory_can_be_moved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The environment variable replaces the default home directory."""
    monkeypatch.setenv(HOME_VARIABLE, str(tmp_path))
    assert home_directory() == tmp_path
