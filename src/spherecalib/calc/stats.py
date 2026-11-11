"""Least-squares wrapper with covariance and conditioning diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np
from scipy.optimize import least_squares


@dataclass
class FitResult:
    names: list[str]
    params: np.ndarray
    residuals: np.ndarray  # residuals of the touches used in the fit
    sigma: np.ndarray  # 1-sigma parameter uncertainty
    cov: np.ndarray
    singular_values: np.ndarray
    weakest_direction: np.ndarray  # parameter-space unit vector
    rms: float
    max_abs: float
    success: bool
    message: str
    nfev: int
    # Parameter-space directions that the data cannot determine; the solution was NOT moved
    # along them (they keep the initial value). Shape (k, n_params).
    frozen: np.ndarray = None  # type: ignore[assignment]

    def __post_init__(self):
        if self.frozen is None:
            self.frozen = np.zeros((0, len(self.names)))

    @property
    def n(self) -> int:
        return len(self.residuals)

    @property
    def weakest_sensitivity(self) -> float:
        """RMS residual change (mm) caused by a 1 mm parameter change along the weakest direction."""
        return float(self.singular_values[-1] / np.sqrt(max(self.n, 1)))

    def as_dict(self) -> dict:
        return {
            "names": self.names,
            "params": self.params.tolist(),
            "sigma": self.sigma.tolist(),
            "singular_values": self.singular_values.tolist(),
            "condition_number": float(self.singular_values[0] / self.singular_values[-1])
            if self.singular_values[-1] > 0 else float("inf"),
            "weakest_direction": {n: float(v) for n, v in zip(self.names, self.weakest_direction)},
            "weakest_sensitivity": self.weakest_sensitivity,
            "rms": self.rms,
            "max_abs": self.max_abs,
            "success": self.success,
            "message": self.message,
            "nfev": self.nfev,
            "frozen": [{n: float(v) for n, v in zip(self.names, d)} for d in self.frozen],
        }


def solve(fun: Callable[[np.ndarray], np.ndarray], x0, names: list[str], robust: bool = False) -> FitResult:
    x0 = np.asarray(x0, dtype=float)
    if robust:
        res = least_squares(fun, x0, method="trf", loss="soft_l1", f_scale=0.05, x_scale="jac")
    else:
        res = least_squares(fun, x0, method="lm", x_scale="jac")
    r = res.fun
    J = res.jac
    m, n = J.shape
    dof = m - n
    s2 = float(r @ r / dof) if dof > 0 else float("nan")
    _, S, Vt = np.linalg.svd(J, full_matrices=False)
    with np.errstate(divide="ignore", invalid="ignore"):
        inv_s2 = np.where(S > 1e-12 * max(S[0], 1e-300), 1.0 / S**2, np.inf)
    cov = (Vt.T * inv_s2) @ Vt * s2 if np.all(np.isfinite(inv_s2)) else np.full((n, n), np.inf)
    sigma = np.sqrt(np.abs(np.diag(cov)))
    w = Vt[-1]
    if w[np.argmax(np.abs(w))] < 0:
        w = -w
    return FitResult(
        names=names,
        params=res.x,
        residuals=r,
        sigma=sigma,
        cov=cov,
        singular_values=S,
        weakest_direction=w,
        rms=float(np.sqrt(np.mean(r**2))),
        max_abs=float(np.max(np.abs(r))),
        success=bool(res.success),
        message=str(res.message),
        nfev=int(res.nfev),
    )


def numeric_jacobian(fun, x: np.ndarray, h: float = 1e-5) -> np.ndarray:
    cols = []
    for k in range(len(x)):
        e = np.zeros_like(x)
        e[k] = h
        cols.append((fun(x + e) - fun(x - e)) / (2 * h))
    return np.column_stack(cols)


def solve_truncated(fun: Callable[[np.ndarray], np.ndarray], x0, names: list[str], max_sigma: float,
                    robust: bool = False, noise_floor: float = 0.005, max_iter: int = 100) -> FitResult:
    """Gauss-Newton with a truncated-SVD step.

    Only parameter directions that the data determines with a 1-sigma uncertainty of at most
    ``max_sigma`` are updated; poorly determined directions keep the value of ``x0``. This is
    the correct behaviour for a TCP correction: e.g. when every touch is made along the stylus
    axis, the TCP perpendicular to the stylus is not observable and must stay unchanged instead
    of drifting to an arbitrary value.
    """
    x = np.asarray(x0, dtype=float).copy()
    f_scale = 0.05

    def weights(r):
        return 1.0 / np.sqrt(1.0 + (r / f_scale) ** 2) if robust else np.ones_like(r)

    def decompose(x, s):
        r = fun(x)
        sw = np.sqrt(weights(r))
        J = numeric_jacobian(fun, x) * sw[:, None]
        U, S, Vt = np.linalg.svd(J, full_matrices=False)
        keep = S > s / max_sigma  # 1-sigma along a direction = s / singular value
        return r, sw, r * sw, U, S, Vt, keep

    def noise(r, k):
        # Robust (MAD) estimate so that single outliers do not inflate it.
        m = len(r)
        return max(robust_sigma(r) * np.sqrt(m / max(m - k, 1)), noise_floor)

    # The noise level is unknown before the fit (residuals at x0 still contain the TCP error).
    # Pass 1 uses the noise floor (corrects every direction that could possibly be determined);
    # its residuals give a robust noise estimate. If that is larger, pass 2 re-solves from x0
    # with the estimate, so that weak directions are left exactly at their initial value.
    x0 = x.copy()
    s, nfev, converged = noise_floor, 0, False
    for _pass in range(2):
        x, prev_keep, converged = x0.copy(), None, False
        for _ in range(max_iter):
            r, sw, rw, U, S, Vt, keep = decompose(x, s)
            nfev += 1 + 2 * len(x)
            dx = -(Vt[keep].T @ ((U[:, keep].T @ rw) / S[keep])) if keep.any() else np.zeros_like(x)
            cost, step = rw @ rw, 1.0
            while True:
                rn = fun(x + step * dx) * sw
                nfev += 1
                if rn @ rn <= cost or step < 1e-4:
                    break
                step /= 2
            if rn @ rn <= cost:
                x = x + step * dx
            if np.linalg.norm(step * dx) < 1e-9 and prev_keep is not None and np.array_equal(keep, prev_keep):
                converged = True
                break
            prev_keep = keep
        r, sw, rw, U, S, Vt, keep = decompose(x, s)
        s_new = noise(rw, int(keep.sum()))
        if np.array_equal(keep, S > s_new / max_sigma):
            s = s_new
            break
        s = s_new

    r, sw, rw, U, S, Vt, keep = decompose(x, s)
    m, n = len(r), len(x)
    dof = m - int(keep.sum())
    s2 = float(rw @ rw / dof) if dof > 0 else float("nan")
    Vk = Vt[keep]
    cov = (Vk.T / S[keep] ** 2) @ Vk * s2 if keep.any() else np.zeros((n, n))
    w = Vt[-1]
    if w[np.argmax(np.abs(w))] < 0:
        w = -w
    frozen = Vt[~keep].copy()
    for d in frozen:
        if d[np.argmax(np.abs(d))] < 0:
            d *= -1
    return FitResult(
        names=names, params=x, residuals=r, sigma=np.sqrt(np.abs(np.diag(cov))), cov=cov,
        singular_values=S, weakest_direction=w, rms=float(np.sqrt(np.mean(r**2))),
        max_abs=float(np.max(np.abs(r))), success=converged,
        message="converged" if converged else "iteration limit reached", nfev=nfev, frozen=frozen,
    )


def robust_sigma(r: np.ndarray) -> float:
    r = np.asarray(r)
    return float(1.4826 * np.median(np.abs(r - np.median(r))))
