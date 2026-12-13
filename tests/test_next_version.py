"""Tests for the version calculation in CI, run against real git repositories."""

import subprocess
from typing import TYPE_CHECKING

import pytest
from next_version import Bump, Channel, bump_for, next_tag
from pytest import mark

if TYPE_CHECKING:
    from pathlib import Path


def git(*arguments: str) -> None:
    """Run git in the current directory, independent of the machine's own settings."""
    settings = ["user.name=Test", "user.email=test@example.com", "commit.gpgsign=false"]
    options = [part for setting in settings for part in ("-c", setting)]
    subprocess.run(["git", *options, *arguments], check=True, capture_output=True)


def commit(message: str) -> None:
    """Record an empty commit."""
    git("commit", "--allow-empty", "--no-verify", "-m", message)


@pytest.fixture(autouse=True)
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Work in an empty repository on `integ`.

    Git sets variables such as `GIT_DIR` when it runs a hook, which would redirect these commands
    to the real repository.
    """
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    git("init")
    git("checkout", "-b", "integ")


@mark.parametrize(
    ("message", "bump"),
    [
        ("fix: close the file", Bump.PATCH),
        ("Add a feature without the prefix", Bump.PATCH),
        ("feat: add sync", Bump.MINOR),
        ("feat(cli): add sync", Bump.MINOR),
        ("refactor!: rename the command", Bump.MAJOR),
        ("fix: rename\n\nBREAKING CHANGE: the old name is gone", Bump.MAJOR),
        ("docs: explain what a BREAKING CHANGE: footer does", Bump.PATCH),
    ],
)
def test_commit_message_sets_the_bump(message: str, bump: Bump) -> None:
    """Each kind of commit raises the part of the version it should."""
    assert bump_for([message]) == bump


def test_first_version_starts_from_zero() -> None:
    """A repository without releases counts every commit from 0.0.0."""
    commit("Setup")
    commit("feat: add sync")
    assert next_tag(Channel.RELEASE) == "v0.1.0"
    assert next_tag(Channel.CANDIDATE) == "v0.1.0-rc.2"


def test_development_version_names_its_commit() -> None:
    """Two branches with the same number of commits still get different versions."""
    commit("fix: one")
    head = subprocess.run(["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True)
    assert next_tag(Channel.DEVELOPMENT) == f"v0.0.1-dev.1+g{head.stdout[:8]}"


def test_release_is_compared_by_number_not_text() -> None:
    """Version 0.10.0 is newer than 0.9.0, and candidates are not releases."""
    commit("feat: one")
    for tag in ("v0.9.0", "v0.10.0", "v0.11.0-rc.1", "version-9"):
        git("tag", tag)
    commit("fix: two")
    assert next_tag(Channel.RELEASE) == "v0.10.1"


def test_integ_moves_on_after_a_release() -> None:
    """Candidates after a release count only new commits, though integ lacks the release merge."""
    commit("feat: one")
    git("checkout", "-b", "master")
    git("checkout", "integ")
    commit("feat: two")
    git("checkout", "master")
    git("merge", "--no-ff", "integ", "-m", "Merge integ")
    git("tag", next_tag(Channel.RELEASE))
    git("checkout", "integ")
    commit("fix: three")
    assert next_tag(Channel.CANDIDATE) == "v0.1.1-rc.1"


def test_tagged_commit_keeps_its_version() -> None:
    """Running CI again on a released commit gives the version it already has."""
    commit("feat: one")
    git("tag", "v0.1.0-rc.1")
    git("tag", "v0.1.0")
    assert next_tag(Channel.RELEASE) == "v0.1.0"
    assert next_tag(Channel.CANDIDATE) == "v0.1.0-rc.1"
