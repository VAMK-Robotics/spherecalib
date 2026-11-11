"""Run a calibration (mode locate / tcp / both) on a data set and build the full result."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

from ..config import Config
from ..model.dataset import Dataset
from ..model.transforms import quat_angle_deg, quat_to_matrix
from ..rws.rapid_parser import ToolData, fmt_num
from .sphere_fit import algebraic_sphere_fit, locate_center
from .stats import robust_sigma
from .tcp_fit import correct_tcp, fit_center_and_tcp, tip_positions

MODES = ("locate", "tcp", "both")
MIN_POINTS = {"locate": 5, "tcp": 5, "both": 8}


class CalibrationError(ValueError):
    pass


@dataclass
class CalcRequest:
    mode: str = "locate"
    radius_mode: str = "fixed"  # fixed | free
    excluded: list[int] = field(default_factory=list)
    robust: bool = False


def rod_clearance(tip: np.ndarray, c: np.ndarray, sphere_r: float, rod_r: float, tip_r: float) -> np.ndarray:
    """Distance (mm) between the stylus ball surface and the rod for each tip-centre position."""
    if rod_r <= 0:
        return np.full(len(tip), np.inf)
    d = tip - c
    rho = np.hypot(d[:, 0], d[:, 1])
    z = d[:, 2]
    z_j = -np.sqrt(max(sphere_r**2 - rod_r**2, 0.0))  # rod/sphere junction height
    dist = np.where(z <= z_j, rho - rod_r, np.hypot(rho - rod_r, z - z_j))
    return dist - tip_r


def describe_direction(names: list[str], vec: np.ndarray, R_tcp: np.ndarray) -> str:
    """Human-readable description of a parameter-space direction.

    The TCP part is expressed in the tProbe frame (z = stylus axis), which is the natural
    frame for the user even though the parameters themselves live in the tool0 frame.
    """
    idx = {n: i for i, n in enumerate(names)}
    parts = []
    if "tx" in idx:
        t = vec[[idx["tx"], idx["ty"], idx["tz"]]]
        if np.linalg.norm(t) > 0.2:
            tp = R_tcp.T @ t
            tp = tp / np.linalg.norm(tp)
            comps = " ".join(f"{v:+.2f}·{a}" for v, a in zip(tp, "XYZ") if abs(v) > 0.15)
            kind = ("along the stylus" if abs(tp[2]) > 0.9 else
                    "perpendicular to the stylus" if abs(tp[2]) < 0.3 else "oblique to the stylus")
            parts.append(f"TCP {kind} ({comps} in the {'tProbe'} frame)")
    if "cx" in idx:
        c = vec[[idx["cx"], idx["cy"], idx["cz"]]]
        if np.linalg.norm(c) > 0.2:
            c = c / np.linalg.norm(c)
            parts.append("sphere centre (" + " ".join(f"{v:+.2f}·{a}" for v, a in zip(c, "XYZ") if abs(v) > 0.15)
                         + " in wobj0)")
    if "R" in idx and abs(vec[idx["R"]]) > 0.2:
        parts.append("radius")
    return " coupled with ".join(parts) if parts else "parameter combination"


def run_calibration(ds: Dataset, cfg: Config, req: CalcRequest) -> dict:
    if req.mode not in MODES:
        raise CalibrationError(f"Unknown mode {req.mode!r}")
    sph, fitc = cfg.sphere, cfg.fit
    free_radius = req.radius_mode == "free"
    radius_fixed = sph.effective_radius
    excluded = set(req.excluded)

    all_t = ds.touches
    used = [t for t in all_t if t.index not in excluded]
    need = MIN_POINTS[req.mode] + (1 if free_radius else 0)
    if len(used) < need:
        raise CalibrationError(f"At least {need} touches are needed for this mode; {len(used)} selected.")
    if req.mode != "locate" and ds.current_tcp is None:
        raise CalibrationError("The current TCP could not be derived from the arrays.")

    R_all = np.array([t.R_tool0 for t in all_t])
    t_all = np.array([t.t_tool0 for t in all_t])
    P_all = np.array([t.p_probe for t in all_t])
    mask = np.array([t.index not in excluded for t in all_t])
    radius_arg = None if free_radius else radius_fixed
    warnings: list[str] = []
    known_center = np.asarray(sph.known_center, float) if sph.known_center else None

    tcp = ds.current_tcp
    if req.mode == "locate":
        fit = locate_center(P_all[mask], radius_arg, sph.approx_center, req.robust)
        center = fit.params[:3]
        tips = P_all
    elif req.mode == "tcp":
        if known_center is None:
            raise CalibrationError("Known sphere centre is not set (run 'Locate sphere centre' or enter it).")
        center = known_center
        fit = correct_tcp(R_all[mask], t_all[mask], center, radius_arg, ds.current_tcp,
                          fitc.max_param_sigma_mm, req.robust)
        tcp = fit.params[:3]
        tips = tip_positions(R_all, t_all, tcp)
    else:
        c0, _ = algebraic_sphere_fit(P_all[mask])
        if not np.all(np.isfinite(c0)):
            c0 = np.asarray(sph.approx_center, float)
        fit = fit_center_and_tcp(R_all[mask], t_all[mask], radius_arg, c0, ds.current_tcp,
                                 fitc.max_param_sigma_mm, req.robust)
        center = fit.params[:3]
        tcp = fit.params[3:6]
        tips = tip_positions(R_all, t_all, tcp)
    radius = float(fit.params[-1]) if free_radius else radius_fixed

    # ------------------------------------------------------- per-touch analysis
    d = tips - center
    dist = np.linalg.norm(d, axis=1)
    resid_all = dist - radius
    n_dir = d / dist[:, None]
    # Probe (stylus) axis in wobj0 = z axis of the tProbe frame = tool0 rotation * tframe.rot.
    R_tcp = quat_to_matrix(ds.current_tcp_rot) if ds.current_tcp_rot is not None else np.eye(3)
    probe_z = np.einsum("nij,j->ni", R_all, R_tcp[:, 2])
    # Angle between the stylus axis and the direction tip -> sphere centre (0 = axial touch).
    stylus_angle = np.degrees(np.arccos(np.clip(np.sum(probe_z * -n_dir, axis=1), -1, 1)))
    elev = np.degrees(np.arcsin(np.clip(n_dir[:, 2], -1, 1)))
    azim = np.degrees(np.arctan2(n_dir[:, 1], n_dir[:, 0]))
    clearance = rod_clearance(tips, center, sph.diameter_mm / 2, sph.rod_diameter_mm / 2,
                              sph.probe_tip_diameter_mm / 2)
    med = float(np.median(fit.residuals))
    rsig = max(robust_sigma(fit.residuals), 0.005)
    outlier = np.abs(resid_all - med) > fitc.outlier_threshold_sigma * rsig
    rod_hit = clearance < fitc.rod_margin_mm

    touches_out = []
    for i, t in enumerate(all_t):
        flags = list(t.flags)
        if outlier[i]:
            flags.append("outlier")
        if rod_hit[i]:
            flags.append("rod_contact")
        touches_out.append({
            "index": t.index,
            "used": bool(mask[i]),
            "tip": tips[i].tolist(),
            "residual": float(resid_all[i]),
            "elevation_deg": float(elev[i]),
            "azimuth_deg": float(azim[i]),
            "rod_clearance_mm": float(clearance[i]) if np.isfinite(clearance[i]) else None,
            "stylus_angle_deg": float(stylus_angle[i]),
            "tool_z": probe_z[i].tolist(),
            "tool0_trans": list(t.tool0.trans),
            "flags": flags,
        })

    # ------------------------------------------------------------- coverage
    used_idx = np.where(mask)[0]
    tool_z = probe_z[used_idx]
    mean_z = tool_z.mean(axis=0)
    mean_z /= np.linalg.norm(mean_z)
    tilt = np.degrees(np.arccos(np.clip(tool_z @ mean_z, -1, 1)))
    qs = [all_t[i].tool0.rot for i in used_idx]
    max_pair = max((quat_angle_deg(qs[a], qs[b]) for a in range(len(qs)) for b in range(a + 1, len(qs))),
                   default=0.0)
    coverage = {
        "n_used": int(mask.sum()),
        "n_total": len(all_t),
        "below_equator": int(np.sum(elev[used_idx] < 0)),
        "elevation_min_deg": float(elev[used_idx].min()),
        "elevation_max_deg": float(elev[used_idx].max()),
        "tool_axis_spread_deg": float(tilt.max()),
        "max_orientation_difference_deg": float(max_pair),
        "stylus_angle_min_deg": float(stylus_angle[used_idx].min()),
        "stylus_angle_mean_deg": float(stylus_angle[used_idx].mean()),
        "stylus_angle_max_deg": float(stylus_angle[used_idx].max()),
    }

    # -------------------------------------------------------------- quality
    status = "pass"

    def warn(msg: str, level: str = "warn"):
        nonlocal status
        warnings.append(msg)
        if level == "fail" or (level == "warn" and status == "pass"):
            status = level

    if not fit.success:
        warn(f"Optimisation did not converge: {fit.message}", "fail")
    if fit.rms > fitc.max_rms_mm:
        warn(f"RMS residual {fit.rms:.4f} mm exceeds the limit {fitc.max_rms_mm:g} mm.")
    bad_sigma = [f"{n} ±{s:.4f}" for n, s in zip(fit.names, fit.sigma) if s > fitc.max_param_sigma_mm]
    if bad_sigma:
        warn("Large parameter uncertainty (1σ): " + ", ".join(bad_sigma) + " mm.")
    frozen_text = [describe_direction(fit.names, dvec, R_tcp) for dvec in fit.frozen]
    if frozen_text:
        warn("Not determinable from these touches, therefore NOT corrected (kept at the current value): "
             + "; ".join(frozen_text) + ".")
    elif req.mode == "locate" and fit.weakest_sensitivity < 0.15:
        wd = ", ".join(f"{k} {v:+.2f}" for k, v in zip(fit.names, fit.weakest_direction) if abs(v) > 0.2)
        warn(f"Poorly constrained parameter combination ({wd}). Add touches with more varied "
             "contact directions.")
    if req.mode != "locate" and coverage["stylus_angle_max_deg"] < 15:
        warn(f"All touches are made almost along the stylus axis (max. {coverage['stylus_angle_max_deg']:.1f}° "
             "between stylus and contact direction). The TCP perpendicular to the stylus cannot be measured "
             "this way – add touches where the sphere is contacted at 20–60° from the stylus axis.")
    n_out = int(np.sum(outlier & mask))
    if n_out:
        warn(f"{n_out} used touch(es) are flagged as outliers.")
    n_rod = int(np.sum(rod_hit & mask))
    if n_rod:
        warn(f"{n_rod} used touch(es) may have contacted the rod.")
    if free_radius and abs(radius - sph.nominal_effective_radius) > 0.2:
        warn(f"Fitted effective radius {radius:.3f} mm differs from nominal "
             f"{sph.nominal_effective_radius:.3f} mm (sphere + stylus radius).")
    for w in ds.warnings:
        warnings.append("Data: " + w)

    result: dict = {
        "mode": req.mode,
        "radius_mode": req.radius_mode,
        "robust": req.robust,
        "excluded": sorted(excluded),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "status": status,
        "warnings": warnings,
        "fit": fit.as_dict(),
        "radius": radius,
        "radius_sigma": float(fit.sigma[-1]) if free_radius else None,
        "nominal_radius": sph.nominal_effective_radius,
        "center": center.tolist(),
        "center_sigma": fit.sigma[:3].tolist() if req.mode != "tcp" else None,
        "approx_center": list(sph.approx_center),
        "known_center": list(known_center) if known_center is not None else None,
        "coverage": coverage,
        "frozen_directions": frozen_text,
        "touches": touches_out,
        "sphere": {"diameter": sph.diameter_mm, "rod_diameter": sph.rod_diameter_mm,
                   "tip_diameter": sph.probe_tip_diameter_mm},
    }
    if req.mode == "locate":
        result["center_vs_approx_mm"] = float(np.linalg.norm(center - np.asarray(sph.approx_center)))
        if known_center is not None:
            result["center_vs_known_mm"] = float(np.linalg.norm(center - known_center))
            result["center_vs_known"] = (center - known_center).tolist()
    else:
        _add_tcp_output(result, ds, cfg, tcp, fit, req.mode, warn)
        if req.mode == "both" and known_center is not None:
            result["center_vs_known_mm"] = float(np.linalg.norm(center - known_center))
            result["center_vs_known"] = (center - known_center).tolist()
    result["status"] = status
    return result


def _add_tcp_output(result: dict, ds: Dataset, cfg: Config, tcp: np.ndarray, fit, mode: str, warn) -> None:
    # The fit starts from (and its frozen directions keep) the TCP the touches were recorded with.
    current = ds.current_tcp
    delta = tcp - current
    off = 3 if mode == "both" else 0
    result["tcp"] = tcp.tolist()
    result["tcp_sigma"] = fit.sigma[off:off + 3].tolist()
    result["tcp_current"] = current.tolist()
    result["tcp_current_source"] = "recorded with the touches"
    result["tcp_delta"] = delta.tolist()
    result["tcp_delta_norm"] = float(np.linalg.norm(delta))
    if np.linalg.norm(delta) > cfg.fit.max_tcp_correction_mm:
        warn(f"TCP correction {np.linalg.norm(delta):.3f} mm exceeds {cfg.fit.max_tcp_correction_mm:g} mm. "
             "Check the probe before using this value.", "fail")

    name = cfg.rapid.tooldata_name
    trans = ",".join(fmt_num(v, 3) for v in tcp)
    result["rapid_assignment"] = f"{name}.tframe.trans := [{trans}];"
    if ds.tooldata:
        td = ToolData(**{**ds.tooldata.__dict__, "trans": tuple(float(v) for v in tcp)})
        result["rapid_declaration"] = td.to_rapid(name)
        result["rapid_note"] = ("Only tframe.trans is changed; robhold, tframe.rot and tload are copied from "
                                f"'{name}' on the controller.")
    else:
        result["rapid_declaration"] = None
        result["rapid_note"] = (f"The tooldata '{name}' could not be read ({ds.tooldata_error or 'not available'}). "
                                "Update only tframe.trans of the existing declaration.")
