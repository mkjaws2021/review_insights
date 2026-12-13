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
                              integ or master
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
| `scripts/build_wheel.sh` | Builds and checks the wheel; used by `package` |
| `.gitlab-ci.yml` | The same pipeline for GitLab |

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
- `if` limits it to pushes to `integ` and `master`. Feature branches stop after `package`; their wheel
  can be downloaded from the run page until GitHub deletes it. Pull requests never publish, since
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

3. **Build and check the wheel** with `scripts/build_wheel.sh`. It builds from a clean copy of the
   commit, two times, and fails if the two wheels differ by even one byte. Build tools are checked
   against the hashes in `uv.lock`. It then installs the wheel in a clean environment, imports it,
   and checks its version, which catches a wheel that builds but does not install.

4. **Upload it as an artifact,** which is how files pass between jobs: each job runs on its own
   machine.

## Job 3: publish

This job runs only on `integ` and `master`.

1. **Download the wheel** from job 2. It is not rebuilt, so what is published is what was checked.
2. **Install ORAS,** a tool that uploads any kind of file to a container registry.
3. **Tag the commit.** This comes first, so a version that already
   belongs to another commit stops the job before anything is uploaded.
4. **Push to the container registry,** `ghcr.io/mkjaws2021/review_insights`. GitHub Packages has no
   Python registry, so the wheel is stored here as a generic file. `pip` cannot install from it.
5. **Create a GitHub release** with the wheel attached, which `pip` can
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

## The same pipeline on GitLab

GitHub ignores `.gitlab-ci.yml`, and GitLab ignores `.github/`, so each host runs its own file. Both
call the same scripts, so one commit gets the same version on either host.

| | GitHub | GitLab |
| --- | --- | --- |
| Checks | Separate steps in `test.yml` | All `prek` hooks, which are the same checks |
| Version and wheel | `scripts/` | `scripts/` |
| Published to | Container registry | Project's PyPI package registry, which `pip` can use |
| Release | GitHub release | GitLab release, which has no pre-release mark |
| Login | `GITHUB_TOKEN` | `CI_JOB_TOKEN`, also temporary and set by GitLab |

No secrets need to be created on either host. On GitLab, the person who starts the pipeline must be
allowed to create tags; if tags are protected, include them.

## Why versions are pinned

```yaml
uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
```

A tag such as `v7.0.1` can be moved to different code; a commit hash cannot. Pinning makes runs
repeatable and protects against a hijacked action. uv, Python, and ORAS are pinned by version.

The exception is the runner, `ubuntu-24.04`: GitHub still updates the software on it.

## Is this setup appropriate?

Yes for its goal: versioned, reproducible packages through one pipeline that every branch shares.
Feature branches are tested and built but not published, which keeps the registry to versions worth
installing and means only `integ` and `master` runs can write to the repository.

Known limits:

| Point | Effect | Option |
| --- | --- | --- |
| A feature push with an open PR runs twice | Uses extra minutes | Keep it: without the push run, a branch gets no checks until its PR is open |
| Pinned versions do not update themselves | Fixes are missed until someone edits the files | Add Dependabot for the actions |
| Three quick merges to `integ` | GitHub keeps one waiting run, so the middle merge may get no release | Accept it: the next release contains its changes |

## When a run fails

| Failing step | Usual cause | What to do |
| --- | --- | --- |
| Any step in `test` | A check failed | Run `prek run -a --stage pre-push` locally |
| Install dependencies | `uv.lock` is out of date | Run `uv lock` and commit the result |
| Build and check the wheel | Something in the build varies, such as a timestamp | Compare the two wheels |
| Tag the commit | The version is already used by another commit | Check whether the branch history was rewritten |
| Push to the registry | The token may not write packages | Check the package's access settings on GitHub |
