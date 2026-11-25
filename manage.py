"""Twin Asset Manager: python manage.py serve (the commands are in src/tam/__main__.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from tam.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
