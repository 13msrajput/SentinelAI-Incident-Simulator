# Reproduce SentinelAI locally

[Overview](README.md) · [Case study](docs/portfolio/project-case-study.md) · [Database walkthrough](docs/portfolio/demo-script.md)

## Install

The measured reference environment is Windows x64, PowerShell, Python 3.12.4, Node 24.16.0 and npm 12.0.2. These versions describe the experiment. Check [runtime security limits](SECURITY.md#hosting-limits) before using them. Use an empty directory extracted from this source distribution. Use the project root for commands unless otherwise indicated. The Python and npm locks require cached packages or package registry access during installation. No cloud account, training run or LLM is needed for the guest application. Stop on any nonzero exit.

```powershell
py -3.12 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --only-binary=:all: --require-hashes -r backend/requirements/dev-win-py312.txt
& $python -m pip install --only-binary=:all: --require-hashes -r backend/requirements/training-win-py312.txt
& $python -m pip check
npm.cmd --prefix frontend ci --ignore-scripts --no-audit
if (-not (Test-Path -LiteralPath .env)) { Copy-Item .env.example .env }
& $python scripts/verify-serving.py
& $python -m alembic -c backend/alembic.ini upgrade head
& $python -m alembic -c backend/alembic.ini current
```

Expect `0009_remediation`. The serving verification script checks a detector and two predictors in [deploy/serving](deploy/serving) before installing them into ignored local storage. An altered release must fail verification. Never replace a digest just to make verification pass.

## Run the native console

Start `.\scripts\start-api.ps1`. In a second window at the same root, run `.\scripts\start-web.ps1`. Check [readiness](http://127.0.0.1:8000/api/v1/ready), then open [the guest entry point](http://127.0.0.1:5173/auth/login). Follow the [22-step scenario](docs/portfolio/demo-script.md). Stop both foreground processes with Ctrl+C before browser testing.

If PowerShell blocks local scripts, leave its policy in place. After applying migrations, run the two underlying commands in separate windows.

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000 --workers 1 --no-access-log --no-proxy-headers --limit-concurrency 32 --timeout-keep-alive 5
npm.cmd --prefix frontend run dev
```

[Example settings](.env.example) select the local profile, `sqlite:///.local/sentinel.db`, `http://127.0.0.1:5173` and deterministic generation. The native API reads the root environment file and process overrides. Keep `VITE_API_BASE=/api/v1`. Browser configuration is public. Choose a fresh directory if an existing installation contains private data. A reload can end access to a guest workspace.

For optional private access, an existing compatible Supabase Auth project must allow `http://127.0.0.1:5173/auth/callback`. Configure `AUTH_ISSUER` with the project's HTTPS issuer ending in `/auth/v1`, `AUTH_AUDIENCE=authenticated`, its publishable client key in `AUTH_PUBLISHABLE_KEY` and the matching ES256 or RS256 signing algorithm. Never supply a service-role key. The guest profile leaves all three identity values empty. No hosted email test is implied.

## Tests

The following commands use the same local environment. Browser suites start their own disposable issuer and storage on loopback ports 8011 and 5181. Windows uses installed Edge by default. Set `SENTINEL_TEST_BROWSER_PATH` only to select another installed browser. The static browser check uses Edge and Brave.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python scripts/check_public.py
& $python scripts/check-release.py
& $python -m ruff check backend scripts/check-compose.py
& $python -m ruff format --check backend scripts/check-compose.py
& $python -m mypy --config-file backend/pyproject.toml backend/app
& $python -m pytest backend/tests -q
npm.cmd --prefix frontend run lint
npm.cmd --prefix frontend run format:check
npm.cmd --prefix frontend run typecheck
npm.cmd --prefix frontend run test:ci -- --maxWorkers=1
npm.cmd --prefix frontend run build
npm.cmd --prefix frontend run test:e2e
& $python scripts/evaluate-remediation.py
& $python scripts/verify-remediation-restart.py
```

Compare the 12 [remediation cases](docs/testing/evidence/m9-evaluation.json) separately from elapsed times and worker memory. The restart test expects one effect across retries. For identity denial, malformed input, artifact failure and stale decisions see [security tests](SECURITY.md).

### Dependency checks

Run these checks with package registry access. The audit tools query public advisories using package names and versions. Run the PostgreSQL harness audit after its separate installation below.

```powershell
.\.venv\Scripts\python.exe -m pip_audit --local
npm.cmd --prefix frontend audit
npm.cmd --prefix frontend audit --omit=dev
```

The Python command covers the installed environment. The Linux and container locks need separate checks. Package audits cannot establish the safety of a base image, the interpreter or an exposed service.

## Static replay

```powershell
.\.venv\Scripts\python.exe scripts/export-replay.py
.\.venv\Scripts\python.exe scripts/test-replay.py
npm.cmd --prefix frontend run build:portfolio
npm.cmd --prefix frontend run build:portfolio
npm.cmd --prefix frontend run test:portfolio
npm.cmd --prefix frontend run preview:portfolio
```

Open [the isolated preview](http://127.0.0.1:4192/). The second build checks byte identity. The site is limited to seven files under `.local/portfolio/site`, including local fonts, notices and header configuration. Use only this directory as a static site root. Preserve the restrictive headers and deny unknown paths. Never point hosting at the repository root. The native build is a separate client that expects an API.

The default export command validates the checked-in projection. To repeat the simulator experiment, start with no existing local captures and allow several minutes. Run the following in the same fresh installation.

```powershell
.\.venv\Scripts\python.exe scripts/capture-replay.py
.\.venv\Scripts\python.exe scripts/check_public.py --fresh-replay
```

The second command validates the checked-in manifest, projects the fresh recordings, checks the model ledger and compares the recorded content. It reports differences in the UTC date, measured execution duration and run-bound proposal digest separately. These values are validated and can vary per run. Every other projected field must match. The strict `scripts/export-replay.py --compare` option checks every byte and is intended for the exact original captures. A fresh recording normally fails that stricter test. Keep raw captures local.

## Offline experiments

Use a separate fresh installation and the training lock. Run one job at a time. Training writes locally generated data, experiments and detector outputs to ignored directories. Neither the serving pins nor the workspace model pointer change. An exported source archive has no Git revision, so the new detector ledger records a null revision. A Git checkout records its own actual revision.

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
Push-Location backend
try {
  & $python -m training.experiment
  if ($LASTEXITCODE) { throw 'Detector refit failed' }
  & $python -m training.outlook
  if ($LASTEXITCODE) { throw 'Prediction refit failed' }
} finally { Pop-Location }
$run = Get-ChildItem ml/experiments/runs/commerce-outlook-v2 -Directory | Sort-Object Name -Descending | Select-Object -First 1
& $python scripts/replay-frozen.py
& $python scripts/verify-prediction.py $run.FullName --score
& $python scripts/verify-serving.py
```

Compare the refitted detector digest with [the serving pin](backend/app/detection/release.json) and [the original experiment](docs/ml/evidence/experiment.json). The latter omits the source revision. Replaying checks diagnostics, graph partitions, incident fixtures, retrieval and briefing results. Rescoring checks the predictive partitions, selection, artifacts, 7,216 held-out examples and forecast errors. Refit timing, memory use and run timestamps vary.

## Optional inference

The native application can use a separately installed CPU-only Ollama runtime and `qwen2.5:1.5b` Q4_K_M. The [adapter](backend/app/knowledge/provider.py) pins the exact model manifest. The launcher expects `.local/ollama-0.40.22-cpu/ollama.exe` and an existing `.local/ollama-models` store. No weights or daemon ship here. The previous trial approached physical memory exhaustion on an 8 GB system. Keep deterministic mode when headroom is limited.

For an isolated synthetic private fixture, run `.\scripts\start-local-ollama.ps1`, set `AI_MODE=local_llm` in the local environment and restart the API. Leave the provider on `http://127.0.0.1:11434`. Confirm the actual report mode, version, digest and citation. Stop the daemon after use and restore deterministic mode. [Provider constraints and measurements](docs/ai/investigations.md)

## Database rehearsal

The optional embedded PostgreSQL check uses its own pinned package. It runs migrations and permission tests without access to a server.

```powershell
npm.cmd --prefix tools/postgres ci --ignore-scripts --no-audit
npm.cmd --prefix tools/postgres audit
node scripts/check-identity-postgres.mjs
.\.venv\Scripts\python.exe scripts/check-compose.py
```

Compose configuration checks require a compatible Docker CLI with Compose. The script uses dummy inputs for five configurations with and without the delay overlay. It starts no containers. The [container recipe](Dockerfile), [isolated topology](compose.yaml) and [rehearsal](scripts/rehearse.py) are lab materials. Review images, resource limits and [hosting risks](SECURITY.md#hosting-limits) before considering a separate runtime trial. Embedded PostgreSQL and Compose parsing do not prove a hosted installation works.
