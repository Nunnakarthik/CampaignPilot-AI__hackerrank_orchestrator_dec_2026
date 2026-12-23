# CampaignPilot AI

**HackerRank Orchestrate ? December 2026**  
*Are the Campaigns Working?* ? **Rank 2,084 of 4,459 participants** (participant-reported)

CampaignPilot AI answers a marketing team's budget question using the evidence available on the decision date. It checks which placements are eligible, what qualified outcomes cost, whether a safety threshold holds, and how much of the remaining budget can be justified. A recommendation can leave funds unspent.

This repository contains the Python implementation, evaluation tools and tests. The challenge data, private creative observations, scored predictions and execution history are excluded. You can run the self-contained tests without a dataset, credentials or an API connection.

## How a decision is made

| Stage | Responsibility | Implementation |
| --- | --- | --- |
| Retrieve | Open SQLite evidence read-only, isolate the request scope and select applicable versions at the historical cutoff | [store](code/campaignpilot/store.py), [evidence](code/campaignpilot/evidence.py) |
| Interpret | Identify required evidence, approval terms and experiment constraints using structured model responses and local rules | [reasoning](code/campaignpilot/reasoning.py), [intent](code/campaignpilot/intent.py) |
| Inspect | Decode timestamped frames with PyAV, match asset hashes and check the portion of a video actually served | [media](code/campaignpilot/media.py), [vision](code/campaignpilot/vision.py), [authorization](code/campaignpilot/authorization.py) |
| Allocate | Compute unit costs, net contribution, secondary rates and whole-outcome projections. Enforce local caps, shared limits and indivisible bookings | [metrics](code/campaignpilot/metrics.py), [planner](code/campaignpilot/planner.py), [optimizer](code/campaignpilot/optimizer.py) |
| Explain | Connect recommendations to source records and design comparisons with a control, treatment, cost and readout window | [resolution](code/campaignpilot/resolution.py), [experiments](code/campaignpilot/experiments.py) |
| Verify | Validate the CSV after writing, recompute metrics and flag unresolved claims for review | [export](code/campaignpilot/export.py), [evaluator](code/finalize.py), [independent audit](code/offline_audit/run.py) |

The agent distinguishes pending evidence from a confirmed zero. For example, if a request explicitly allows a fixed-cohort safety bound, the allocator can test the worst permitted outcome while the historical metric remains pending. The language model proposes interpretations and creative changes. Python controls the financial arithmetic and eligibility checks.

Gemini and Groq adapters use HTTPX. Per-model pacing, bounded retries, checkpoint recovery and per-case validation support interrupted runs. Fast mode batches compatible requests while preserving separate evidence and validation for each decision.

## Quick start

Tested on Windows with **CPython 3.14.6**, **av 19.1.0** and **httpx 0.28.1**. The [requirements file](code/requirements.txt) pins the two direct dependencies. SQLite and unittest come with Python. Run these PowerShell commands from the repository root.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r code/requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B code/main.py --help
.\.venv\Scripts\python.exe -B -m unittest discover -s code/tests -t code -v
```

With public files alone, 109 tests run and 27 private-input tests skip. The self-contained tests cover arithmetic, allocation, provider error handling, response validation, pacing, batch isolation, persistence and interruption recovery. A skip means the associated integration check did not run.

## Private inputs and reproducibility

Obtain authorized inputs separately through the [original HackerRank Orchestrate December 2026 repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26). Access may depend on challenge permissions. The original authors supplied the challenge, starter materials and data. The observation ledgers and regression fixtures below are project-specific and are not supplied by that link.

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

For an existing private run, inspect recoverable progress offline with `python -B code/main.py full --fast --recover-only`. Run `python -B code/finalize.py` against a completed private run to rebuild local evaluation and usage reports. Keep generated ZIPs, journals and traces private. The release helper under `code/offline_audit/` is specific to the archived competition workflow.

## Results and interpretation

These are local checks from the December project. The leaderboard rank above is separate from the local verdicts.

| Measurement | Result |
| --- | ---: |
| Automated tests with all private fixtures | 136 passed |
| Sample allocations and unallocated balances | 37 / 37 matched |
| Scored requests processed | 500 / 500 |
| Initial independent audit | 39 PASS ? 341 REVIEW ? 120 FAIL |
| Final independent audit | 39 PASS ? 461 REVIEW ? 0 FAIL |
| Packaged evaluator | 28 VALIDATED ? 472 REVIEW |
| Visual judgments | 916 supported ? 124 conflicts across 113 cases |

The correction pass revised 120 decisions, including 80 allocation changes. The 120 previous failures moved to REVIEW. The independent audit found no remaining confirmed violations under its checks. REVIEW preserves uncertainty about evidence, attribution and creative interpretation. These checks cannot establish hidden-test accuracy or causal marketing impact.

Across full-mode resumes, the journal recorded 677 API attempts and 1,667,531 reported tokens. Thirty-five attempts lacked metering. Historical billing was unverified. The offline correction pass made zero model calls.

## Limitations

- The request vocabulary, business rules and creative templates are tailored to this challenge. New definitions, placement conditions and media require validation.
- Reproducing the exact historical CSV requires the private scored traces in `evaluation/traces/`, the matching implementation, original evidence and observation ledgers. The replay entry point is `python -B code/remediate.py --replay` in a clean extraction of the private release. Fresh inference can produce different results.
- Repeating the historical independent audit requires the matching private `code.zip`, `output.csv`, `phase5/full/`, usage journal and inspection notes. Baseline comparisons also require the archived snapshot and its hash manifest. These files are deliberately excluded.
- The source retains domain-specific parsing rules and authored creative templates. No right to redistribute challenge materials is implied. Check applicable permissions before sharing additional files.
#   C a m p a i g n P i l o t - A I _ _ h a c k e r r a n k _ o r c h e s t r a t o r _ d e c _ 2 0 2 6  
 