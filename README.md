<h1 align="center">CampaignPilot AI</h1>
<p align="center"><strong>Decide where to spend the next marketing dollar and show the evidence behind it.</strong></p>

<p align="center">
  <img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?style=flat-square&amp;logo=sqlite&amp;logoColor=white">
  <img alt="Google Gemini" src="https://img.shields.io/badge/Gemini-4285F4?style=flat-square&amp;logo=googlegemini&amp;logoColor=white">
  <img alt="Groq" src="https://img.shields.io/badge/Groq-C2410C?style=flat-square">
  <img alt="PyAV" src="https://img.shields.io/badge/PyAV-0F766E?style=flat-square">
</p>

CampaignPilot AI turns a marketing brief into a budget allocation, a supporting rationale and a record of the evidence used. Language models interpret the request and inspect creative assets. Python calculates returns, enforces spending limits and checks the decision against historical records.

**500 scored requests across 30 client campaigns** · [Explore the results](#evaluation-and-performance) · [Run the public tests](#installation-and-usage)

## Table of contents

| Understand the project | Explore the engineering | Run and evaluate |
| --- | --- | --- |
| [Problem statement](#problem-statement) | [System architecture](#system-architecture) | [Evaluation and performance](#evaluation-and-performance) |
| [Key capabilities](#key-capabilities) | [How the AI agent works](#how-the-ai-agent-works) | [Repository structure](#repository-structure) |
| [HackerRank achievement](#hackerrank-achievement) | [Technology stack](#technology-stack) | [Installation and usage](#installation-and-usage) |
| [Author and acknowledgements](#author-and-acknowledgements) | [Engineering innovations](#engineering-innovations) | [Limitations and reproducibility](#limitations-and-reproducibility) |

## Problem statement

An ad can generate the most orders and still be a poor use of the remaining budget. Returns may be unsettled, the creative may lack clearance in a target market, or a proposed test may finish after the decision deadline.

CampaignPilot asks **which eligible placement offers the best supported outcome given what was known on the decision date?** If no placement qualifies, the agent can leave funds unspent.

## Key capabilities

| Capability | Decision supported |
| --- | --- |
| Historical evidence retrieval | Select the applicable report revision at the request cutoff and cite source identifiers. |
| Multimodal creative analysis | Compare copy, images and timestamped video frames against placement rules and actual playback windows. |
| Budget optimization | Rank eligible options by the client objective while enforcing local caps, shared limits and indivisible bookings. |
| A/B experiment evaluation | Check assignment, control and treatment differences, setup fees, sample capacity and readout timing. |
| Independent validation | Recompute metrics, reconcile remaining funds and flag unsupported claims for review. |

## System architecture

```mermaid
flowchart TD
    Q[Marketing request] --> E[Read-only evidence retrieval]
    D[(SQLite and briefs)] --> E
    E --> L[LLM interpretation and evidence selection]
    M[Images and videos] --> V[PyAV frames and visual observations]
    V --> L
    E --> P[Python eligibility and metric checks]
    L --> P
    P --> O[Budget optimizer]
    O --> R[Recommendation and cited evidence]
    L --> R
    R --> A[Independent evaluator]
    E --> A
    A --> F[Decision record and review verdict]
```

The evaluator reads the underlying evidence separately from the recommendation. This lets it check a financial claim even when the model's explanation sounds plausible.

## How the AI agent works

1. **Scope the request.** [Retrieval](code/campaignpilot/store.py) isolates eligible markets, audiences, channels and report versions as of the cutoff.
2. **Interpret the brief.** [Reasoning](code/campaignpilot/reasoning.py) identifies constraints, evidence requirements and creative questions through structured model responses.
3. **Check the creative.** [Vision](code/campaignpilot/vision.py) and [authorization](code/campaignpilot/authorization.py) connect observed content to the asset, placement and served interval.
4. **Allocate and explain.** The [planner](code/campaignpilot/planner.py) computes unit costs, net contribution, secondary rates and whole-outcome projections. The [optimizer](code/campaignpilot/optimizer.py) selects feasible spending. The [experiment module](code/campaignpilot/experiments.py) checks proposed tests against remaining funds and time.
5. **Verify the result.** The [CSV writer](code/campaignpilot/export.py) rereads the output. The [evaluator](code/finalize.py) checks decisions against source records, and a separate [offline audit](code/offline_audit/run.py) examines the completed run.

> **Why pending evidence matters**  
> A pending count stays distinct from a confirmed zero. When a request explicitly permits a fixed-cohort safety bound, the agent can test whether every unresolved outcome going against the campaign would still satisfy the limit. The historical count stays pending.

## Technology stack

| Layer | Technology |
| --- | --- |
| Runtime and testing | CPython 3.14.6 on Windows, standard-library `unittest` |
| Evidence and arithmetic | SQLite, Python fractions and decimal arithmetic |
| Model integration | Gemini and Groq adapters using HTTPX 0.28.1 |
| Media processing | PyAV 19.1.0 for decoding and frame timestamps |

## Engineering innovations

- **Token-aware batching.** [Fast mode](code/fast.py) groups up to four compatible requests for routing and two for planning. It checks the estimated token budget before sending and validates each response against its own evidence.
- **Reusable visual observations.** Asset hashes and timestamps connect reviewed observations to the underlying media, reducing repeated frame analysis.
- **Resumable execution.** [Recovery](code/campaignpilot/recovery.py) preserves completed decisions across interruptions. Per-model pacing and bounded retries handle temporary provider limits.

## Evaluation and performance

| Historical measurement | Result |
| --- | ---: |
| Scored requests processed | 500 |
| Client campaigns | 30 |
| Sample allocations and remaining balances matching the supplied examples | 37/37 |
| Historical regression tests with private inputs | 136/136 passed |
| Public standalone tests | 109 passed |
| Tests skipped without private inputs | 27 |

### Final independent offline audit

| PASS | REVIEW | Confirmed FAIL |
| ---: | ---: | ---: |
| 39 | 461 | 0 |

**REVIEW means uncertainty remains.** Creative interpretation, evidence coverage and causal attribution can require human judgment. The audit found no confirmed failures under its checks. Sample agreement and local checks do not establish prediction accuracy on hidden cases or guarantee campaign outcomes.

## Repository structure

```text
code/
├── main.py              CLI and workflow orchestration
├── campaignpilot/       Evidence, providers, media, planning and validation
├── fast.py              Batched inference and token budgeting
├── finalize.py          Evaluation, usage reports and packaging
├── offline_audit/       Independent audit and historical release tools
├── remediate.py         Evidence rechecks and private replay
├── tests/               Standalone and private-input regression tests
└── requirements.txt     Pinned direct dependencies
```

## Installation and usage

### Public quick start

No dataset, API key or live inference is required for the public tests. Install Python 3.14 with the Windows Python launcher, then run these commands in PowerShell from the repository root. The [requirements file](code/requirements.txt) pins both external dependencies. SQLite and unittest ship with Python.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r code/requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B code/main.py --help
.\.venv\Scripts\python.exe -B -m unittest discover -s code/tests -t code -v
```

The standalone suite covers financial arithmetic, allocation, provider errors, structured responses, pacing, batch isolation and interruption recovery. Skipped integration checks require the [private inputs](#limitations-and-reproducibility).

### Offline samples

With authorized inputs and both observation ledgers available, run the sample stages in order. The first four commands create the intermediate reports used for review selection. The final command compares allocations and remaining balances with the supplied sample answers.

```powershell
.\.venv\Scripts\python.exe -B code/sample_run.py
.\.venv\Scripts\python.exe -B code/sample_eval.py
.\.venv\Scripts\python.exe -B code/phase4.py
.\.venv\Scripts\python.exe -B code/sample_eval.py --phase4
.\.venv\Scripts\python.exe -B code/main.py samples
.\.venv\Scripts\python.exe -B code/audit_phase5.py
```

### Optional live execution

Live execution can send campaign evidence and creative frames to the selected provider and incur charges. Use it only with permission and confirmed project quotas. Inject credentials through your shell or secret manager. `CP_API_KEY` has precedence over `GEMINI_API_KEY` or `GROQ_API_KEY`. The application reads environment variables directly.

Select an available provider and model configuration with `CP_PROVIDER`, `CP_REASONING_MODEL`, `CP_LIGHT_MODEL` and `CP_VISION_MODEL`. Set `CP_LIGHT_RPM`, `CP_LIGHT_TPM` and `CP_LIGHT_RPD` to applicable project limits. The historical fast path expects `gemini-3.5-flash-lite`. Model availability and provider terms may change.

```powershell
$env:CP_PROVIDER = "gemini"
# Optional live provider check
.\.venv\Scripts\python.exe -B code/main.py smoke
# First 30 scored requests, with private data and ledgers
.\.venv\Scripts\python.exe -B code/main.py pilot --lite-first
# Explicit full execution and local packaging
.\.venv\Scripts\python.exe -B code/main.py full --execute-full --fast
```

For an existing private run, inspect recoverable progress offline with `.\.venv\Scripts\python.exe -B code/main.py full --fast --recover-only`. Run `.\.venv\Scripts\python.exe -B code/finalize.py` against a completed private run to rebuild local evaluation and usage reports. Keep generated ZIPs, journals and traces private. The release helper under `code/offline_audit/` is specific to the archived competition workflow.

## Limitations and reproducibility

**Private challenge inputs are not distributed.** The observation ledgers, inspection notes and regression matrix are project-specific and must be supplied separately from the challenge materials.

| Local path | Needed for |
| --- | --- |
| `dataset/marketing_requests.csv`, `dataset/output.csv` | Scored requests and the blank output template |
| `dataset/sample_marketing_requests.csv`, `dataset/sample_output.csv` | Sample exercise and separate answer comparison |
| `dataset/{ads,case_scopes,delivery_report,outcome_reports,secondary_reports,ad_limits,ab_tests,video_segment_metrics}.sqlite` | Eight evidence databases in the original layout |
| `dataset/campaign_briefs/`, `dataset/media/` | Briefs and original local creatives |
| `code/visual_review.json`, `code/placement_observations.json` | Private hash-indexed reviewed observations for creative analysis, placement decisions and checkpoint identity |
| `code/tests/private_cases.json` | Private regression matrix with input selectors and expected checks for 16 tests in [test_remediation.py](code/tests/test_remediation.py) |
| `code/offline_audit/inspection.txt` | Separate human inspection notes for the historical independent audit |

Use the original directory layout for all workflows. The agent accepts `CP_DATASET` for alternate paths, but the historical audit assumes a local `dataset/`. Do not substitute empty ledgers or invented evidence. The private tests are parameterized so scored identifiers and expected allocations stay outside the public source tree.

- The request vocabulary, business rules and creative templates are tailored to this challenge. New definitions, placement conditions and media require validation.
- Reproducing the exact historical CSV requires the private scored traces in `evaluation/traces/`, the matching implementation, original evidence and observation ledgers. The replay entry point is `.\.venv\Scripts\python.exe -B code/remediate.py --replay` in a clean extraction of the private release. Fresh inference can produce different results.
- Repeating the historical independent audit requires the matching private `code.zip`, `output.csv`, `phase5/full/`, usage journal and inspection notes. Baseline comparisons also require the archived snapshot and its hash manifest. These files are deliberately excluded.
- The source retains domain-specific parsing rules and authored creative templates. No right to redistribute challenge materials is implied. Check applicable permissions before sharing additional files.

## HackerRank achievement

**Rank 2,084 out of 4,459 participants** in HackerRank Orchestrate, December 2026, for *Are the Campaigns Working?* The participant-reported leaderboard position is separate from the local audit.

## Author and acknowledgements

**Karthik Nunna** built CampaignPilot AI.

HackerRank provided the problem, starter repository and challenge inputs through [HackerRank Orchestrate December 2026](https://github.com/interviewstreet/hackerrank-orchestrate-december26). Access is subject to challenge permissions. This repository excludes private inputs, predictions, submission archives and execution traces.
