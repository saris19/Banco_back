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
