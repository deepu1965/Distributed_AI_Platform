import os

try:
    from google import genai
except Exception:
    genai = None


class AIModelClient:
    def __init__(self, model_name: str):
        self.model_name = model_name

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
            return f"[Gemini error fallback] {exc}"

    def classify_severity(self, incident_text: str) -> str:
        prompt = (
            "Classify this incident as HIGH, MEDIUM, or LOW severity. "
            "Return only one word.\n\n"
            f"Incident: {incident_text}"
        )
        severity_raw = self.generate(prompt, max_excerpt=120).strip().lower()
        if "high" in severity_raw:
            return "high"
        if "medium" in severity_raw:
            return "medium"
        return "low"
