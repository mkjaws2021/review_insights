"""Calculates the version of the current commit from its git history.

Run from CI as `python scripts/next_version.py --branch NAME`. It prints `tag`, the semantic
version with a leading `v`, and `version`, the same version as Python packaging spells it.

The newest release tag gives the starting point, and the Conventional Commits made since then
decide which part to raise.
"""

import argparse
import re
import subprocess
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

RELEASE_TAG = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")
CANDIDATE_TAG = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)-rc\.(0|[1-9]\d*)")
COMMIT_HEADER = re.compile(r"(?P<type>[a-z]+)(\([^()]*\))?(?P<breaking>!)?: ", re.IGNORECASE)
BREAKING_FOOTER = re.compile(r"^BREAKING[ -]CHANGE: ", re.MULTILINE)


class Channel(StrEnum):
    """Kind of version a branch produces."""

    RELEASE = "release"
    CANDIDATE = "rc"
    DEVELOPMENT = "dev"


class Bump(IntEnum):
    """Part of the version a change raises, ordered by size."""

    PATCH = 0
    MINOR = 1
    MAJOR = 2


@dataclass(frozen=True, slots=True, order=True)
class Release:
    """Released version.

    Attributes:
        major: raised by a breaking change, from 1.0.0 on
        minor: raised by a feature, and by a breaking change before 1.0.0
        patch: raised by any other change
    """

    major: int
    minor: int
    patch: int

    def __str__(self) -> str:
        """Return the version without a leading `v`."""
        return f"{self.major}.{self.minor}.{self.patch}"

    def raised(self, bump: Bump) -> Release:
        """Return the version that follows this one.

        Examples:
            >>> str(Release(1, 4, 2).raised(Bump.MINOR))
            '1.5.0'
            >>> str(Release(0, 4, 2).raised(Bump.MAJOR))
            '0.5.0'
        """
        if bump is Bump.MAJOR and self.major > 0:
            return Release(self.major + 1, 0, 0)
        if bump is Bump.PATCH:
            return Release(self.major, self.minor, self.patch + 1)
        return Release(self.major, self.minor + 1, 0)


def channel_for(branch: str) -> Channel:
    """Return the kind of version that `branch` produces."""
    match branch:
        case "master":
            return Channel.RELEASE
        case "integ":
            return Channel.CANDIDATE
        case _:
            return Channel.DEVELOPMENT


def bump_for(messages: Iterable[str]) -> Bump:
    """Return the largest bump that the commit messages ask for.

    A message that does not follow Conventional Commits counts as a patch.

    Examples:
        >>> bump_for(["fix: close the file", "feat(cli): add sync"]).name
        'MINOR'
    """
    return max((_bump_for_message(message) for message in messages), default=Bump.PATCH)


def _bump_for_message(message: str) -> Bump:
    """Return the bump that one commit message asks for."""
    header = COMMIT_HEADER.match(message)
    if header is None:
        return Bump.PATCH
    if header["breaking"] or BREAKING_FOOTER.search(message):
        return Bump.MAJOR
    return Bump.MINOR if header["type"].lower() == "feat" else Bump.PATCH


def python_version(tag: str) -> str:
    """Return the Python packaging spelling of a semantic version tag.

    Examples:
        >>> python_version("v0.2.0-rc.3")
        '0.2.0rc3'
        >>> python_version("v0.2.0-dev.3+g1a2b3c4d")
        '0.2.0.dev3+g1a2b3c4d'
    """
    return tag.removeprefix("v").replace("-rc.", "rc").replace("-dev.", ".dev")


def next_tag(channel: Channel) -> str:
    """Return the semantic version tag for the commit checked out in the current directory.

    A commit that is already tagged keeps its version, so running CI again rebuilds the same
    package instead of making a new one.
    """
    pattern = {Channel.RELEASE: RELEASE_TAG, Channel.CANDIDATE: CANDIDATE_TAG}.get(channel)
    if pattern is not None:
        existing = [
            match
            for tag in _git_lines("tag", "--points-at", "HEAD")
            if (match := pattern.fullmatch(tag))
        ]
        if existing:
            return max(existing, key=lambda match: tuple(map(int, match.groups())))[0]

    releases = [
        Release(*map(int, match.groups()))
        for tag in _git_lines("tag", "--list", "v*")
        if (match := RELEASE_TAG.fullmatch(tag))
    ]
    latest = max(releases, default=None)
    # The tag need not be an ancestor: a release is a merge commit that integ does not contain
    commits = "HEAD" if latest is None else f"v{latest}..HEAD"
    messages = [text.strip() for text in _git("log", "-z", "--format=%B", commits).split("\0")]
    target = (latest or Release(0, 0, 0)).raised(bump_for(messages))
    if channel is Channel.RELEASE:
        return f"v{target}"
    count = _git("rev-list", "--count", commits).strip()
    if channel is Channel.CANDIDATE:
        return f"v{target}-rc.{count}"
    commit = _git("rev-parse", "HEAD")[:8]
    return f"v{target}-dev.{count}+g{commit}"


def _git(*arguments: str) -> str:
    """Return the output of a git command."""
    return subprocess.run(
        ["git", *arguments], check=True, stdout=subprocess.PIPE, encoding="utf-8"
    ).stdout


def _git_lines(*arguments: str) -> list[str]:
    """Return the output of a git command, split into lines."""
    return _git(*arguments).splitlines()


def main() -> None:
    """Print the tag and version of the current commit as `name=value` lines."""
    parser = argparse.ArgumentParser(description="Calculate the version of the current commit.")
    parser.add_argument("--branch", required=True, help="branch being built")
    tag = next_tag(channel_for(parser.parse_args().branch))
    print(f"tag={tag}")
    print(f"version={python_version(tag)}")


if __name__ == "__main__":
    main()
