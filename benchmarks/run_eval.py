"""Evaluate translation providers against the corpus (#378). See benchmarks/README.md before a real run.

    uv run python benchmarks/run_eval.py --models libretranslate:local ollama:qwen3:8b --dry-run
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from benchmarks.harness.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
