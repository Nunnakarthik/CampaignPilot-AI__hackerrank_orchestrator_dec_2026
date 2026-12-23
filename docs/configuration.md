# Configuration

The [offline demo](../examples/offline_demo.py) needs no configuration. The agent reads the process environment through [Settings.from_env](../code/campaignpilot/config.py). It does not load dotenv files. The tracked [.env.example](../.env.example) documents names and blank credential fields.

For live runs, inject credentials with a secret manager or the current shell. Never paste a real key into the example, a tracked script, a command in shell history or a CI log. Keep local .env files ignored. Use PowerShell to set non-secret options for the current session.

```powershell
$env:CP_PROVIDER = "gemini"
$env:CP_TIMEOUT = "60"
$env:CP_RETRIES = "2"
```

| Variable | Behavior |
| --- | --- |
| `CP_PROVIDER` | Defaults to `groq`. Select `gemini` for the fast path. |
| `CP_API_KEY` | A nonblank value overrides the selected provider key. Clear it when switching providers. |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Provider-specific fallback credentials |
| `CP_DATASET` | Defaults to the dataset folder beside code. Historical audit scripts expect the original layout. |
| `CP_REASONING_MODEL`, `CP_LIGHT_MODEL`, `CP_VISION_MODEL` | Override model IDs. Verify availability with the chosen provider. |
| `CP_TIMEOUT`, `CP_RETRIES` | Positive timeout in seconds and nonnegative retry limit. Defaults are 60 seconds for Gemini, 30 for Groq and two retries. |
| `CP_LIGHT_RPM`, `CP_LIGHT_TPM`, `CP_LIGHT_RPD` | Per-minute request and token targets and daily request limit. Use limits appropriate to the project. |

The fast path requires `gemini-3.5-flash-lite` for lightweight inference. Model availability and billing can change. Live workflows may transmit campaign evidence and media frames. Check authorization, quotas and pricing before starting.

[Private execution commands](reproduction.md#optional-live-execution)
