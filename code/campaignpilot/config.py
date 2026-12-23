import math
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    dataset: Path = Path(__file__).resolve().parents[2] / "dataset"
    provider: str = ""
    model: str = ""
    retries: int = 2
    timeout: float = 30
    api_key: str | None = field(default=None, repr=False)

    light_model: str = "openai/gpt-oss-20b"
    vision_model: str = "qwen/qwen3.8-27b"
    audio_model: str = "whisper-large-v3-turbo"

    def __post_init__(self):
        if self.retries < 0 or not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("Invalid retry count or timeout")

    @classmethod
    def from_env(cls):
        provider = os.getenv("CP_PROVIDER","groq").lower()
        key = os.getenv("CP_API_KEY","").strip() or (os.getenv("GROQ_API_KEY","").strip() if provider=="groq" else os.getenv("GEMINI_API_KEY","").strip() if provider=="gemini" else None) or None
        if provider=="gemini":
            return cls(Path(os.getenv("CP_DATASET",cls.dataset)).resolve(),provider,
                       os.getenv("CP_REASONING_MODEL","gemini-3.8-flash"),int(os.getenv("CP_RETRIES","2")),
                       float(os.getenv("CP_TIMEOUT","60")),key,os.getenv("CP_LIGHT_MODEL","gemini-3.5-flash-lite"),
                       os.getenv("CP_VISION_MODEL","gemini-3.8-flash"))
        return cls(Path(os.getenv("CP_DATASET", cls.dataset)).resolve(),
                   provider, os.getenv("CP_REASONING_MODEL") or os.getenv("CP_MODEL") or ("openai/gpt-oss-120b" if provider=="groq" else ""),
                   int(os.getenv("CP_RETRIES", "2")), float(os.getenv("CP_TIMEOUT", "30")),
                   key, os.getenv("CP_LIGHT_MODEL",cls.light_model),
                   os.getenv("CP_VISION_MODEL",cls.vision_model),os.getenv("CP_AUDIO_MODEL",cls.audio_model))
