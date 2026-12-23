<h1 align="center">CampaignPilot AI</h1>
<p align="center"><strong>Decide where to spend the next marketing dollar and show the evidence behind it.</strong></p>

<p align="center">
  <img alt="Python 3.14" src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/SQLite-003B57?style=flat-square&amp;logo=sqlite&amp;logoColor=white">
  <img alt="Google Gemini" src="https://img.shields.io/badge/Gemini-4285F4?style=flat-square&amp;logo=googlegemini&amp;logoColor=white">
  <img alt="Groq" src="https://img.shields.io/badge/Groq-C2410C?style=flat-square">
  <img alt="PyAV" src="https://img.shields.io/badge/PyAV-0F766E?style=flat-square">
</p>

CampaignPilot AI turns campaign evidence into a spending decision. A language model interprets the brief and inspects creative assets. Python decides which placements qualify, computes the allocation and checks whether the evidence supports it.

<p align="center"><a href="#quick-start">Run the demo</a> &middot; <a href="docs/architecture.md">Architecture</a> &middot; <a href="docs/evaluation.md">Evaluation</a> &middot; <a href="docs/configuration.md">Configuration</a> &middot; <a href="docs/reproduction.md">Reproduction</a></p>

## A budget decision you can run locally

A fictional bike shop has **$120** to promote a workshop. Which fixed-price bookings maximize projected signups while keeping cancellations at or below 5% and respecting a shared $90 cap on search and newsletter spending?

![Synthetic allocation of $60 to search, $40 to community and $20 unspent](assets/workshop.svg)

The [offline demo](examples/offline_demo.py) projects **19 signups**. Display has the largest individual forecast, but its 9% cancellation rate disqualifies it. Search and newsletter together would cost $110, within the overall budget but above their shared cap. The demo submits that combination separately and verifies that the validator rejects it.

## Quick start

No dataset, API key or live inference is required for the public tests. Install Python 3.14 with the Windows Python launcher, then run these commands in PowerShell from the repository root. The [requirements file](requirements.txt) pins both external dependencies. SQLite and unittest ship with Python.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B examples/offline_demo.py
.\.venv\Scripts\python.exe -B -m unittest discover -s code/tests -t code -v
```

The demo uses synthetic inputs and the existing [optimizer](code/campaignpilot/optimizer.py) and [validator](code/campaignpilot/validation.py). It exercises the financial decision path without calling a model. Use `python -B code/main.py --help` inside the virtual environment to explore the full CLI.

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

| Engineering challenge | Implementation |
| --- | --- |
| Evidence changes over time | Read-only SQLite queries select applicable revisions at the decision cutoff and preserve source IDs. |
| Creative clearance depends on what aired | PyAV decodes frames at their timestamps. The agent checks reviewed observations against the served interval. |
| Spending decisions must reconcile | Integer cents and exact ratios support booking constraints, safety limits and unspent balances. |
| A/B tests can be misleading | The evaluator checks assignment, treatment differences, control choice, cost and readout timing. |
| Model calls are limited | Gemini and Groq adapters support per-model pacing. Gemini fast mode batches compatible requests with separate validation and checkpoints. |

## Evaluation

| Evidence | Result |
| --- | --- |
| Historical execution | 500 scored requests across 30 client campaigns |
| Sample allocations and balances | 37/37 matched |
| Historical regression suite | 136/136 passed with private inputs |
| Public test suite | 109 passed, 27 private-input tests skipped |
| Final independent offline audit | 39 PASS, 461 REVIEW, 0 confirmed FAIL |

**REVIEW indicates unresolved questions.** The audit checks known constraints and evidence. It cannot establish hidden prediction accuracy or prove that a campaign caused a business outcome. See [evaluation methodology](docs/evaluation.md).

## Repository guide

| Path | Purpose |
| --- | --- |
| [Agent](code/campaignpilot/) and [CLI](code/main.py) | Retrieval, multimodal reasoning, allocation and recovery |
| [Evaluation](code/finalize.py) and [offline audit](code/offline_audit/) | Independent checks and reporting |
| [Examples](examples/) and [tests](code/tests/) | Synthetic demonstration and regression coverage |
| [Documentation](docs/) | Architecture, configuration, evidence requirements and limitations |

Private challenge data, observation ledgers, predictions, logs and traces are excluded. The [reproduction guide](docs/reproduction.md) lists the separate inputs required for historical workflows.

## HackerRank Achievement

**HackerRank Orchestrate — December 2026**

- Final Rank: **2,084 / 4,459 participants**
- Overall Standing: **Top 46.74%**
- Challenge: Are the Campaigns Working?

<p align="center">
  <img src="assets/hackerrank-certificate.webp"
       alt="Karthik Nunna - HackerRank Orchestrate Certificate"
       width="750">
</p>

## Author and acknowledgements

**Karthik Nunna** developed CampaignPilot AI with AI assistance for implementation, testing, review and documentation.

HackerRank supplied the challenge and starter materials through the [original December 2026 repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26). Access and redistribution are subject to the applicable permissions.
