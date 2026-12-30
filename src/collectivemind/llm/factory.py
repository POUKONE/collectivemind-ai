from collectivemind.config import Settings
from collectivemind.llm.base import LLMProvider
from collectivemind.llm.claude import ClaudeLLM
from collectivemind.llm.stub import StubLLM


def build_llm(settings: Settings) -> LLMProvider:
    if settings.llm_provider == "stub":
        return StubLLM()
    key = settings.llm_api_key.get_secret_value()
    if not key:
        raise ValueError("LLM_API_KEY is required when LLM_PROVIDER=anthropic")
    return ClaudeLLM(key, settings.llm_model)
