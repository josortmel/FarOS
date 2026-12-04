# CI of FarOS

This sheet records what the public CI checks and why. The workflow (`.github/workflows/ci.yml`) is its translation. If you change one, change the other in the same commit.

1. **What it is:** public (github.com/josortmel/FarOS), so it gets full CI with `main` protected. The public repo is an export of a private working repo (see 5).

2. **Languages and tools** (pinned versions, configuration in the repo):
    - Python (`faros/`, `tests/`, `tools/`):
        - Tests: pytest. The CI step requires pytest's summary and `MIN_TESTS` = 1080 passed, because a run cut short can still exit 0.
        - Lint and format: ruff check and ruff format.
        - Dead code: vulture over `faros/` at `--min-confidence 60`. Exit codes other than 0 or 3 are an error, and the checked false positives live in `vulture_whitelist.py`, each with its reason.
        - Coverage: a report on Python 3.14 only. It never fails the build, because a percentage gate rewards tests that touch code without checking it.
        - Types: not checked yet.
        - Versions: ruff and vulture are pinned in `pyproject.toml`.
    - The Electron app (`app/`):
        - Tests: `node --test`.
        - Lint and format: eslint and prettier, at the exact versions in `app/package-lock.json`.
    - Each check runs even if another one fails.

3. **What is promised and what is tested:**
    - Promised: Windows (the installer is for Windows) and Python >= 3.11 (`requires-python`).
    - Tested: the suite on `windows-2025` with Python 3.11 (the minimum) and 3.14 (what runs at home).
    - Lint, format, dead code and the secret scan do not depend on the OS, so they run on `ubuntu-24.04`.
    - Runner images are pinned and never `-latest`.
    - Linux and macOS are planned separately (#1360).

4. **What it touches outside its folder:**
    - The live database in `%LOCALAPPDATA%`.
    - The home relay.
    - Claude Code (the `claude` binary).
    - The DeepSeek balance API and the key store.
    - How the tests isolate it:
        - `tests/conftest.py` fixes its own roster through the environment.
        - It turns the relay bell off (`FAROS_TIMBRE=0`).
        - It puts a fake `claude` first on the PATH before anything is imported.
        - It stubs the balance and key lookups so that nothing reaches the network.
        - Tests build their own database in a temporary folder (37 test files).
    - **Gap:** nothing redirects `%LOCALAPPDATA%` for the whole suite, and no test watches that the suite leaves the real database untouched. A test that calls `connect()` without a path would reach the live database (CI/CD manual, step 4).

5. **Source and copy:**
    - The public repo is an export of the private working repo, built from a whitelist of the files that travel.
    - The exporter refuses to run if a file is neither IN nor OUT with its reason.
    - Fixes are made in the source, because the next export overwrites the copy.
    - `ci.yml`, `vulture_whitelist.py` and this sheet live in the source and travel with every export.

6. **Version and releases:**
    - The version lives in `pyproject.toml` (and its copies). The CHANGELOG has a section for each release.
    - **The release is created at home, not by CI.** What is attached (the Windows installer, with the daemon packaged inside, and its blockmap) is only built at home. Command: `gh release create vX.Y.Z --target main` (or the full sha, never the short one), with the CHANGELOG section as the notes.

7. **Protection and hooks:**
    - Required checks on `main`: the `check` jobs (both Pythons), `lint` and `secrets`. Merges go through a PR, and a direct push to `main` is refused.
    - The repo is in `REPOS` of the home `subir_a_github.py` hook, which blocks a push to `main` and waits for CI after a push or a merge.
    - The home privacy gate runs on every push.

8. **Flaky tests:**
    - Re-running new or changed tests under CPU load is not done yet (#1465).
    - No randomized-order run: the suite already runs together in one process.
    - The calendar tests skip themselves near midnight (4 of them, and CI runs in UTC), which is why `MIN_TESTS` keeps a margin.

9. **Left out of CI:**
    - `judge` tests: they call a real LLM, cost money and are not deterministic. Run with `-m judge`.
    - `stress` tests: they measure waits and depend on the machine. They run at home with `-m stress` before installing.
    - The e2e tests (17 files). They need the daemon, Playwright and the running app, and they are not exported. They run at home.
    - The installer build. It is done at home (see 6).

10. **Who sees a red:**
    - On a PR: whoever exported and opened it, through `esperar_ci.sh` and the hook. They fix it in the source and export again.
    - On `main` after a merge: whoever merged.
    - Scheduled runs: none. Do not add one without saying who reads its result.

11. **Secrets:**
    - The `secrets` job runs `gitleaks` v8.28.0 (docker) over the full history on every PR and push to `main`.
    - The home privacy gate runs on every push.
    - Nothing from the house goes in the code: the repo is public, so names and paths come from the environment or from config files that are not exported.
