# Evaluation and performance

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

## Interpreting the checks

| Check | What it establishes | What remains open |
| --- | --- | --- |
| [Public tests](../code/tests/) | Behavior of individual components using synthetic inputs and mocked transports | Live provider quality and private integration coverage |
| [Sample comparison](../code/audit_phase5.py) | Agreement on placement amounts and remaining balances | Quality of creative recommendations and explanations |
| [Run evaluator](../code/finalize.py) | Per-case schema, evidence and financial checks | Issues requiring semantic review |
| [Independent audit](../code/offline_audit/run.py) | A separate implementation checked the archived run against source records | Hidden scoring and real-world marketing outcomes |

The public test command discovers the private tests too. Read the skip count separately from the pass count. A skipped check provides no evidence of correctness. The independent audit results describe the historical private run and cannot be regenerated from the public files alone.

[Reproduction requirements](reproduction.md)
