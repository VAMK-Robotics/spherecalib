"""Touch data set: pairing of pProbe_A / pTool0_A, filtering and consistency checks."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..rws.rapid_parser import RobTarget, ToolData
from .transforms import quat_conj, quat_mul, quat_to_matrix

EMPTY_EPS = 1e-6


@dataclass
class Touch:
    index: int  # 1-based RAPID array index
    probe: RobTarget
    tool0: RobTarget
    flags: list[str] = field(default_factory=list)

    @property
    def p_probe(self) -> np.ndarray:
        return np.array(self.probe.trans)

    @property
    def t_tool0(self) -> np.ndarray:
        return np.array(self.tool0.trans)

    @property
    def R_tool0(self) -> np.ndarray:
        return quat_to_matrix(_normalised(self.tool0.rot))

    @property
    def tcp_from_pair(self) -> np.ndarray:
        """TCP (in the flange frame) implied by this pair of robtargets."""
        return self.R_tool0.T @ (self.p_probe - self.t_tool0)

    @property
    def tcp_rot_from_pair(self) -> np.ndarray:
        q = quat_mul(quat_conj(_normalised(self.tool0.rot)), _normalised(self.probe.rot))
        return q if q[0] >= 0 else -q


def _normalised(q) -> np.ndarray:
    q = np.asarray(q, dtype=float)
    n = np.linalg.norm(q)
    return q / n if n > 0 else np.array([1.0, 0, 0, 0])


def _is_empty(rt: RobTarget) -> bool:
    return all(abs(v) < EMPTY_EPS for v in rt.trans)


@dataclass
class Dataset:
    touches: list[Touch]
    empty_count: int
    source: str  # "robot" | "demo" | "history"
    read_time: str
    tooldata: ToolData | None = None
    tooldata_error: str | None = None
    controller_info: dict = field(default_factory=dict)
    demo_truth: dict | None = None
    warnings: list[str] = field(default_factory=list)
    current_tcp: np.ndarray | None = None
    current_tcp_rot: np.ndarray | None = None
    tcp_spread_mm: float | None = None
    raw: dict = field(default_factory=dict)  # raw RAPID strings, saved with results

    @property
    def default_excluded(self) -> list[int]:
        bad = {"invalid_quaternion", "far_from_approx", "tcp_mismatch"}
        return [t.index for t in self.touches if bad & set(t.flags)]

    def summary(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "read_time": self.read_time,
            "count": len(self.touches),
            "empty_count": self.empty_count,
            "controller_info": self.controller_info,
            "tooldata": self.tooldata.__dict__ if self.tooldata else None,
            "tooldata_error": self.tooldata_error,
            "current_tcp": _list(self.current_tcp),
            "current_tcp_rot": _list(self.current_tcp_rot),
            "tcp_spread_mm": self.tcp_spread_mm,
            "warnings": self.warnings,
            "default_excluded": self.default_excluded,
            "demo_truth": self.demo_truth,
            "touches": [
                {
                    "index": t.index,
                    "probe_trans": list(t.probe.trans),
                    "probe_rot": list(t.probe.rot),
                    "tool0_trans": list(t.tool0.trans),
                    "tool0_rot": list(t.tool0.rot),
                    # stylus axis = z of the probe tool frame (includes tframe.rot)
                    "tool_z": _list(quat_to_matrix(_normalised(t.probe.rot))[:, 2]),
                    "flags": t.flags,
                }
                for t in self.touches
            ],
        }


def _list(a) -> list[float] | None:
    return None if a is None else [float(x) for x in a]


def build_dataset(
    probe: list[RobTarget],
    tool0: list[RobTarget],
    *,
    approx_center,
    effective_radius: float,
    approx_tolerance_mm: float,
    tcp_tolerance_mm: float,
    source: str,
    read_time: str,
    tooldata: ToolData | None = None,
) -> Dataset:
    warnings: list[str] = []
    if len(probe) != len(tool0):
        warnings.append(
            f"Array lengths differ (probe {len(probe)}, tool0 {len(tool0)}); only the common part is used."
        )
    n = min(len(probe), len(tool0))

    touches: list[Touch] = []
    empty = 0
    for i in range(n):
        p, t = probe[i], tool0[i]
        if _is_empty(p) and _is_empty(t):
            empty += 1
            continue
        touch = Touch(index=i + 1, probe=p, tool0=t)
        if _is_empty(p) != _is_empty(t):
            touch.flags.append("tcp_mismatch")
        for q in (p.rot, t.rot):
            if abs(np.linalg.norm(q) - 1.0) > 1e-2:
                touch.flags.append("invalid_quaternion")
                break
        touches.append(touch)

    ds = Dataset(touches=touches, empty_count=empty, source=source, read_time=read_time,
                 tooldata=tooldata, warnings=warnings)

    valid = [t for t in touches if "invalid_quaternion" not in t.flags and "tcp_mismatch" not in t.flags]
    if valid:
        tcps = np.array([t.tcp_from_pair for t in valid])
        median = np.median(tcps, axis=0)
        dev = np.linalg.norm(tcps - median, axis=1)
        for t, d in zip(valid, dev):
            if d > tcp_tolerance_mm:
                t.flags.append("tcp_mismatch")
        ok = [t for t, d in zip(valid, dev) if d <= tcp_tolerance_mm]
        ok_tcps = tcps[dev <= tcp_tolerance_mm]
        if len(ok):
            ds.current_tcp = ok_tcps.mean(axis=0)
            ds.tcp_spread_mm = float(np.max(np.linalg.norm(ok_tcps - ds.current_tcp, axis=1)))
            rots = np.array([t.tcp_rot_from_pair for t in ok])
            r = rots.mean(axis=0)
            ds.current_tcp_rot = r / np.linalg.norm(r)
        mism = len(valid) - len(ok)
        if mism:
            warnings.append(
                f"{mism} touch(es) imply a different TCP than the others (pProbe_A and pTool0_A do not match); "
                "they are excluded by default."
            )

    if tooldata is not None and ds.current_tcp is not None:
        d = float(np.linalg.norm(np.array(tooldata.trans) - ds.current_tcp))
        if d > tcp_tolerance_mm:
            warnings.append(
                f"The TCP of the tooldata on the controller differs by {d:.3f} mm from the TCP used when the "
                "touches were recorded. Was the tool changed after the measurement?"
            )

    c = np.asarray(approx_center, dtype=float)
    far = 0
    for t in touches:
        dist = np.linalg.norm(t.p_probe - c)
        if abs(dist - effective_radius) > approx_tolerance_mm:
            t.flags.append("far_from_approx")
            far += 1
    if far:
        warnings.append(
            f"{far} touch(es) are more than {approx_tolerance_mm:g} mm off the sphere surface around the "
            "approximate centre; they are excluded by default. Check the approximate centre."
        )
    if not touches:
        warnings.append("No touches found in the arrays.")
    return ds
