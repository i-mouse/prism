<h1 align="center">Prism</h1>

<p align="center">Checks whether a research paper's claims are backed by the paper's own evidence.</p>

<p align="center">
  <a href="https://github.com/i-mouse/prism/actions/workflows/eval.yml"><img alt="Eval Harness" src="https://github.com/i-mouse/prism/actions/workflows/eval.yml/badge.svg"></a>
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue">
  <img alt=".NET 10" src="https://img.shields.io/badge/.NET-10-512BD4?logo=dotnet&logoColor=white">
  <img alt="Python 3.13" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="Gemini 3.6 Flash" src="https://img.shields.io/badge/Gemini-3.6_Flash-8E75B2?logo=googlegemini&logoColor=white">
  <img alt="LangGraph" src="https://img.shields.io/badge/LangGraph-1.0-1C3C3C?logo=langchain&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black">
</p>

**Status:** works end to end; accuracy is below the bar I set before testing. Runs locally. Solo portfolio project.

![Prism demo: clicking a claim opens its evidence](docs/images/prism-demo.gif)

**Demo (1:18):**  https://www.youtube.com/watch?v=QP4G25FOCkI

![Prism pipeline: what runs today at each stage, and the approaches tested and rejected there](docs/diagrams/prism_hero.drawio.svg)

*Each stage shows what runs today and what was tried before it. Click the image to zoom.*

**Highlights**
- Evaluation harness: 168 hand-checked claims across 16 papers, pass/fail written before every test since October 2026, a CI gate and a prompt-leak check.
- I caught my own scorer inflating results (79% reported vs 36% actual) and fixed it.
- A one-call Gemini 4 baseline caught 9 vs Prism's 8 bad claims but wrongly rejected 17 vs 4 good ones, so the multi-stage pipeline stayed.

## Why Prism

Papers sometimes claim more than their data shows. [Elicit](https://elicit.com), [Consensus](https://consensus.app) and [Scite](https://scite.ai) find and summarize papers; benchmarks like [SciClaimEval](https://arxiv.org/abs/2602.07621) judge a claim only when the evidence is handed over. Prism does the reviewer's job on one whole paper: find the claims, find the evidence, judge each one, and measure both bad claims caught and good claims wrongly rejected.

## How it works

1. **Extract:** Gemini 3.6 Flash pulls the claims from the full text.
2. **Audit:** each claim is judged against the whole paper (supported, partly supported or not supported), with quotes. The paper is cached once, which cut audit cost per claim by 66%.
3. **Ground:** every quote is checked against the paper (fuzzy match, then an LLM judge). It can mark a claim "not found in the paper"; it never upgrades a verdict.
4. **Show:** results go to PostgreSQL and Qdrant; the UI shows the verdict table and a chat scoped to that paper.

![Prism Claim-Support Matrix: each claim from the Reflexion paper with its verdict and a link to its evidence](docs/diagrams/prism-matrix.png)

*Real output on one test paper (Reflexion). Not every verdict is right; see the results below.*

An Azure version (Container Apps, PostgreSQL Flexible Server, Key Vault, Managed Identity, Application Insights) ran once, then was shut down after I traced the spend to always-on containers.

## Evaluation and results

Tested on 12 hand-labelled papers (31 bad claims, 88 good). Since October 2026, every test has pass/fail marks and a spend cap committed before the run; a failed mark rejects the change.

| Bad claims | Pulled out by the extractor | Caught by the auditor | Good claims wrongly rejected |
|---|---|---|---|
| 31 | 18 | 8 | 4 of 88 |

- **Bar set before testing:** at least 22 of 31 caught with at most 8 of 88 wrongly rejected. **Not met.**
- **Why:** both stages lose claims. A perfect auditor would top out at 18 of 31, a perfect extractor at 21. Every auditor change tried since (more thinking, a newer model, table checks) failed its marks and stays off.

## Run it

**A. Re-run the CI check offline** (3-paper quick set; no API key, no cost; needs `uv` and Python 3.13):

```powershell
cd Prism.PythonService
$env:PRISM_DB_HOST="localhost"; $env:PRISM_DB_DATABASENAME="test"
$env:PRISM_DB_USERNAME="test"; $env:PRISM_DB_PASSWORD="test"
$env:ConnectionStrings__messaging="amqp://test:test@localhost:5672/"
$env:ConnectionStrings__blobs="DefaultEndpointsProtocol=http;AccountName=test;AccountKey=test;BlobEndpoint=http://localhost:9000;"
$env:AI_API_KEY="dummy"; $env:GROQ_API_KEY="dummy"
uv run python -m eval.matrix_runner --source fixture
```

Expected output: bad claims caught **5 of 16** (shown as "Refusal-family rate"), good claims confirmed **11 of 21** ("Positive hits"), good claims wrongly flagged **1 of 21** ("False rejection rate"). This is the CI regression check; the results table above comes from the 12-paper test set, which needs paid API calls.

**B. Run the full app** (needs .NET 10 SDK, Docker Desktop, `uv`, Node.js 20+, a Gemini API key and a Groq API key; each paper makes paid Gemini calls):

```powershell
cd Prism.AppHost
dotnet user-secrets set "Parameters:GoogleApiKey" "your_key"
dotnet user-secrets set "Parameters:GroqApiKey"   "your_key"
dotnet user-secrets set "Parameters:rabbitmquser" "admin"
dotnet user-secrets set "Parameters:rabbitmqpass" "any-strong-string"
dotnet user-secrets set "Parameters:QdrantApiKey" "any-strong-string"
cd ..
dotnet run --project Prism.AppHost
```

The web UI is at `http://localhost:7000`. Setup issues: [docs/RUNBOOK.md](docs/RUNBOOK.md).

## Code and docs

| Path | What it is |
|---|---|
| [`Prism.PythonService/eval/`](Prism.PythonService/eval/) | Scorer, test runner and prompt-leak check |
| [`Prism.PythonService/extraction/grounding.py`](Prism.PythonService/extraction/grounding.py) | Quote checking |
| [`.github/workflows/eval.yml`](.github/workflows/eval.yml) | The CI gate |
| [`docs/decisions.md`](docs/decisions.md) | Full lab log (long): every decision and test with its marks |
| [`docs/`](docs/) | Label rubric, test papers and licences, runbook, archived write-ups |

## What I'd do next

- Read tables and figures from page images; standard PDF table tools read only 5 of 8 test tables correctly.
- Build a fresh, never-seen test set before quoting any release number.

**AI use:** I used AI assistants (Claude, Claude Code, Gemini, ChatGPT) to write code and docs, and as blind second checkers on labels. I made every design decision, test rule and final label call.

## License

MIT. See [LICENSE](LICENSE).
