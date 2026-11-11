"""Result history: one JSON file per saved calibration run."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

_ID_RE = re.compile(r"^[0-9A-Za-z_\-]+$")


class ResultStore:
    def __init__(self, directory: str | Path):
        self.dir = Path(directory)

    def save(self, result: dict, dataset: dict, raw: dict) -> str:
        self.dir.mkdir(parents=True, exist_ok=True)
        rid = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + result["mode"]
        path = self.dir / f"{rid}.json"
        n = 1
        while path.exists():
            path = self.dir / f"{rid}_{n}.json"
            n += 1
        with path.open("w", encoding="utf-8") as f:
            json.dump({"result": result, "dataset": dataset, "raw": raw}, f, indent=1)
        return path.stem

    def list(self) -> list[dict]:
        if not self.dir.exists():
            return []
        out = []
        for p in sorted(self.dir.glob("*.json"), reverse=True):
            try:
                with p.open(encoding="utf-8") as f:
                    r = json.load(f)["result"]
            except (OSError, ValueError, KeyError):
                continue
            out.append({
                "id": p.stem,
                "timestamp": r.get("timestamp"),
                "mode": r.get("mode"),
                "status": r.get("status"),
                "center": r.get("center"),
                "tcp": r.get("tcp"),
                "tcp_delta_norm": r.get("tcp_delta_norm"),
                "radius": r.get("radius"),
                "rms": r.get("fit", {}).get("rms"),
                "n_used": r.get("coverage", {}).get("n_used"),
            })
        return out

    def load(self, rid: str) -> dict:
        if not _ID_RE.match(rid):
            raise FileNotFoundError(rid)
        with (self.dir / f"{rid}.json").open(encoding="utf-8") as f:
            return json.load(f)
