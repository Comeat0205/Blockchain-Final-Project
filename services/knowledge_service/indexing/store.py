"""Persist and read TraceRAG index artifacts."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

MANIFEST_NAME = "manifest.json"
CONFIG_NAME = "config.json"
SOURCE_MAP_NAME = "source_map.json"
FACT_SOURCES_NAME = "fact_sources.json"


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def prepare_output_dir(output_dir: Path) -> Path:
    output_dir = Path(output_dir)
    if output_dir.exists():
        if not output_dir.is_dir():
            raise ValueError(f"output_dir is not a directory: {output_dir}")
        if any(output_dir.iterdir()):
            raise ValueError(f"output_dir is not empty: {output_dir}")
    else:
        output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def publish_build(temp_dir: Path, output_dir: Path) -> None:
    output_dir = Path(output_dir)
    if output_dir.exists():
        if any(output_dir.iterdir()):
            raise ValueError(f"output_dir is not empty: {output_dir}")
        output_dir.rmdir()
    temp_dir.replace(output_dir)


def cleanup_dir(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
