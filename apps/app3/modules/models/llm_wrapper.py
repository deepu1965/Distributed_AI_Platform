import os

try:
    from google import genai
except Exception:
    genai = None


class LLMWrapper:
    def __init__(self, model_name: str):
        self.model_name = model_name

    @staticmethod
    def _format_model_error(exc: Exception) -> str:
        msg = str(exc).lower()
        if "429" in msg or "resource_exhausted" in msg or "quota" in msg or "rate" in msg:
            return "[Gemini error fallback] quota_or_rate_limit_reached"
        return "[Gemini error fallback] upstream_model_unavailable"

    def generate(self, prompt: str) -> str:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key or genai is None:
            return (
                "[Fallback model response] Gemini SDK or GEMINI_API_KEY is not configured. "
                f"Prompt excerpt: {prompt[:180]}"
            )

        try:
            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(model=self.model_name, contents=prompt)
            if getattr(response, "text", None):
                return response.text
            return str(response)
        except Exception as exc:
            return self._format_model_error(exc)
