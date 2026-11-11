"""Synthetic touch data for tests and the GUI demo mode."""

from __future__ import annotations

import numpy as np
from scipy.spatial.transform import Rotation

from .model.transforms import matrix_to_quat, quat_mul, quat_to_matrix
from .rws.rapid_parser import RobTarget, ToolData

_CONF = (0.0, 0.0, 0.0, 1.0)
_EXTAX = (9e9,) * 6


def generate(
    *,
    center=(800.0, 0.0, 400.0),
    true_tcp=(1.0, -0.5, 180.6),
    current_tcp=(1.0, -0.5, 180.0),
    tcp_rot=(1.0, 0.0, 0.0, 0.0),
    sphere_d=25.0,
    rod_d=10.0,
    tip_d=2.0,
    n=25,
    lower_fraction=1 / 3,
    noise_mm=0.01,
    tilt_deg=35.0,
    approach_bias=0.7,
    outliers=0,
    seed=1,
    pad_to: int | None = 30,
):
    """Return (probe_targets, tool0_targets, tooldata).

    The robot actually touches with ``true_tcp`` but the controller records pProbe_A with
    ``current_tcp`` (the TCP defined in the tooldata), exactly like a bent probe would.
    """
    rng = np.random.default_rng(seed)
    c = np.asarray(center, float)
    r_eff = sphere_d / 2 + tip_d / 2
    x_true = np.asarray(true_tcp, float)
    x_cur = np.asarray(current_tcp, float)
    q_tcp = np.asarray(tcp_rot, float)
    R_tcp = quat_to_matrix(q_tcp)
    z_j = -np.sqrt((sphere_d / 2) ** 2 - (rod_d / 2) ** 2)

    probe, tool0 = [], []
    n_lower = int(round(n * lower_fraction))
    k = 0
    while len(probe) < n:
        lower = k < n_lower
        k += 1
        elev = np.radians(rng.uniform(-45, -5) if lower else rng.uniform(5, 85))
        az = rng.uniform(-np.pi, np.pi)
        nrm = np.array([np.cos(elev) * np.cos(az), np.cos(elev) * np.sin(az), np.sin(elev)])
        tip = c + r_eff * nrm
        # Keep clear of the rod.
        d = tip - c
        rho = np.hypot(d[0], d[1])
        clear = (rho - rod_d / 2) if d[2] <= z_j else np.hypot(rho - rod_d / 2, d[2] - z_j)
        if clear - tip_d / 2 < 1.0:
            continue
        # Tool z axis: approach roughly towards the centre, biased downward, random tilt and spin.
        # approach_bias=0 and tilt_deg=0 -> every touch exactly along the stylus axis.
        approach = -nrm + np.array([0, 0, -approach_bias])
        approach /= np.linalg.norm(approach)
        tool_rot = _frame_with_z(approach)
        tilt_axis = rng.normal(size=3)
        tilt_axis -= tilt_axis @ approach * approach
        tilt_axis /= np.linalg.norm(tilt_axis)
        tilt = Rotation.from_rotvec(tilt_axis * np.radians(rng.uniform(0, tilt_deg) if tilt_deg else 0.0)).as_matrix()
        spin = Rotation.from_rotvec([0, 0, rng.uniform(-np.pi, np.pi)]).as_matrix()
        R_tool = tilt @ tool_rot @ spin
        R_flange = R_tool @ R_tcp.T
        t_flange = tip - R_flange @ x_true + rng.normal(scale=noise_mm, size=3)
        if len(probe) < outliers:
            t_flange = t_flange + nrm * rng.uniform(0.3, 0.6)
        q_flange = matrix_to_quat(R_flange)
        p_rec = t_flange + R_flange @ x_cur
        q_rec = quat_mul(q_flange, q_tcp)
        probe.append(RobTarget(tuple(p_rec), tuple(q_rec), _CONF, _EXTAX))
        tool0.append(RobTarget(tuple(t_flange), tuple(q_flange), _CONF, _EXTAX))

    if pad_to and pad_to > len(probe):
        empty = RobTarget((0.0, 0.0, 0.0), (1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0), _EXTAX)
        probe += [empty] * (pad_to - len(probe))
        tool0 += [empty] * (pad_to - len(tool0))

    tooldata = ToolData(True, tuple(x_cur), tuple(q_tcp), 0.5, (0.0, 0.0, 80.0), (1.0, 0.0, 0.0, 0.0),
                        0.0, 0.0, 0.0)
    return probe, tool0, tooldata


def _frame_with_z(z: np.ndarray) -> np.ndarray:
    z = z / np.linalg.norm(z)
    ref = np.array([1.0, 0, 0]) if abs(z[0]) < 0.9 else np.array([0, 1.0, 0])
    x = np.cross(ref, z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


def to_rapid_array(targets: list[RobTarget]) -> str:
    def one(t: RobTarget) -> str:
        f = lambda v: ",".join(repr(float(x)) for x in v)  # noqa: E731
        return f"[[{f(t.trans)}],[{f(t.rot)}],[{f(t.robconf)}],[{','.join('9E+09' for _ in t.extax)}]]"
    return "[" + ",".join(one(t) for t in targets) + "]"
