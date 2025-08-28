# scripts/init_db.py
from __future__ import annotations

# Allow running as a script from project root: `python scripts/init_db.py`
# by adding the project root to sys.path.
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.db import DB  # noqa: E402


def main():
    db_path = ROOT / "data" / "finance.db"
    db = DB(str(db_path))
    db.init_schema()
    print(f"Database initialized at {db_path}")


if __name__ == "__main__":
    main()