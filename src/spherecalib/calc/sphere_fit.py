"""Mode 1: locate the sphere centre from probe TCP positions."""

from __future__ import annotations

import numpy as np

from .stats import FitResult, solve


def algebraic_sphere_fit(points: np.ndarray) -> tuple[np.ndarray, float]:
    """Linear least-squares sphere fit: |p|^2 = 2 p.c + (R^2 - |c|^2)."""
    P = np.asarray(points, dtype=float)
    A = np.hstack([2 * P, np.ones((len(P), 1))])
    b = np.sum(P**2, axis=1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:3]
    R = float(np.sqrt(max(sol[3] + c @ c, 0.0)))
    return c, R


def locate_center(points: np.ndarray, radius: float | None, initial_center=None,
                  robust: bool = False) -> FitResult:
    """Fit the sphere centre (and the radius if ``radius`` is None).

    ``points`` are TCP (tip-ball centre) positions, ``radius`` is the TCP-to-centre distance.
    """
    P = np.asarray(points, dtype=float)
    c0, r0 = algebraic_sphere_fit(P) if len(P) >= 4 else (np.asarray(initial_center, float), radius or 0)
    if initial_center is not None and (not np.all(np.isfinite(c0)) or
                                       np.linalg.norm(c0 - np.asarray(initial_center)) > 100):
        c0 = np.asarray(initial_center, dtype=float)

    if radius is None:
        def fun(x):
            return np.linalg.norm(P - x[:3], axis=1) - x[3]
        x0 = np.r_[c0, r0 if r0 > 0 else 12.5]
        return solve(fun, x0, ["cx", "cy", "cz", "R"], robust)

    def fun(x):
        return np.linalg.norm(P - x, axis=1) - radius
    return solve(fun, c0, ["cx", "cy", "cz"], robust)
