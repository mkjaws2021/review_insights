"""Loading and validation of the configuration file."""

import os
import re
import tomllib
from pathlib import Path
from typing import Annotated, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from review_insights.errors import ConfigError
from review_insights.models import ProviderName

HOME_VARIABLE = "REVIEW_INSIGHTS_HOME"
CONFIG_FILE_NAME = "config.toml"

# Parts of a key that suggest its value is a credential
_SECRET_WORDS = ("token", "password", "secret")

_PROJECT = re.compile(r"[\w.-]+(/[\w.-]+)*")


def _check_base_url(url: str) -> str:
    """Return `url` without a trailing slash, refusing one that could expose a token.

    Messages leave the URL out, since it may hold a credential.
    """
    try:
        parts = urlsplit(url)
        _ = parts.port  # checked only when read
    except ValueError:
        raise ValueError("is not a valid URL") from None
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("must be an https:// URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("must not contain a username or password")
    if parts.query or parts.fragment:
        raise ValueError("must not contain a query or fragment")
    return url.rstrip("/")


def _check_project(project: str) -> str:
    """Return `project`, refusing a URL or anything else that is not a path on the host."""
    if not _PROJECT.fullmatch(project):
        raise ValueError("must be a path on the host, such as my-group/python-service")
    return project


class _Section(BaseModel):
    """Table in the configuration file; an unknown key is an error, so typos surface."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class AnalysisConfig(_Section):
    """Choices about which feedback counts.

    Attributes:
        authors: usernames whose merge requests to learn from; empty means everyone
        bots: usernames to ignore, besides accounts the host marks as bots
        minimum_occurrences: merge requests that must receive the same feedback before it
            reaches the checklist
    """

    authors: tuple[str, ...] = ()
    bots: tuple[str, ...] = ()
    minimum_occurrences: int = Field(default=2, ge=1)


class RepositoryConfig(_Section):
    """Repository to learn from.

    Attributes:
        provider: host the repository lives on
        project: path on the host, such as `my-group/python-service`
        base_url: address of the host, or `None` for gitlab.com or github.com
    """

    provider: ProviderName
    project: Annotated[str, AfterValidator(_check_project)]
    base_url: Annotated[str, AfterValidator(_check_base_url)] | None = None

    @model_validator(mode="after")
    def _check_github_project(self) -> Self:
        """Require the owner and name that GitHub needs to find a repository."""
        if self.provider is ProviderName.GITHUB:
            parts = self.project.split("/")
            if len(parts) != 2 or not all(parts):
                raise ValueError("project must look like owner/name on GitHub")
        return self


class Config(_Section):
    """Contents of the configuration file.

    Attributes:
        analysis: choices about which feedback counts
        repositories: repositories to learn from, by the name used on the command line
    """

    analysis: AnalysisConfig = AnalysisConfig()
    repositories: dict[str, RepositoryConfig] = Field(min_length=1)


def home_directory() -> Path:
    """Return the directory that holds the configuration and the database.

    Returns:
        Path in `REVIEW_INSIGHTS_HOME`, or `~/.review-insights` if that is unset or empty
    """
    if override := os.environ.get(HOME_VARIABLE):
        return Path(override).expanduser()
    return Path.home() / ".review-insights"


def load_config(path: Path) -> Config:
    """Read and validate a configuration file.

    Args:
        path: TOML file to read

    Returns:
        Validated configuration

    Raises:
        ConfigError: file is missing, unreadable, not TOML, or has an invalid value
    """
    try:
        # Windows editors may start the file with a byte order mark, which tomllib refuses
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise ConfigError(f"No configuration file at {path}") from error
    except OSError as error:
        raise ConfigError(f"Cannot read {path}: {error.strerror}") from error
    except UnicodeDecodeError as error:
        raise ConfigError(f"{path} is not UTF-8 text") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from error
    try:
        return Config.model_validate(data)
    except ValidationError as error:
        # Suppressed, because pydantic's own message repeats values and one may be a token
        raise ConfigError(f"{path} is invalid: {_describe(error)}") from None


def _describe(error: ValidationError) -> str:
    """Name each offending key and its problem, without repeating any value."""
    problems: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False):
        location = detail["loc"]
        key = ".".join(str(part) for part in location)
        message = detail["msg"].removeprefix("Value error, ")
        if detail["type"] == "extra_forbidden":
            message = "unknown key"
            if any(word in str(location[-1]).lower() for word in _SECRET_WORDS):
                message = "credentials belong in GITLAB_TOKEN or GITHUB_TOKEN, not in this file"
        problems.append(f"{key}: {message}")
    return "; ".join(problems)
