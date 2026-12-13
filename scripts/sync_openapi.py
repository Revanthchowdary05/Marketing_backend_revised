"""Write docs/openapi.json from the live router definition."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.config import Settings
from app.factory import build_app, build_openapi


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(
            database_path=str(Path(tmp) / "openapi.db"),
            host="127.0.0.1",
            port=0,
            token_secret="openapi",
            access_ttl_seconds=900,
            refresh_ttl_seconds=3600,
            log_level="WARNING",
            data_dir=tmp,
            login_rate_per_minute=10,
            root_dir=str(ROOT),
        )
        app, _db = build_app(settings)
        spec = build_openapi(app)
    out = ROOT / "docs" / "openapi.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} with {len(spec['paths'])} paths")


if __name__ == "__main__":
    main()
