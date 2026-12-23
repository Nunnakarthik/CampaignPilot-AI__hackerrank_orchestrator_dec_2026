# System architecture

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

1. **Scope the request.** [Retrieval](../code/campaignpilot/store.py) isolates eligible markets, audiences, channels and report versions as of the cutoff.
2. **Interpret the brief.** [Reasoning](../code/campaignpilot/reasoning.py) identifies constraints, evidence requirements and creative questions through structured model responses.
3. **Check the creative.** [Vision](../code/campaignpilot/vision.py) and [authorization](../code/campaignpilot/authorization.py) connect observed content to the asset, placement and served interval.
4. **Allocate and explain.** The [planner](../code/campaignpilot/planner.py) computes unit costs, net contribution, secondary rates and whole-outcome projections. The [optimizer](../code/campaignpilot/optimizer.py) selects feasible spending. The [experiment module](../code/campaignpilot/experiments.py) checks proposed tests against remaining funds and time.
5. **Verify the result.** The [CSV writer](../code/campaignpilot/export.py) rereads the output. The [evaluator](../code/finalize.py) checks decisions against source records, and a separate [offline audit](../code/offline_audit/run.py) examines the completed run.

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

- **Token-aware batching.** [Fast mode](../code/fast.py) groups up to four compatible requests for routing and two for planning. It checks the estimated token budget before sending and validates each response against its own evidence.
- **Reusable visual observations.** Asset hashes and timestamps connect reviewed observations to the underlying media, reducing repeated frame analysis.
- **Resumable execution.** [Recovery](../code/campaignpilot/recovery.py) preserves completed decisions across interruptions. Per-model pacing and bounded retries handle temporary provider limits.

## What the offline demo exercises

The [workshop demo](../examples/offline_demo.py) enters the pipeline at the allocation step. It builds an in-memory Evidence object and passes four indivisible offers to the optimizer. A per-placement cancellation limit removes an unsafe option. A shared cap then makes two otherwise affordable bookings incompatible.

The validator separately checks the typed plan, eligible placements, cent precision, budget reconciliation and spending caps. It does not prove optimality or evaluate creative intent. The example deliberately submits a second plan that reconciles to the same budget but exceeds one cap.

[Return to the project](../README.md)
