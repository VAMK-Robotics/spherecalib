"""Mode 2 (TCP correction with known centre) and Mode 3 (simultaneous centre + TCP fit).

Model: the tip-ball centre of touch i is  p_i = R_i x + t_i, where (R_i, t_i) is the tool0
pose and x is the TCP position in the flange (tool0) frame – the same frame in which
tooldata.tframe.trans is expressed, so the tool orientation (tframe.rot) does not enter.
At contact ‖p_i − c‖ = R_eff.

Both fits start from the current TCP and only move it along directions that the touches
actually determine (see ``solve_truncated``).
"""

from __future__ import annotations

import numpy as np

from .stats import FitResult, solve_truncated


def tip_positions(R: np.ndarray, t: np.ndarray, x: np.ndarray) -> np.ndarray:
    return np.einsum("nij,j->ni", R, x) + t


def correct_tcp(R: np.ndarray, t: np.ndarray, center, radius: float | None, tcp0,
                max_sigma: float, robust: bool = False) -> FitResult:
    c = np.asarray(center, dtype=float)
    tcp0 = np.asarray(tcp0, float)
    if radius is None:
        def fun(p):
            return np.linalg.norm(tip_positions(R, t, p[:3]) - c, axis=1) - p[3]
        dist0 = np.linalg.norm(tip_positions(R, t, tcp0) - c, axis=1)
        return solve_truncated(fun, np.r_[tcp0, np.mean(dist0)], ["tx", "ty", "tz", "R"], max_sigma, robust)

    def fun(p):
        return np.linalg.norm(tip_positions(R, t, p) - c, axis=1) - radius
    return solve_truncated(fun, tcp0, ["tx", "ty", "tz"], max_sigma, robust)


def fit_center_and_tcp(R: np.ndarray, t: np.ndarray, radius: float | None, center0, tcp0,
                       max_sigma: float, robust: bool = False) -> FitResult:
    names = ["cx", "cy", "cz", "tx", "ty", "tz"]
    center0 = np.asarray(center0, float)
    tcp0 = np.asarray(tcp0, float)
    if radius is None:
        def fun(p):
            return np.linalg.norm(tip_positions(R, t, p[3:6]) - p[:3], axis=1) - p[6]
        dist0 = np.linalg.norm(tip_positions(R, t, tcp0) - center0, axis=1)
        return solve_truncated(fun, np.r_[center0, tcp0, np.mean(dist0)], names + ["R"], max_sigma, robust)

    def fun(p):
        return np.linalg.norm(tip_positions(R, t, p[3:6]) - p[:3], axis=1) - radius
    return solve_truncated(fun, np.r_[center0, tcp0], names, max_sigma, robust)
