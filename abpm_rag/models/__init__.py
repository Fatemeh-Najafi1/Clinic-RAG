from .base import Adapter, CallResult, ModelSpec


def make_adapter(spec: ModelSpec) -> Adapter:
    if spec.provider == "anthropic":
        from .anthropic_adapter import AnthropicAdapter
        return AnthropicAdapter(spec)
    if spec.provider == "google":
        from .google_adapter import GoogleAdapter
        return GoogleAdapter(spec)
    if spec.provider == "ollama":
        from .ollama_adapter import OllamaAdapter
        return OllamaAdapter(spec)
    if spec.provider == "mock":
        from .mock_adapter import MockAdapter
        return MockAdapter(spec)
    raise ValueError(f"unknown provider {spec.provider!r}")


__all__ = ["Adapter", "CallResult", "ModelSpec", "make_adapter"]
