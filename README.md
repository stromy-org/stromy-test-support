# Stromy Test Support

Pytest plugin: network guard, frozen clock and per-test timeout for every Stromy Python repository

## Install

Pin a tag as a git+URL dependency, in the consumer's test group:

```toml
[dependency-groups]
dev = ["stromy-test-support"]

[tool.uv.sources]
stromy-test-support = { git = "https://github.com/stromy-org/stromy-test-support.git", tag = "v0.1.0" }
```

The plugin loads from the installed package through the `pytest11` entry point. The
consumer adds nothing to `conftest.py`.

## What it provides

- **Network guard** on every test: a connection or name lookup to a non-loopback address
  raises `NetworkRefusedError` naming the address, before DNS or transport is reached. Every
  refusal is recorded, so a test that catches the exception (product code often wraps a
  provider call in `except Exception`) still ends red. `@pytest.mark.network` lifts the guard.
  A repository whose live tiers already carry their own markers (for example `deployed` or
  `upstream_live`, which its default run deselects) names them in the ini list
  `stromy_network_markers`; a test carrying one of them is treated like `network`:

  ```toml
  [tool.pytest.ini_options]
  stromy_network_markers = ["deployed", "upstream_live"]
  ```
- **`frozen_clock` fixture**: `datetime.now`, `date.today` and `time.time` all read one fixed
  instant (2026-01-15T12:00:00Z), also for classes a module bound with `from datetime import
  datetime`. `frozen_clock.advance(seconds=...)` moves all three together. `now()` without a
  timezone is naive UTC.
- **Per-test timeout** (POSIX, `SIGALRM`): a phase (setup, call, teardown) that outlives its
  limit is interrupted and the failure names the node id. `--stromy-timeout=SECONDS`, ini
  `stromy_timeout`, or `@pytest.mark.stromy_timeout(seconds)`; `0` disables; default 120 s.

## Tests of the guards themselves

Hermetic: the clock is injected, a blocked connection is proved against a reserved address
(192.0.2.1) with recorders in place of the real primitives, and the timeout is proved on a
child pytest run with a one-second limit.

## Tests

```bash
uv run pytest
```

## Releases

This library is consumed by downstream repos via `[tool.uv.sources]` git+URL pins. To cut a release:

1. Bump `[project].version` in `pyproject.toml` on `main` — a normal reviewed PR. Relock (`uv lock`) in the same commit.
2. Actions -> **Release** -> *Run workflow* (or `gh workflow run release.yml`).

**You never type a tag.** The workflow derives it from `[project].version`, runs
every gate — default branch, main-ancestry, lint, types, tests, lockfile, build —
and creates the tag and the GitHub Release only if they all pass. Dispatching
without having bumped the version is refused before anything is built.

Consumer pins are not your job: stromy-org's `internal-lib-pins.yml` reconciles
them daily from every consumer's own `[tool.uv.sources]`.

See `stromy-org/infra-docs/ai/internal-libs.md` for the full release pattern.

## Agent instructions

See `AGENTS.md` (canonical, cross-vendor). `CLAUDE.md` and `.github/copilot-instructions.md` are regenerated from it by `scripts/render-agent-md.py`.
