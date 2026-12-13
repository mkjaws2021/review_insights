# How the CI pipeline works

Every push to GitHub starts the pipeline in `.github/workflows/ci.yml`. It answers three questions:

1. **Is the code good?** The `test` job runs the checks and tests.
2. **Can it be packaged?** The `package` job works out a version and builds the wheel.
3. **Should others get it?** The `publish` job uploads that wheel, on some branches only.

```text
push or pull request
        |
      ci.yml
        |
        +--> test -------+
        |                +--> publish
        +--> package ----+    only after both pass, and only on a push to
                              feature/*, integ, or master
```

`test` and `package` do not depend on each other, so they run at the same time. A full run takes
about 30 seconds.

## The files

| File | Role |
| --- | --- |
| `.github/workflows/ci.yml` | Decides when things run and in what order; does no work itself |
| `.github/workflows/test.yml` | The `test` job |
| `.github/workflows/package.yml` | The `package` job |
| `.github/workflows/publish.yml` | The `publish` job |
| `.github/actions/setup/action.yml` | Installs uv and Python; shared by `test` and `package` |
| `scripts/next_version.py` | Calculates the version; used by `package` |

The three job files are *reusable workflows*: they start with `on: workflow_call`, so they run only
when another workflow calls them. Each branch carries its own copy of these files, so a branch gets
pipeline changes when it is updated from `integ`.

## ci.yml, part by part

### When it runs

```yaml
on:
  pull_request: {}
  push:
    branches: ['**']
```

- `push` with `'**'` means every branch, including names with a slash such as `feature/m1`.
- `pull_request` tests the result of *merging* the branch into its target. A branch can pass alone
  and still break once combined with newer work, and this catches that.

A push to a branch with an open PR therefore starts two runs. They test different things.

### What it may do

```yaml
permissions:
  contents: read
```

GitHub gives each run a temporary token. Here it can only read the code. The `publish` job alone
asks for more, so a problem in a test tool cannot change the repository or publish a package.

### What happens when runs overlap

```yaml
concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.ref_name != 'integ' && github.ref_name != 'master' }}
```

Only one run per branch is active at a time.

- On a feature branch, a new push cancels the older run, whose result no longer matters.
- On `integ` and `master`, the active run finishes first, because stopping halfway could leave a
  tag without its release.

### The jobs

```yaml
publish:
  needs: [test, package]
  if: >-
    github.event_name == 'push' && (...)
```

- `needs` makes `publish` wait for both jobs. If either fails, nothing is published.
- `if` limits it to pushes to `feature/*`, `integ`, and `master`. Pull requests never publish, since
  they may come from someone else's fork.
- `with: tag:` hands over the version that `package` calculated, so it is calculated only once.

## Job 1: test

| Step | Why |
| --- | --- |
| Check out the code | The runner starts empty |
| Set up uv and Python | Exact versions, the same on every run |
| `uv sync --locked` | Installs what `uv.lock` lists; fails if it disagrees with `pyproject.toml` |
| TOML, YAML, and whitespace checks | Catches broken config files and leftover merge markers |
| `rumdl` | Markdown format and style |
| `ruff format` and `ruff check` | Python format and likely mistakes |
| `ty check` | Type errors |
| `pytest` | Behavior |

These are the checks that `prek` runs on your machine. CI repeats them because local hooks can be
skipped or not installed. CI only reports problems; it never fixes files.

## Job 2: package

1. **Check out with full history** (`fetch-depth: 0`). The version depends on past commits and tags,
   and GitHub fetches only the latest commit by default.

2. **Calculate the version.** The script finds the latest release tag and reads the commits since.

   | Branch | Example | Meaning |
   | --- | --- | --- |
   | `master` | `0.2.0` | Release |
   | `integ` | `0.2.0-rc.5` | Release candidate |
   | Any other | `0.2.0-dev.5+g1a2b3c4d` | Development build of commit `1a2b3c4d` |

   A `feat:` commit raises the middle number. A breaking change (`feat!:`) raises the first, or the
   middle one before 1.0.0. Anything else raises the last.

3. **Build twice and compare.** Hatchling builds the wheel two times, and the job fails if they
   differ by even one byte. Build tools are checked against the hashes in `uv.lock`.

4. **Install the wheel** in a clean environment, import it, and check its version. This catches a
   wheel that builds but does not install.

5. **Upload it as an artifact,** which is how files pass between jobs: each job runs on its own
   machine.

## Job 3: publish

1. **Download the wheel** from job 2. It is not rebuilt, so what is published is what was checked.
2. **Install ORAS,** a tool that uploads any kind of file to a container registry.
3. **Tag the commit** (`integ` and `master` only). This comes first, so a version that already
   belongs to another commit stops the job before anything is uploaded.
4. **Push to the container registry,** `ghcr.io/mkjaws2021/review_insights`. GitHub Packages has no
   Python registry, so the wheel is stored here as a generic file. `pip` cannot install from it.
5. **Create a GitHub release** (`integ` and `master` only) with the wheel attached, which `pip` can
   install by URL. A release from `integ` is marked as a pre-release.

### Where the login comes from

```sh
oras login ghcr.io --username "$GITHUB_ACTOR" --password-stdin <<< "$GH_TOKEN"
```

- `GITHUB_ACTOR` is set by GitHub on every run: the username of whoever started it, such as the
  person who pushed. Nobody has to define it.
- `GH_TOKEN` is the run's temporary token, and it is what grants access. It expires when the job
  ends, so there is no password to store or rotate.
- `--password-stdin` keeps the token out of the command line, where other processes could read it.

## Why versions are pinned

```yaml
uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
```

A tag such as `v7.0.1` can be moved to different code; a commit hash cannot. Pinning makes runs
repeatable and protects against a hijacked action. uv, Python, and ORAS are pinned by version.

The exception is the runner, `ubuntu-24.04`: GitHub still updates the software on it.

## Is this setup appropriate?

Yes for the goal it was given: versioned, reproducible packages from every branch, through one
shared pipeline. It is more than a project this small strictly needs, and these parts could change:

| Point | Effect | Option |
| --- | --- | --- |
| Every feature push is published | Development versions pile up in the registry, and nothing removes them | Publish only from `integ` and `master`; feature wheels stay available as run artifacts |
| `publish` can write to the repository on feature branches | It needs that only to tag and release, so this is more access than necessary | Solved by the option above |
| A feature push with an open PR runs twice | Uses extra minutes | Run `push` only on `integ` and `master`, once feature branches stop publishing |
| Pinned versions do not update themselves | Fixes are missed until someone edits the files | Add Dependabot for the actions |
| Three quick merges to `integ` | GitHub keeps one waiting run, so the middle merge may get no release | Acceptable: the next release contains its changes |

**Recommendation:** stop publishing from feature branches. That settles the first two rows and makes
the pipeline simpler. The cost is that a feature build can be downloaded only from its run page, and
only until GitHub deletes the artifact. Keep the duplicate runs for now: they are short, and without
them a feature branch gets no checks until its PR is open.

## When a run fails

| Failing step | Usual cause | What to do |
| --- | --- | --- |
| Any step in `test` | A check failed | Run `prek run -a --stage pre-push` locally |
| Install dependencies | `uv.lock` is out of date | Run `uv lock` and commit the result |
| Build twice and compare | Something in the build varies, such as a timestamp | Compare the two wheels |
| Tag the commit | The version is already used by another commit | Check whether the branch history was rewritten |
| Push to the registry | The token may not write packages | Check the package's access settings on GitHub |
