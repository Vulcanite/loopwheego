import os
from pathlib import Path

from dotenv import load_dotenv

# Load before services read settings. systemd may supply a root-only EnvironmentFile.
_env = Path(__file__).resolve().parent.parent / ".env"
if os.access(_env, os.R_OK):
    load_dotenv(_env)
