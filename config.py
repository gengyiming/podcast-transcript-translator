import os

# Flask
SECRET_KEY = os.getenv("SECRET_KEY", "podcast-translator-dev-key")
MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5MB upload limit

# Translation
OPENAI_MODEL = "gpt-4o"
ANTHROPIC_MODEL = "claude-sonnet-4-6"
DEFAULT_PROVIDER = "openai"  # "openai" or "anthropic"
BATCH_SIZE = 10
MAX_RETRIES = 3

# Directories
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
PROGRESS_DIR = os.path.join(BASE_DIR, "progress")
