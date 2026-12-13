# review-insights: build plan

## Goal

Turn the review feedback on past merge requests (GitLab) and pull requests (GitHub) into lessons,
and turn those lessons into a checklist to consult before raising the next one.

The project is done when this works against a real repository on either provider:

```sh
review-insights sync --repo python-service        # fetch new and changed MRs
review-insights analyze --repo python-service     # classify feedback, extract learnings
review-insights learnings list                    # every lesson links to the comments behind it
review-insights checklist generate -o checklist.md
review-insights checklist verify checklist.md     # non-zero exit while items are unchecked
```

In this document "MR" means a merge request or a pull request.

### Out of scope for the first release

Web UI, multi-user server, PostgreSQL, Bitbucket, posting comments back to an MR, and LLM analysis.
The design leaves room for them; milestone 8 covers the LLM.

## Approach

Provider adapters fetch data and map it to a common model. Everything after that point works only
on the common model, so a new provider never touches analysis code.

```text
GitLab REST ----> gitlab.py --+
                              +--> Discussion, MergeRequest --> SQLite (raw feedback)
GitHub GraphQL -> github.py --+                                    |
                                                                   v
                  rules.toml ---------------------------------> analysis
                                                                   |
                                                                   v
                                          findings --> learnings --> checklist
                                                                   |
                                                                   v
                                                     Markdown, JSON, terminal
```

Five principles drive the rest of the plan:

1. **Fetching and analysis are separate.** Raw discussions are stored, so changing a rule means
   re-running `analyze`, not fetching every MR again.
2. **The discussion is the unit of analysis, not the comment.** A reviewer's remark, the author's
   reply, and the resolution together make one finding.
3. **A lesson comes from a rule.** Deterministic code cannot write a lesson from free text. Each
   rule therefore carries its own lesson and checklist wording. Comments that match no rule are
   reported as uncategorized, never guessed at; they show which rule to write next.
4. **Everything is traceable.** A checklist item links to a learning, and a learning links to the
   discussions behind it.
5. **Human decisions survive.** Approving or rejecting a learning is never undone by re-analysis.

### Decisions

| Topic | Decision | Why |
| --- | --- | --- |
| Layout | Flat `review_insights/` | Already in place; tests, coverage, and the wheel use it |
| Python | 3.14 | Already required by `pyproject.toml` and CI |
| Tooling | uv, hatchling, ruff, ty | Already configured; no `requirements.txt` or mypy |
| CLI | Typer | Commands are typed functions |
| HTTP | httpx | Timeouts by default, and a mock transport for tests |
| Validation | Pydantic, at the edges only | Checks config and API payloads; the domain uses dataclasses |
| Storage | Standard library `sqlite3` | One user and a few tables; SQLAlchemy can wait for PostgreSQL |
| Config and rules | TOML | Read by the standard library; YAML would add a dependency |
| GitLab | REST API | Its discussions endpoint gives threads, positions, and resolution |
| GitHub | GraphQL API | Review threads and their `isResolved` state are GraphQL objects |
| Scope of learning | One database, learnings per repository | A lesson in two or more repositories is also global |

New runtime dependencies: `httpx`, `typer`, `pydantic`. All three resolve on Python 3.14.

## Package structure

Modules start small. Split one into a package when it grows past one responsibility, not before.

```text
review_insights/
  __init__.py
  __main__.py         python -m review_insights
  cli.py              parses arguments, prints results, sets exit codes
  service.py          use cases the CLI calls: sync, analyze, generate a checklist
  config.py           loads and validates config.toml
  models.py           dataclasses and enums; imports nothing from this package
  errors.py           domain exceptions
  storage.py          SQLite schema, migrations, reads and writes
  checklist.py        builds, renders, and verifies checklists
  reporting.py        Markdown and JSON reports
  providers/
    __init__.py       create_provider()
    base.py           GitProvider protocol
    http.py           authentication, pagination, retries, rate limits
    gitlab.py
    github.py
  analysis/
    __init__.py
    rules.py          loads rules and matches text
    classify.py       Discussion -> Finding
    learn.py          findings -> learnings
  data/
    rules.toml        built-in rules
    checklist.toml    static checklist items
tests/
  fixtures/           sanitized API payloads
docs/
  architecture.md
  rules.md            how to write a rule
```

Dependencies point inward: `cli` -> `service` -> everything else -> `models`. `analysis` never
imports `providers`, `storage`, or `httpx`.

## Domain model

All records are `@dataclass(frozen=True, slots=True)`. Enums are `StrEnum`. Datetimes are
timezone-aware UTC.

| Record | Fields |
| --- | --- |
| `MergeRequest` | `provider`, `repository`, `number`, `title`, `author`, `url`, `state`, `source_branch`, `target_branch`, `created_at`, `updated_at`, `merged_at` |
| `Comment` | `id`, `author`, `body`, `created_at`, `is_bot` |
| `DiffContext` | `path`, `line`, `hunk` |
| `Discussion` | `id`, `url`, `comments`, `context`, `resolution`, `resolved_by` |
| `Finding` | `discussion_id`, `rule_id`, `category`, `feedback_type`, `severity`, `accepted` |
| `Learning` | `id`, `repository`, `rule_id`, `category`, `lesson`, `prevention`, `confidence`, `status`, `sources` |
| `ChecklistItem` | `text`, `category`, `origin`, `learning_id`, `occurrences` |

Notes on the less obvious ones:

- `number` is the number people see: GitLab `iid`, GitHub `number`.
- `resolution` is `resolved`, `unresolved`, or `not_resolvable`. General comments cannot be
  resolved, which is not the same as being ignored.
- `context` is `None` for a comment on the MR as a whole. `line` and `hunk` are `None` when the
  provider no longer has them, as for an outdated comment.
- `Finding.rule_id` is `None` when no rule matched.
- `Finding.accepted` is true, false, or unknown (`None`).

| Enum | Values |
| --- | --- |
| `Category` | bug, code quality, design, architecture, security, performance, testing, reliability, Python practices, CI/CD, documentation, uncategorized |
| `FeedbackType` | defect, improvement, suggestion, question, clarification, praise |
| `Severity` | high, medium, low |
| `Confidence` | high, medium, low |
| `LearningStatus` | candidate, approved, rejected |

### Provider interface

```python
class GitProvider(Protocol):
    """Reads merge requests and their review discussions from a Git host."""

    def merge_request(self, number: int) -> MergeRequest:
        """Return one merge request."""
        ...

    def merge_requests(self, updated_after: datetime | None = None) -> Iterator[MergeRequest]:
        """Yield merge requests, least recently updated first."""
        ...

    def discussions(self, merge_request: MergeRequest) -> list[Discussion]:
        """Return the discussions on a merge request, with diff context attached."""
        ...
```

There is no `get_diff`: each adapter attaches diff context itself, because the hosts supply it
differently.

| Concern | GitLab | GitHub |
| --- | --- | --- |
| Inline threads | `/merge_requests/:iid/discussions` | `pullRequest.reviewThreads` |
| General comments | Same endpoint, notes without a position | `reviews` bodies and `comments` |
| Resolution | `resolvable` and `resolved` on notes | `isResolved` on the thread |
| Hunk | Not on the note; read from the MR diff | `diffHunk` on the comment |
| Noise to drop | Notes with `system: true` | Reviews with an empty body |
| Changed since | `updated_after` filter | Order by `UPDATED_AT` descending, stop at the cursor, reverse |
| Token scope | `read_api` | Pull requests: read |

## Analysis rules

### A rule

```toml
[[rule]]
id = "missing-timeout"
category = "reliability"
severity = "medium"
patterns = ['\btime-?out\b']
lesson = "Network calls without a timeout can hang the caller indefinitely."
prevention = "Does every network call set an explicit timeout?"
```

Patterns are case-insensitive regular expressions, matched against the reviewer's comments after
code blocks and quoted text are removed. If several rules match, the one with the most matching
patterns wins, then the first in the file. Users add or override rules, by `id`, in their own
`rules.toml`.

### From discussion to finding

1. Skip a discussion started by the MR author or by a bot.
2. Match the rules to get the category, severity, and rule.
3. Set the feedback type from the wording: praise, question, suggestion ("consider", "nit"), or
   defect ("this breaks", "incorrect"). The default is improvement.
4. Set `accepted`: true if the discussion is resolved or the author agreed, false if the author
   declined, otherwise unknown. An explicit refusal outranks resolution.

### From findings to learnings

Findings that share a rule and a repository make one learning. Praise, questions, and
clarifications make none.

| Confidence | When |
| --- | --- |
| High | At least one accepted defect |
| Medium | At least one accepted improvement or suggestion |
| Low | Anything else |

Occurrences count **distinct MRs**, so ten comments on one MR count once.

### From learnings to checklist

| Learning | On the checklist |
| --- | --- |
| Approved | Always |
| Rejected | Never |
| Candidate, high or medium confidence | Once seen in `minimum_occurrences` MRs (default 2) |
| Candidate, low confidence, or written by an LLM | Only after approval |

A generated checklist combines the static items, the repository's learnings, and global learnings,
ordered by occurrences within each category. It is a Markdown file with checkboxes, so ticking a box
is the completion tracking and `checklist verify` reads it back.

## Configuration

The tool analyzes other repositories, so its data lives in the user's home directory, not in a
project: `~/.review-insights/` holds `config.toml`, `rules.toml`, and `insights.db`. The
`REVIEW_INSIGHTS_HOME` variable moves it.

```toml
[analysis]
authors = ["my-username"]   # whose MRs to learn from; empty means everyone
bots = ["renovate-bot"]     # in addition to accounts the host marks as bots
minimum_occurrences = 2

[repositories.python-service]
provider = "gitlab"
base_url = "https://gitlab.example.com"
project = "my-group/python-service"

[repositories.web-app]
provider = "github"
project = "my-organization/web-app"
```

Configuring repositories by name lets one installation cover both providers. Tokens come only from
`GITLAB_TOKEN` and `GITHUB_TOKEN`. A token found in the config file is an error, and tokens never
appear in logs or exception messages. `base_url` must use HTTPS.

## Milestones

Each numbered step is one commit that passes `prek run -a --stage pre-push`. Each milestone is one
`feature/` branch from `integ` and one PR back into it, reviewed before it merges. `integ` merges
into `master` for a release. Write code with the `write-code` skill and tests with `write-tests`.

### 0. Repository fixes

- [x] 0.1 Create `master` and `integ`, and run CI on pushes to both. Record the branch workflow in
      `AGENTS.md`.
- [x] 0.2 Fix the `README.md` badge links: they say `mkaws2021`, the remote is `mkjaws2021`.
- [x] 0.3 Record the project's purpose in `AGENTS.md`, which asks for it.
- [x] 0.4 Add `scripts/next_version.py`, which calculates a semantic version for each branch.
- [x] 0.5 Build the wheel reproducibly in CI on every branch, and publish it from `integ` and
      `master`.

### 1. Foundation

- [x] 1.1 Add the dependencies. Add `models.py` and `errors.py`; delete the empty
      `review_insights.py`.
- [x] 1.2 Add `config.py`. Test: an unknown provider, an HTTP URL, and a token in the file are each
      rejected with the offending key named.
- [x] 1.3 Add `cli.py`, `__main__.py`, and the `review-insights` script entry. Test: a bad config
      exits with code 2 and one line, not a traceback.

**Done when** `review-insights config check` validates a config file.

### 2. Providers

The riskiest assumption is that one model fits both hosts, so both adapters come before any
analysis.

- [ ] 2.1 Add `providers/base.py` and `providers/http.py`. Tests, using `httpx.MockTransport`: all
      pages are read, 429 and 5xx are retried with a limit, `Retry-After` is honored, and 401 is not
      retried.
- [ ] 2.2 Add `providers/gitlab.py`. Tests from fixtures: replies stay in their thread, system notes
      are dropped, and a general comment has no context.
- [ ] 2.3 Add hunks to GitLab discussions from the MR diff. Test: a comment on an old version gets
      no hunk rather than the wrong one.
- [ ] 2.4 Add `providers/github.py`. Tests from fixtures: the cases in 2.2, plus nested pagination
      when a thread has more comments than one page, and GraphQL errors returned with status 200.
- [ ] 2.5 Add `review-insights show --repo NAME --mr N`, which prints the discussions.

**Done when** `show` prints correct threads and resolution for one real MR on each host, compared by
eye with the web page.

### 3. Storage and sync

- [ ] 3.1 Add `storage.py` with the schema below. Tests: saving an MR twice leaves one copy, and a
      reply deleted on the host disappears on the next save.
- [ ] 3.2 Add `sync`. Tests: a second run fetches only changed MRs; a run that fails halfway resumes
      without losing any.
- [ ] 3.3 Add `sync --full` and `sync --mr N`, which ignore the cursor.

| Table | Holds |
| --- | --- |
| `merge_requests` | One row per MR; unique on provider, project, and number |
| `discussions`, `comments` | Raw feedback; replaced as a whole when their MR changes |
| `findings` | Derived; rebuilt by `analyze` |
| `learnings`, `learning_sources` | Rebuilt by `analyze`, keyed by repository and rule |
| `learning_decisions` | Approvals and rejections; never written by `analyze` |
| `sync_state` | Cursor per repository |

`PRAGMA user_version` tracks the schema version. Each MR is saved in one transaction, and the cursor
moves only past MRs already saved.

**Done when** a second `sync` of an unchanged repository makes only the listing request.

### 4. Classification

- [ ] 4.1 Add `analysis/rules.py` and `data/rules.toml` with 20 to 30 rules. Tests: an invalid
      pattern names its rule, and words inside a code block do not match.
- [ ] 4.2 Add `analysis/classify.py`. Parametrized tests cover each feedback type and each
      `accepted` outcome.
- [ ] 4.3 Add `analyze` and `patterns`, which lists recurring rules by number of MRs.
- [ ] 4.4 Label about 100 real discussions by hand and measure against them. Keep the labels outside
      the repository if the source is private.

**Done when** at least 80% of the categories assigned in the labeled set are right, and the
uncategorized share is reported. If precision falls short, fix the rules before milestone 5: wrong
categories become wrong lessons. Adjust the 80% target once there is a first measurement.

### 5. Reports

- [ ] 5.1 Add `reporting.py` with a per-MR and a per-repository report in Markdown. Test: comment
      text containing Markdown or HTML cannot break the report's structure.
- [ ] 5.2 Add JSON output with a `schema_version` field.

**Done when** `review-insights report --repo NAME --format markdown` shows counts by category and
links every finding to its discussion.

### 6. Learnings

- [ ] 6.1 Add `analysis/learn.py`. Tests: ten comments on one MR count as one occurrence, and each
      confidence level is reached as specified.
- [ ] 6.2 Add `learnings list`, `show`, `approve`, and `reject`. Test: a rejection survives
      re-analysis.
- [ ] 6.3 Add global learnings. Test: a rule seen in two repositories appears once, with sources from
      both.
- [ ] 6.4 Add `learnings export`, which writes the knowledge base as Markdown.

**Done when** every exported learning links to at least one original discussion.

### 7. Checklist

- [ ] 7.1 Add `checklist.py` and `data/checklist.toml` with about 10 static items. Tests cover each
      row of the promotion table above.
- [ ] 7.2 Add `checklist generate`, with `--repo` and `-o`. Test: a learning that matches a static
      item replaces it rather than repeating it.
- [ ] 7.3 Add `checklist verify FILE`. Test: an unchecked item gives exit code 1.
- [ ] 7.4 Write `README.md` usage, `docs/architecture.md`, and `docs/rules.md`. Update the structure
      section of `AGENTS.md`.

**Done when** you have used a generated checklist before a real MR. This is release 0.1.0.

### 8. LLM assistance (optional)

Start only if the uncategorized share from milestone 4 is high enough to matter.

- [ ] 8.1 Define a `Classifier` protocol that the rules already satisfy, and add an LLM version that
      sees only what the rules left uncategorized.
- [ ] 8.2 Draft new rules from groups of uncategorized comments, for a person to approve.

Constraints: off by default; the tool states that comments and code will be sent to a third party
before the first use; comment text is treated as untrusted input; output is validated against the
enums; and anything the LLM writes needs approval. Compare it with the milestone 4 labels before
keeping it.

### 9. Automation (optional)

- [ ] 9.1 Document a scheduled `sync` and `analyze` using cron, Task Scheduler, or CI.
- [ ] 9.2 Document `checklist verify` as a pre-push hook.

## Testing

- No test uses the network. Adapters run against `httpx.MockTransport` and saved payloads.
- Fixtures are trimmed and sanitized: no real names, project paths, tokens, or proprietary code.
- Storage tests use a real SQLite file in `tmp_path`, not a mock.
- One end-to-end test per provider runs `sync`, `analyze`, and `checklist generate` from fixtures,
  and checks that the last links back to the first.

## Risks

| Risk | Response |
| --- | --- |
| Keyword rules misread comments | Measure in 4.4 before building on them; leave the rest uncategorized |
| Resolving a thread may not change the MR's update time, so sync misses it | Check on both hosts in 3.2; if so, always re-fetch open and recently merged MRs |
| Resolved does not always mean agreed | An explicit refusal outranks resolution; people can reject a learning |
| Few MRs means few recurring patterns | Static items keep the checklist useful; `minimum_occurrences` can be 1 |
| Stored comments may contain private code | The database stays on the machine, outside any repository; nothing is sent elsewhere |
| A self-hosted GitLab may be an old version | Record the version tested; fail with a clear message when a field is missing |

## Open questions

Each has a default, so none blocks milestone 1.

1. **Which provider do you use most?** Default: GitLab first, as ordered above. If your history is
   on GitHub, swap 2.2 and 2.4 to reach real data sooner.
2. **Whose MRs should it learn from?** Default: only yours, through `authors`. Learning from a whole
   team gives more patterns but stores colleagues' feedback, which they may want to know about.
