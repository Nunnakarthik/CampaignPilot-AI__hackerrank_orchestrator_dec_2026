# Reproduction

Start with the [public setup](../README.md#quick-start). Run all commands from the repository root. The standalone tests and synthetic demo run without challenge inputs or credentials. The Gemini smoke check can run without the dataset but requires a live credential.

## Private inputs

**Private challenge inputs are not distributed.** The observation ledgers, inspection notes and regression matrix are project-specific and must be supplied separately from the challenge materials.

| Local path | Needed for |
| --- | --- |
| `dataset/marketing_requests.csv`, `dataset/output.csv` | Scored requests and the blank output template |
| `dataset/sample_marketing_requests.csv`, `dataset/sample_output.csv` | Sample exercise and separate answer comparison |
| `dataset/{ads,case_scopes,delivery_report,outcome_reports,secondary_reports,ad_limits,ab_tests,video_segment_metrics}.sqlite` | Eight evidence databases in the original layout |
| `dataset/campaign_briefs/`, `dataset/media/` | Briefs and original local creatives |
| `code/visual_review.json`, `code/placement_observations.json` | Private hash-indexed reviewed observations for creative analysis, placement decisions and checkpoint identity |
| `code/tests/private_cases.json` | Private regression matrix with input selectors and expected checks for 16 tests in [test_remediation.py](../code/tests/test_remediation.py) |
| `code/offline_audit/inspection.txt` | Separate human inspection notes for the historical independent audit |

Use the original directory layout for all workflows. The agent accepts `CP_DATASET` for alternate paths, but the historical audit assumes a local `dataset/`. Do not substitute empty ledgers or invented evidence. The private tests are parameterized so scored identifiers and expected allocations stay outside the public source tree.

- The request vocabulary, business rules and creative templates are tailored to this challenge. New definitions, placement conditions and media require validation.
- Reproducing the exact historical CSV requires the private scored traces in `evaluation/traces/`, the matching implementation, original evidence and observation ledgers. The replay entry point is `.\.venv\Scripts\python.exe -B code/remediate.py --replay` in a clean extraction of the private release. Fresh inference can produce different results.
- Repeating the historical independent audit requires the matching private `code.zip`, `output.csv`, `phase5/full/`, usage journal and inspection notes. Baseline comparisons also require the archived snapshot and its hash manifest. These files are deliberately excluded.
- The source retains domain-specific parsing rules and authored creative templates. No right to redistribute challenge materials is implied. Check applicable permissions before sharing additional files.

## Offline samples

With authorized inputs and both observation ledgers available, run the sample stages in order. The first four commands create the intermediate reports used for review selection. The final command compares allocations and remaining balances with the supplied sample answers.

```powershell
.\.venv\Scripts\python.exe -B code/sample_run.py
.\.venv\Scripts\python.exe -B code/sample_eval.py
.\.venv\Scripts\python.exe -B code/phase4.py
.\.venv\Scripts\python.exe -B code/sample_eval.py --phase4
.\.venv\Scripts\python.exe -B code/main.py samples
.\.venv\Scripts\python.exe -B code/audit_phase5.py
```

## Optional live execution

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

[Provider settings](configuration.md) | [Understanding the results](evaluation.md)
