"""Runtime configuration read from environment variables."""
import os

SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
# In production (HTTPS) the session cookie must only travel over secure connections.
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "0") == "1"
SEED_DEMO_DATA = os.getenv("SEED_DEMO_DATA", "1") == "1"
# Optional path to the web interface (frontend repository) to serve it from this API
# during local development. In production the interface is deployed separately on Vercel.
FRONTEND_DIR = os.getenv("FRONTEND_DIR", "")

# Academic program assigned when a form leaves it blank (institution data, not UI copy).
DEFAULT_PROGRAM = os.getenv("DEFAULT_PROGRAM", "Ingeniería de Software")

# --- AI assistant (Claude API) ---
# The assistant turns itself on when an Anthropic credential is available
# (ANTHROPIC_API_KEY). Set AI_ENABLED=0 to force the offline mode.
AI_ENABLED = os.getenv("AI_ENABLED", "1") == "1"
AI_MODEL = os.getenv("AI_MODEL", "claude-opus-5-5")
AI_TIMEOUT_SECONDS = float(os.getenv("AI_TIMEOUT_SECONDS", "45"))
# Upper bound of topics sent to the model in a single semantic comparison.
AI_MAX_TOPICS_PER_REQUEST = int(os.getenv("AI_MAX_TOPICS_PER_REQUEST", "80"))
