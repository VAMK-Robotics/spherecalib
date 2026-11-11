"""Application configuration, persisted to config.json."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class ControllerConfig(BaseModel):
    ip: str = "192.168.125.1"
    http_port: int = Field(80, ge=1, le=65535)
    https_port: int = Field(443, ge=1, le=65535)
    use_https: bool = True
    verify_tls: bool = False
    username: str = "Default User"
    password: str = "robotics"
    timeout_s: float = Field(5.0, gt=0)

    @property
    def base_url(self) -> str:
        if self.use_https:
            return f"https://{self.ip}:{self.https_port}"
        return f"http://{self.ip}:{self.http_port}"


class RapidConfig(BaseModel):
    task: str = "T_ROB1"
    module: str = "CalibData"
    probe_array: str = "pProbe_A"
    tool0_array: str = "pTool0_A"
    tooldata_name: str = "tProbe"
    tooldata_module: str = "CalibData"


class SphereConfig(BaseModel):
    diameter_mm: float = Field(25.0, gt=0)
    rod_diameter_mm: float = Field(10.0, ge=0)
    probe_tip_diameter_mm: float = Field(2.0, ge=0)
    approx_center: list[float] = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    known_center: list[float] | None = None
    # Optional override of the TCP-to-centre distance at contact (sphere radius + tip radius).
    effective_radius_mm: float | None = None

    @property
    def nominal_effective_radius(self) -> float:
        return self.diameter_mm / 2 + self.probe_tip_diameter_mm / 2

    @property
    def effective_radius(self) -> float:
        return self.effective_radius_mm if self.effective_radius_mm else self.nominal_effective_radius


class FitConfig(BaseModel):
    outlier_threshold_sigma: float = Field(3.0, gt=0)
    max_tcp_correction_mm: float = Field(5.0, gt=0)
    approx_center_tolerance_mm: float = Field(20.0, gt=0)
    max_param_sigma_mm: float = Field(0.05, gt=0)
    max_rms_mm: float = Field(0.05, gt=0)
    tcp_consistency_tolerance_mm: float = Field(0.05, gt=0)
    rod_margin_mm: float = Field(0.5, ge=0)


class GuiConfig(BaseModel):
    mode: str = "locate"  # locate | tcp | both
    radius_mode: str = "fixed"  # fixed | free
    robust_loss: bool = False


class Config(BaseModel):
    controller: ControllerConfig = Field(default_factory=ControllerConfig)
    rapid: RapidConfig = Field(default_factory=RapidConfig)
    sphere: SphereConfig = Field(default_factory=SphereConfig)
    fit: FitConfig = Field(default_factory=FitConfig)
    gui: GuiConfig = Field(default_factory=GuiConfig)


def _deep_merge(base: dict, update: dict) -> dict:
    out = dict(base)
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


class ConfigStore:
    """Thread-safe holder for the configuration that saves every change atomically."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._config = self._load()

    def _load(self) -> Config:
        if self.path.exists():
            with self.path.open("r", encoding="utf-8") as f:
                return Config.model_validate(json.load(f))
        cfg = Config()
        self._write(cfg)
        return cfg

    def _write(self, cfg: Config) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".config-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(cfg.model_dump(), f, indent=2)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    @property
    def config(self) -> Config:
        with self._lock:
            return self._config.model_copy(deep=True)

    def update(self, partial: dict[str, Any]) -> Config:
        """Deep-merge a partial update, validate and save. Raises pydantic.ValidationError."""
        with self._lock:
            merged = _deep_merge(self._config.model_dump(), partial)
            cfg = Config.model_validate(merged)
            self._write(cfg)
            self._config = cfg
            return cfg.model_copy(deep=True)
