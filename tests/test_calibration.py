import numpy as np
import pytest

from spherecalib.calc.calibrate import CalcRequest, CalibrationError, rod_clearance, run_calibration
from spherecalib.calc.sphere_fit import algebraic_sphere_fit, locate_center
from spherecalib.config import Config
from spherecalib.model.dataset import build_dataset
from spherecalib.synthetic import generate

CENTER = np.array([812.3, -45.6, 402.1])
CURRENT = np.array([1.0, -0.5, 180.0])
TRUE = CURRENT + np.array([0.3, -0.2, 0.6])


def make(cfg: Config, **kw):
    probe, tool0, td = generate(center=CENTER, true_tcp=kw.pop("true_tcp", TRUE), current_tcp=CURRENT, **kw)
    return build_dataset(
        probe, tool0, approx_center=CENTER + 3, effective_radius=cfg.sphere.effective_radius,
        approx_tolerance_mm=cfg.fit.approx_center_tolerance_mm,
        tcp_tolerance_mm=cfg.fit.tcp_consistency_tolerance_mm, source="test", read_time="now", tooldata=td,
    )


@pytest.fixture
def cfg():
    c = Config()
    c.sphere.approx_center = list(CENTER + 3)
    return c


def test_algebraic_fit_exact():
    rng = np.random.default_rng(0)
    d = rng.normal(size=(20, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    c, r = algebraic_sphere_fit(CENTER + 13.5 * d)
    assert np.allclose(c, CENTER) and r == pytest.approx(13.5)


@pytest.mark.parametrize("radius", [13.5, None])
def test_locate_center_noise(radius):
    rng = np.random.default_rng(1)
    d = rng.normal(size=(25, 3))
    d /= np.linalg.norm(d, axis=1)[:, None]
    pts = CENTER + 13.5 * d + rng.normal(scale=0.01, size=(25, 3))
    fit = locate_center(pts, radius, CENTER + 2)
    assert np.linalg.norm(fit.params[:3] - CENTER) < 0.02
    assert np.all(fit.sigma < 0.02)


def test_dataset_filters_empty_and_derives_tcp(cfg):
    ds = make(cfg, n=24)
    assert len(ds.touches) == 24 and ds.empty_count == 6
    assert np.allclose(ds.current_tcp, CURRENT, atol=1e-9)
    assert ds.tcp_spread_mm < 1e-6
    assert not ds.default_excluded


def test_mode_locate_with_correct_tcp(cfg):
    ds = make(cfg, true_tcp=CURRENT)
    res = run_calibration(ds, cfg, CalcRequest(mode="locate"))
    assert np.linalg.norm(np.array(res["center"]) - CENTER) < 0.02
    assert res["status"] == "pass"
    assert res["coverage"]["below_equator"] >= 7


def test_mode_tcp_recovers_true_tcp(cfg):
    ds = make(cfg)
    cfg.sphere.known_center = list(CENTER)
    res = run_calibration(ds, cfg, CalcRequest(mode="tcp"))
    assert np.linalg.norm(np.array(res["tcp"]) - TRUE) < 0.03
    assert np.allclose(res["tcp_delta"], TRUE - CURRENT, atol=0.03)
    assert res["rapid_declaration"].startswith("PERS tooldata tProbe:=[TRUE,[[")
    assert "tProbe.tframe.trans := [" in res["rapid_assignment"]


def test_mode_tcp_requires_known_center(cfg):
    ds = make(cfg)
    with pytest.raises(CalibrationError):
        run_calibration(ds, cfg, CalcRequest(mode="tcp"))


@pytest.mark.parametrize("radius_mode", ["fixed", "free"])
def test_mode_both_recovers_center_and_tcp(cfg, radius_mode):
    ds = make(cfg, n=30, noise_mm=0.005)
    res = run_calibration(ds, cfg, CalcRequest(mode="both", radius_mode=radius_mode))
    assert np.linalg.norm(np.array(res["center"]) - CENTER) < 0.05
    assert np.linalg.norm(np.array(res["tcp"]) - TRUE) < 0.05
    if radius_mode == "free":
        assert res["radius"] == pytest.approx(13.5, abs=0.05)


def test_outlier_flagged_and_exclusion(cfg):
    ds = make(cfg, outliers=1)
    cfg.sphere.known_center = list(CENTER)
    res = run_calibration(ds, cfg, CalcRequest(mode="tcp"))
    flagged = [t["index"] for t in res["touches"] if "outlier" in t["flags"]]
    assert flagged == [1]
    res2 = run_calibration(ds, cfg, CalcRequest(mode="tcp", excluded=[1]))
    assert res2["fit"]["rms"] < res["fit"]["rms"]
    assert np.linalg.norm(np.array(res2["tcp"]) - TRUE) < 0.03


def test_degenerate_orientations_warn(cfg):
    ds = make(cfg, tilt_deg=0.5, n=20)
    # Same tool orientation everywhere -> centre and TCP cannot be separated.
    for t in ds.touches:
        t.tool0.rot = ds.touches[0].tool0.rot
    res = run_calibration(ds, cfg, CalcRequest(mode="both"))
    assert res["status"] != "pass"


RY38 = (float(np.cos(np.radians(19))), 0.0, float(np.sin(np.radians(19))), 0.0)  # Rx=0, Ry=38, Rz=0
CUR38 = np.array([110.0, 0.0, 190.0])
TRUE38 = CUR38 + np.array([0.3, -0.2, 0.6])


def make38(cfg, **kw):
    probe, tool0, td = generate(center=CENTER, true_tcp=TRUE38, current_tcp=CUR38, tcp_rot=RY38, **kw)
    return build_dataset(
        probe, tool0, approx_center=CENTER, effective_radius=cfg.sphere.effective_radius,
        approx_tolerance_mm=20, tcp_tolerance_mm=0.05, source="test", read_time="now", tooldata=td)


@pytest.mark.parametrize("mode", ["tcp", "both"])
def test_rotated_tool_recovers_tcp(cfg, mode):
    """tProbe rotated Ry=38° relative to tool0: tframe.trans must still be recovered exactly."""
    cfg.sphere.known_center = list(CENTER)
    ds = make38(cfg, n=30, noise_mm=0.005)
    assert np.allclose(ds.current_tcp, CUR38, atol=1e-9)
    res = run_calibration(ds, cfg, CalcRequest(mode=mode))
    assert np.linalg.norm(np.array(res["tcp"]) - TRUE38) < 0.05
    assert "[[110.3" in res["rapid_declaration"] and "[0.945518576,0,0.325568154,0]" in res["rapid_declaration"]


@pytest.mark.parametrize("radius_mode", ["fixed", "free"])
def test_axial_touches_do_not_run_away(cfg, radius_mode):
    """All touches along the stylus axis: the lateral TCP is unobservable and must stay unchanged."""
    cfg.sphere.known_center = list(CENTER)
    ds = make38(cfg, tilt_deg=0, approach_bias=0)
    res = run_calibration(ds, cfg, CalcRequest(mode="tcp", radius_mode=radius_mode))
    assert res["tcp_delta_norm"] < 1.0
    assert res["frozen_directions"]
    assert res["coverage"]["stylus_angle_max_deg"] < 3  # ~1° from the uncorrected lateral TCP error
    assert res["status"] != "pass"
    if radius_mode == "fixed":
        # The component along the stylus is still corrected.
        z_probe = np.array([np.sin(np.radians(38)), 0, np.cos(np.radians(38))])
        assert np.dot(res["tcp_delta"], z_probe) == pytest.approx(np.dot(TRUE38 - CUR38, z_probe), abs=0.03)


def test_rod_clearance():
    c = np.zeros(3)
    straight_down = np.array([[0, 0, -13.5]])
    side = np.array([[13.5, 0, 0]])
    assert rod_clearance(straight_down, c, 12.5, 5, 1)[0] < 0
    assert rod_clearance(side, c, 12.5, 5, 1)[0] > 5


def test_large_correction_fails(cfg):
    ds = make(cfg, true_tcp=CURRENT + np.array([0, 0, 8.0]))
    cfg.sphere.known_center = list(CENTER)
    cfg.fit.approx_center_tolerance_mm = 50
    res = run_calibration(ds, cfg, CalcRequest(mode="tcp"))
    assert res["status"] == "fail"
