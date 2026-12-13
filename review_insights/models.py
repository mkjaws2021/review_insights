"""Provider-independent records for review feedback and the lessons drawn from it.

Datetimes are timezone-aware and in UTC.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime


class ProviderName(StrEnum):
    """Supported Git host."""

    GITLAB = "gitlab"
    GITHUB = "github"


class MergeRequestState(StrEnum):
    """Where a merge request is in its life."""

    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"


class Resolution(StrEnum):
    """Whether a discussion was settled, for hosts and comments that track it."""

    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"
    NOT_RESOLVABLE = "not-resolvable"


class Category(StrEnum):
    """Engineering concern a piece of feedback is about."""

    BUG = "bug"
    CODE_QUALITY = "code-quality"
    DESIGN = "design"
    ARCHITECTURE = "architecture"
    SECURITY = "security"
    PERFORMANCE = "performance"
    TESTING = "testing"
    RELIABILITY = "reliability"
    PYTHON_PRACTICES = "python-practices"
    CI_CD = "ci-cd"
    DOCUMENTATION = "documentation"
    UNCATEGORIZED = "uncategorized"


class FeedbackType(StrEnum):
    """What the reviewer was doing when they commented."""

    DEFECT = "defect"
    IMPROVEMENT = "improvement"
    SUGGESTION = "suggestion"
    QUESTION = "question"
    CLARIFICATION = "clarification"
    PRAISE = "praise"


class Severity(StrEnum):
    """How much harm the problem could do."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Confidence(StrEnum):
    """How strongly the evidence supports a learning."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class LearningStatus(StrEnum):
    """What a person has decided about a learning."""

    CANDIDATE = "candidate"
    APPROVED = "approved"
    REJECTED = "rejected"


class ChecklistOrigin(StrEnum):
    """Where a checklist item came from."""

    STATIC = "static"
    LEARNING = "learning"


@dataclass(frozen=True, slots=True)
class MergeRequest:
    """GitLab merge request or GitHub pull request.

    Attributes:
        provider: host the merge request lives on
        repository: name of the repository in the configuration
        number: number people see, which is the `iid` on GitLab
        title: title on the host
        author: username of the person who raised it
        url: web page of the merge request
        state: whether it is open, merged, or closed
        source_branch: branch with the changes
        target_branch: branch the changes go into
        created_at: when it was raised
        updated_at: when the host last recorded a change to it
        merged_at: when it was merged, or `None` if it was not
    """

    provider: ProviderName
    repository: str
    number: int
    title: str
    author: str
    url: str
    state: MergeRequestState
    source_branch: str
    target_branch: str
    created_at: datetime
    updated_at: datetime
    merged_at: datetime | None


@dataclass(frozen=True, slots=True)
class Comment:
    """One message in a discussion.

    Attributes:
        id: identifier on the host
        author: username of the person or bot who wrote it
        body: Markdown text
        created_at: when it was posted
        is_bot: whether the host marks the author as a bot
    """

    id: str
    author: str
    body: str
    created_at: datetime
    is_bot: bool


@dataclass(frozen=True, slots=True)
class DiffContext:
    """Code an inline discussion is attached to.

    Attributes:
        path: file path, relative to the repository root
        line: line number in the file, or `None` if the host no longer has it
        hunk: diff text around the line, or `None` if the host no longer has it
    """

    path: str
    line: int | None
    hunk: str | None


@dataclass(frozen=True, slots=True)
class Discussion:
    """Comment and the replies to it, which are analyzed together.

    Attributes:
        id: identifier on the host
        url: web page of the discussion
        comments: messages, oldest first
        context: code under discussion, or `None` for a comment on the whole merge request
        resolution: whether the discussion was settled
        resolved_by: username of the person who resolved it, if known
    """

    id: str
    url: str
    comments: tuple[Comment, ...]
    context: DiffContext | None
    resolution: Resolution
    resolved_by: str | None


@dataclass(frozen=True, slots=True)
class Finding:
    """Classification of one discussion.

    Attributes:
        discussion_id: discussion that was classified
        rule_id: rule that matched, or `None` if none did
        category: engineering concern
        feedback_type: what the reviewer was doing
        severity: how much harm the problem could do
        accepted: whether the author took the feedback, or `None` if that is unknown
    """

    discussion_id: str
    rule_id: str | None
    category: Category
    feedback_type: FeedbackType
    severity: Severity
    accepted: bool | None


@dataclass(frozen=True, slots=True)
class LearningSource:
    """Discussion that supports a learning.

    Attributes:
        repository: name of the repository in the configuration
        merge_request: number of the merge request
        discussion_id: identifier of the discussion on the host
        url: web page of the discussion
    """

    repository: str
    merge_request: int
    discussion_id: str
    url: str


@dataclass(frozen=True, slots=True)
class Learning:
    """Lesson drawn from findings that share a rule.

    Attributes:
        id: stable identifier, unchanged when the analysis is run again
        repository: repository the lesson applies to, or `None` if it applies to all
        rule_id: rule the findings share
        category: engineering concern
        lesson: what to know
        prevention: what to check before raising a merge request
        confidence: how strongly the evidence supports it
        status: what a person has decided about it
        sources: discussions behind it
    """

    id: str
    repository: str | None
    rule_id: str
    category: Category
    lesson: str
    prevention: str
    confidence: Confidence
    status: LearningStatus
    sources: tuple[LearningSource, ...]


@dataclass(frozen=True, slots=True)
class ChecklistItem:
    """One thing to check before raising a merge request.

    Attributes:
        text: question to answer
        category: engineering concern
        origin: whether it is a general practice or came from a learning
        learning_id: learning behind it, or `None` for a static item
        occurrences: number of merge requests that received the feedback
    """

    text: str
    category: Category
    origin: ChecklistOrigin
    learning_id: str | None
    occurrences: int
