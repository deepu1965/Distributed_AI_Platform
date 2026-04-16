import os

try:
    from google import genai
except Exception:
    genai = None


class AIModelClient:
    def __init__(self, model_name: str):
        self.model_name = model_name

    @staticmethod
    def _format_model_error(exc: Exception) -> str:
        msg = str(exc).lower()
        if "429" in msg or "resource_exhausted" in msg or "quota" in msg or "rate" in msg:
            return "[Gemini error fallback] quota_or_rate_limit_reached"
        return "[Gemini error fallback] upstream_model_unavailable"

    @staticmethod
    def _heuristic_severity(incident_text: str) -> str:
        text = (incident_text or "").lower()

        high_signals = [
            "outage",
            "down",
            "cannot login",
            "can't login",
            "payment failure",
            "payment failures",
            "data loss",
            "security breach",
            "incident bridge",
            "production down",
            "sev1",
            "sev-1",
            "p1",
        ]
        medium_signals = [
            "degraded",
            "slow",
            "latency",
            "timeouts",
            "partial outage",
            "sev2",
            "sev-2",
            "p2",
            "error rate",
        ]

        if any(token in text for token in high_signals):
            return "high"
        if any(token in text for token in medium_signals):
            return "medium"
        return "low"

    def generate(self, prompt: str, max_excerpt: int = 180) -> str:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key or genai is None:
            return (
                "[Fallback model response] Gemini SDK or GEMINI_API_KEY is not configured. "
                f"Prompt excerpt: {prompt[:max_excerpt]}"
            )

        try:
            client = genai.Client(api_key=api_key)
            response = client.models.generate_content(model=self.model_name, contents=prompt)
            if getattr(response, "text", None):
                return response.text
            return str(response)
        except Exception as exc:
            return self._format_model_error(exc)

    def classify_severity(self, incident_text: str) -> str:
        prompt = (
            "Classify this incident as HIGH, MEDIUM, or LOW severity. "
            "Return only one word.\n\n"
            f"Incident: {incident_text}"
        )
        severity_raw = self.generate(prompt, max_excerpt=120).strip().lower()

        # When model calls fail (e.g., quota/rate-limit), avoid collapsing everything to LOW.
        if severity_raw.startswith("[gemini error fallback]") or severity_raw.startswith(
            "[fallback model response]"
        ):
            return self._heuristic_severity(incident_text)

        if "high" in severity_raw:
            return "high"
        if "medium" in severity_raw:
            return "medium"
        if "low" in severity_raw:
            return "low"

        return self._heuristic_severity(incident_text)
