import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = ROOT / ".pytest-artifacts"
TMP.mkdir(exist_ok=True)

os.environ.setdefault("DATABASE_URL", f"sqlite:///{ROOT / '.pytest.db'}")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6399/0")
os.environ.setdefault("JWT_SECRET", "x" * 48)
os.environ.setdefault("JWT_ISSUER", "pytest-issuer")
os.environ.setdefault("ARTIFACTS_DIR", str(TMP))
os.environ.setdefault("SEED_DEMO", "true")
