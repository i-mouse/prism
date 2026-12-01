# Prism Developer Runbook

This guide covers common gotchas, troubleshooting steps, and configurations for running and debugging the Prism development environment.

---

## 1. Aspire Postgres Volume Password Drift
* **Symptom:** On launching Aspire, the Postgres container starts, but backend services fail to connect, throwing database authentication or password validation errors.
* **Gotcha:** Aspire automatically configures the database connection with auto-generated passwords stored in user secrets. However, if the local Docker data volumes persist across environment updates or configuration changes, the container's initialized credentials can drift from what Aspire injects.
* **Workaround:**
  1. Find the active database Docker volume:
     ```powershell
     docker volume ls | Select-String "postgres"
     ```
  2. Remove the drifted volume (this will nuke the local database cache and force the container to initialize with the current password secrets on the next boot):
     ```powershell
     docker volume rm <volume-name>
     ```
  3. Relaunch the Aspire stack (`F5` in VS Code or `dotnet run --project Prism.AppHost`) to spin up a clean database.

---

## 2. Gemini API quota limits

- Rate limits depend on the API key's tier and the model, and Google changes them. Check the current limits for your key in Google AI Studio before a large run; do not rely on numbers written here.
- Product and dev runs use the AI Studio API key (gemini-3.6-flash for extraction and audit, gemini-3.1-flash-lite as fallback). Paid eval runs use Vertex AI with the same model ids.
- Grounding's primary model runs on Groq's free tier (8K TPM), so most grounding calls fall back to gemini-3.1-flash-lite (archived report, `docs/archive/PRISM_REPORT.md` section 3.8).
- If you hit a 429 or a hard block, wait for the quota window to reset or move the key to a higher tier.

---

## 3. Dynamic Service Ports
* **Symptom:** API calls to Qdrant, MinIO, or RabbitMQ from PowerShell scripts or external tools fail.
* **Gotcha:** Aspire assigns random, dynamic ports to all containerized services (RabbitMQ management, MinIO console, Qdrant Dashboard, pgAdmin) at startup to prevent local port collisions. Do not hardcode these ports in scratch scripts or client applications.
* **Solution:**
  - Open the **Aspire Dashboard** (at the URL printed in the terminal when launching Aspire).
  - Refer to the **Endpoints** column to inspect active ports for the current run and use those.

---

## 4. PowerShell Curl Escaping
* **Symptom:** Triggering chat or upload endpoints via PowerShell `curl` produces JSON parsing errors or target invocation crashes.
* **Gotcha:** In PowerShell, `curl` is an alias for `Invoke-WebRequest`, which processes quote characters in JSON strings incorrectly when passed using the `-d` flag.
* **Solution:** Use native `curl.exe` to bypass the alias, and feed JSON payloads through standard input to avoid character escaping issues:
  ```powershell
  # Example: Triggering a paper-scoped chat query
  @{
      chat_id = "f42b367b-3c9b-4268-9f33-3a1b61e0e37e"
      active_file_id = "f42b367b-3c9b-4268-9f33-3a1b61e0e37e"
      message = "What is the main contribution of this paper?"
  } | ConvertTo-Json | curl.exe -X POST -H "Content-Type: application/json" -d @- http://localhost:<api-port>/api/chat/ask/stream
  ```

---

## 5. VS Code Breakpoint Binding
* **Symptom:** Breakpoints set in TypeScript frontend files or C# backend files appear greyed out and do not trigger.
* **Gotcha:** Breakpoints require correct source maps and debugging host attachments.
* **Solution:**
  - Launch the stack using the configured Aspire launcher in VS Code (`Ctrl+Shift+D` -> choose the Aspire launch configuration -> press `F5`).
  - Make sure the `C# Dev Kit` extension is installed for C# debugging.
  - For Vite/TypeScript UI debugging, breakpoints bind automatically when debugging via the Aspire launcher on Aspire versions 13.4+. If they fail, check that the Vite dev server is serving source maps (it does by default; `sourceMap` in tsconfig has no effect because `noEmit` is true) or debug via Chrome DevTools (`F12` in browser).

## 6. Eval Fixture Regeneration (`check_fixture_freshness` failures)

* **Symptom:** `uv run python -m eval.check_fixture_freshness` (or the "Check fixture freshness" CI step) fails for one or more papers in `docs/evals/fixtures/`.
* **Gotcha:** The failure message tells you exactly which of three independent things went stale — read it before picking a fix, since the three paths are not interchangeable and two of them (full regen, re-match) require a live Postgres connection and `LLM_EXTRACTION_MODEL`/`LLM_EVAL_MATCHER_MODEL` etc. in `.env`, while the third (gold-set verify) only needs `AI_API_KEY`.

| Failure message contains | What changed | Fix |
|---|---|---|
| `prompt_hash ... does not match` / "extraction changed" | The extraction prompt files (`prompts/*.md`, `*.json`) changed | Full regen — re-extracts, re-grounds, re-matches, and freezes everything: `uv run python -m eval.dump_fixture --paper all`, then `uv run python -m eval.verify_matcher_gold` (a full regen doesn't populate `matcher_gold_pass_rate` itself — freshness will still flag it as missing until this runs) |
| `matcher_fingerprint ... does not match` / "matcher changed" | Only `LLM_EVAL_MATCHER_MODEL` / `LLM_EVAL_MATCHER_FALLBACK_MODEL` (or a future matcher prompt file) changed — extraction is untouched | Re-match only, no re-extraction: `uv run python -m eval.rematch_fixture --paper all`, then `uv run python -m eval.verify_matcher_gold` |
| `matcher_gold_pass_rate ... matcher gold check failed or never ran` | The matcher was never calibrated against `docs/evals/matcher_gold.json`, or `rematch_fixture` just cleared a stale pass_rate | `uv run python -m eval.verify_matcher_gold` |

* **Why re-match is separate from full regen:** extraction (claims, grounding) and matching (pairing extracted claims to `matrix_eval.json`'s golden rows) are two independent LLM calls. A matcher-only change (model swap, matcher prompt edit) doesn't invalidate the already-extracted claims — re-running the full extraction pipeline just to refresh matches would burn Gemini quota and risk introducing unrelated extraction drift into what should be a narrow change.
* **Why `verify_matcher_gold` is a separate step from `rematch_fixture`:** `rematch_fixture` refreshes a fixture's matches against *real* extracted claims, but that alone says nothing about whether the new matcher is actually *accurate* — that's what the 15-pair hand-labeled gold set in `docs/evals/matcher_gold.json` checks. `rematch_fixture` deliberately clears `matcher_gold_pass_rate`/`matcher_gold_verified_at` when it updates `matcher_fingerprint`, rather than leaving a pass_rate measured under the *old* matcher in place — so `check_fixture_freshness` will correctly demand a fresh `verify_matcher_gold` run before trusting the fixture again.
* **Gold-set pass floor:** 0.9 (90%). If a real run comes in below that, do not commit the fixture update — the matcher itself needs fixing (model or prompt) first, not the freshness gate.
* **None of this touches CI:** the eval harness is fully offline in CI (see `docs/decisions.md`, "Revert live-matcher CI back to frozen-fixture design") — all three regen commands above are run locally by a developer, and only their *output* (the committed fixture JSON) is what CI reads.
* **Testing normalisation offline:** `eval/replay_stage1.py` replays Stage-1 matching on stored spans with `GROUNDING_NORMALIZE` off vs on, no LLM calls; needs Postgres up and `PRISM_DB_PORT` matching the Aspire port.

## 7. Match Map Adjudication (fuzzy pre-fill + human review)

* **Purpose:** `docs/evals/match_map.json` is the human-adjudicated record of which actual claim corresponds to each of the 37 golden rows in `matrix_eval.json` — `matrix_runner.py`'s coverage gate suppresses the headline refusal-rate percentage (and forces exit code 1) until every row is adjudicated. `eval/suggest_match_map.py` speeds up that review by pre-filling a fuzzy-match candidate per row; it never adjudicates anything itself.
* **Step 1 — generate suggestions:** `uv run python -m eval.suggest_match_map`. For each golden row, this fuzzy-matches (`rapidfuzz.fuzz.token_sort_ratio`, same library as `extraction/grounding.py` Stage 1) `claim_text_verbatim` against every actual claim in that *same paper's* fixture (`docs/evals/fixtures/*.json`), and writes the best candidate's fingerprint, score, and a ~120-char text snippet into that row's `suggested` field in `match_map.json` — or leaves `suggested: null` if nothing scores above 60. It prints a 37-line console summary (golden id, score, snippet or `NO CANDIDATE — likely not extracted`) — review this by eye, not the JSON.
* **Step 2 — hand-adjudicate:** for each row, based on the console output and your own judgment:
  * **Confirmed match:** copy `suggested.claim_fingerprint` into `claim_fingerprint`, and fill in `decided_by` (your name), `decided_on` (date), and `reason` (why you're confident this is the right claim).
  * **Genuine omission:** leave `claim_fingerprint` (and `persisted_claim_id`) `null`, and fill in `decided_by`/`decided_on`/`reason: "no claim extracted, confirmed"`.
  * A row only counts toward coverage once `claim_fingerprint` or `persisted_claim_id` is non-null — see `MatchMapRow.is_adjudicated` in `eval/match_map.py`.
* **Gotcha — a suggestion is not an adjudication, at any score.** `suggest_match_map.py` writes `suggested` only; it never touches `persisted_claim_id`, `claim_fingerprint`, `decided_by`, `decided_on`, or `reason`, and the coverage gate deliberately ignores `suggested` entirely. A high score (even 100.0) still requires a human to copy it over by hand — auto-accepting suggestions would silently reintroduce the exact omission-credit bug removed from `eval/scorer.py` (see `docs/decisions.md`), just one level up in the matching step instead of the scoring step.
* **Gotcha — matching is scoped per paper.** A golden row is only fuzzy-matched against claims from its own paper's fixture, never across papers, so a coincidentally similar claim in a different paper can't produce a false suggestion.
* **Re-run safety:** `suggest_match_map.py` can be re-run any time (e.g. after `dump_fixture` regenerates a fixture) — it only ever overwrites the `suggested` field, so already-adjudicated rows are untouched.

## 8. Mock Extraction Mode — Local Testing Only

* **Purpose:** Bypasses the real extraction pipeline (Qdrant embedding +
  all 3 LLM calls) to reproduce UI states and the SignalR tab-switch
  reconnect race cheaply, without burning Gemini quota or waiting minutes
  per paper.
* **Enable:** `Prism.AppHost/AppHost.cs` — `mockExtraction` variable (shared
  across `pythonWorker` and `apiservice`, currently `"false"` for local dev,
  hard-locked `"false"` on publish via `IsPublishMode`). Flip it manually to `"true"`,
  restart Aspire — this does NOT hot-reload; env vars are injected at
  orchestrator startup only.
* **`PRISM_MOCK_STAGE_DELAY_SEC`** (pythonWorker only) — adds an artificial
  delay between mock pipeline stages, giving you a window to trigger the
  reconnect race by switching browser tabs mid-"extracting"/"grounding".
* **Gotcha — cache-hit skips the delay entirely.** Re-uploading the SAME
  file (by ContentHash, not filename) after its first mock run hits
  `HandleCacheHitAsync`, which fires `DocumentProcessed` synchronously
  with no delay. Use a fresh file (or the cleanup button, below) for every
  race-repro attempt — a repeat upload will not reproduce the race.
* **Cleanup:** "Clean up mock data" button (sidebar, visible only when
  mock mode is enabled) deletes all `MOCK_MODE`-tagged rows across
  `ChatFiles`/`PaperClaims`/`DocumentExtractors`/`FileRecords`/orphaned
  `PrismDocuments`, in that FK-safe order. Does NOT touch Blob Storage —
  mock-uploaded PDFs still accumulate there (low cost, not automated;
  see Known Limitations in decisions.md for why — blob naming collision
  risk).
* **Safety:** double-gated — refuses if `ASPIRE_ENVIRONMENT=Production`,
  and the cleanup endpoint separately refuses on the same check. Both
  checks live server-side, not just UI visibility.
  
## Decommissioned state and relaunch

As of 2026-09-28 there is no deployed environment. All seven Container Apps were
stopped and cancellation of the Azure subscription was initiated on the same date.
See `docs/decisions.md`, "Live environment decommissioned — 2026-09-28".

**What is offline**
* The hosted demo URL and the apiservice URL — neither resolves.
* Google / Entra sign-in. The sign-in setup (Entra External ID, the Google
  identity provider, the app registrations) has to be re-created before any
  relaunch. Whether the Entra tenant itself survived the cancellation is
  unverified.
* Deployed data. Azure deletes resources and their data after its retention
  window, so the deployed Postgres, Blob Storage and Qdrant contents should be
  treated as gone, not as something to recover.

**What still works**
* The full local Aspire stack under F5 — unchanged.
* The fixture eval (`matrix_runner --source fixture`) and CI, which have always
  been offline and secretless.

**What is unavailable while offline**
* `eval-live.ps1` and every live-only check — anything that reads the deployed
  database, hits the deployed API, or inspects running Container Apps.
* Live eval runs against Azure Postgres. The last valid pair is recorded in
  `docs/decisions.md` (2026-09-23) and is the number README quotes.

### Cost-safe relaunch checklist

Work through this in order. Steps 1-2 exist because the shutdown was triggered
by always-on cost with no cap and no alert in front of it; do not skip them and
plan to come back.

1. **Land the safety prerequisites first — before any deploy.** None of these
   need Azure, so all of them can be built and tested against the local stack
   now. See `docs/archive/observability-and-cost-plan.md` for the full sequence.
   * A global daily extraction cap, so total spend has a ceiling that does not
     depend on per-user accounting being correct.
   * An inbound rate limiter on the upload, chat-stream and hub routes.
   * The `JoinChat` ownership check on the SignalR hub — today any connection
     can join any chat's broadcast group.
   * The honest-status fixes, so a failed run stops reporting itself as a
     completed one. Without these, a cost spike and a silent failure look
     identical from the outside.
2. **Create the budget before the first deploy, not after.** Scope it to the
   resource group, enable forecasted alerts as well as actual, and include a
   100% threshold. A budget created after the resources exist has already
   missed the first spike.
3. **New or reactivated subscription.** Confirm the cancellation state first,
   then provision into a fresh resource group.
4. **Deploy both tracks.** `aspire deploy` for the backend, then
   `Prism.Web/deploy.ps1` for the frontend — the procedures are unchanged, see
   `docs/archive/deployment-and-environment-architecture.md`.
   Do not restate them here.
5. **Trigger migrations once.** `RUN_MIGRATIONS_ON_STARTUP` is false in the
   deployed configuration by design; a fresh database is never migrated
   automatically. See "Fresh Postgres after a reset never gets migrated" below.
6. **Re-create the sign-in setup.** Entra External ID, the Google identity
   provider, and the app registrations, then update the redirect URIs and
   `CORS_ALLOWED_ORIGINS` to the new hostnames.
7. **Right-size before go-live.** Measure peak CPU and memory on the worker
   under a real paper, then set its size from that measurement rather than from
   the current 4.0 / 8Gi, which was chosen to stop an OOM kill and was never
   revisited. Pin the worker's maximum replicas — it is the one app container
   that is not pinned. Delete Redis unless caching has actually been
   implemented by then; it was provisioned and never used.
8. **Stop everything after each demo.** Stop all app containers and then verify
   each one reads `Stopped` in the portal or via `az containerapp show`.
   Stopping the UI alone leaves the expensive containers running.
9. **Never run `aspire deploy` or `deploy.ps1` against a stopped environment.**
   Both will start containers back up as a side effect of deploying, which is
   how a stopped environment quietly becomes a running one again.

## Common deployment failure modes (as observed on the last deployment)

> Historical: these commands target the Azure environment decommissioned on 2026-09-28 (see "Decommissioned state and relaunch"). None of these resources exist now; kept for a future relaunch.

### PrismSettings field rename crashes on boot
Two-step deploy required. See "Deploying a PR that changes PrismSettings fields" below.

### ImagePullFailure with MANIFEST_UNKNOWN
Docker Desktop DNS/proxy gets stuck between pushes. Symptoms:
- `docker push` returns success but `az acr repository show-tags` doesn't list the tag
- Container App logs show `MANIFEST_UNKNOWN` on repeated pull attempts

Fix: use `az acr build` instead of local Docker for the affected image.
```powershell
az acr build --registry <acr-name> --image "<repo>:<tag>" --file <Dockerfile> .
```
Slower (~2-3 min, builds in Azure) but bypasses local Docker entirely.

### Worker OOMKilled (exit code 137) under load
Symptoms: worker was Healthy, then Activating. `az containerapp logs show --type system` shows `exit code '137' and reason 'ProcessExited'`.

Cause: embedding model + PDF parsing + concurrent LLM calls exceed memory limit. Two concurrent papers is enough to OOM at 4Gi.

Immediate fix:
```powershell
az containerapp update -n prism-ai-pythonworker -g prism-rg --cpu 4.0 --memory 8Gi
```
ACA rule: memory = 2 × CPU exactly.

Root cause fix: reduce `AUDIT_CONCURRENCY` or prefetch, revisit paper-concurrent processing model.

### Revision Healthy but running old image
`az containerapp show --query "properties.template..."` shows *desired* config.
`az containerapp revision list --query "[?properties.active]"` shows *actual* running state.

Always verify with the second after any deploy. Never trust `properties.template`.
### Visual Studio Debugger File Lock Trap (2026-09-16)
**Symptom:** Code changes appear to have no effect even after a restart (dotnet run silently fails to replace the running binary).
**Cause:** A Visual Studio debugger left attached to a previous run holds a file lock on the built API DLL.
**Fix:** Fully detach/close the debugger (or kill dotnet.exe processes) before restarting.

### Aspire DCP Crash from Manual Docker Restart (2026-09-20)
**Symptom:** AppHost crashes repeatedly with Aspire.Hosting.Dcp.DcpExecutor throwing "Sequence contains more than one matching element", killing the orchestrator's resource watchers.
**Cause:** Directly running docker restart on an Aspire-managed container bypasses Aspire's lifecycle commands, causing a duplicate resource entry that crashes the DCP orchestrator. Confirmed root cause via log inspection, reproduced 3 times.
**Fix:** Never manually docker restart Aspire-managed containers. Always use Aspire's own dashboard or lifecycle commands.

### Postgres Connection Pool Exhaustion (2026-09-20)
**Symptom:** A background eval run or extraction task fails silently while appearing to hang ("process still running").
**Cause:** A Postgres connection pool exhaustion (observed occurring after the Aspire DCP crash mentioned above).
**Fix:** Check actual eval result files (sizes/content) rather than trusting process liveness. If a pool exhaustion occurs, verify connection leaks or restart the Postgres container properly via Aspire.

### Fresh Postgres after a reset never gets migrated (2026-09-22)
**Symptom:** After a production Postgres reset (new/empty database), the API comes up healthy but requests fail with missing-table/relation errors — the schema was never created.
**Cause:** `RUN_MIGRATIONS_ON_STARTUP=false` in production (set intentionally — see `docs/decisions.md`, "migrations gated behind RUN_MIGRATIONS_ON_STARTUP" — to avoid every replica racing to apply migrations on a normal restart). That gate also means a genuinely empty database is never migrated automatically; something has to flip it on for one startup.
**Fix (one-time, already used successfully this deploy cycle):**
```powershell
az containerapp update -n apiservice -g prism-rg --set-env-vars RUN_MIGRATIONS_ON_STARTUP=true
```
Then confirm migrations actually ran via the Aspire dashboard or container logs (look for EF Core's migration-applied log lines) before trusting the API against the new database.

Afterward you can optionally flip it back:
```powershell
az containerapp update -n apiservice -g prism-rg --set-env-vars RUN_MIGRATIONS_ON_STARTUP=false
```
EF Core migrations are idempotent on rerun, so leaving `RUN_MIGRATIONS_ON_STARTUP=true` is also safe — the tradeoff is just the every-replica-races-on-restart risk noted above, not data loss.
