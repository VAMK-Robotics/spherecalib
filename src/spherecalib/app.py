"""FastAPI application: REST API + static web GUI."""

from __future__ import annotations

import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from .calc.calibrate import CalcRequest, CalibrationError, run_calibration
from .config import Config, ConfigStore
from .model.dataset import Dataset, build_dataset
from .rws.client import RwsClient, RwsError
from .rws.rapid_parser import RapidParseError, parse_robtarget_array, parse_tooldata
from .storage import ResultStore
from . import synthetic

STATIC_DIR = Path(__file__).parent / "static"


class CalcBody(BaseModel):
    mode: str = "locate"
    radius_mode: str = "fixed"
    excluded: list[int] = []
    robust: bool = False


class DemoBody(BaseModel):
    n: int = 25
    noise_mm: float = 0.01
    tcp_error: list[float] = [0.3, -0.2, 0.6]
    outliers: int = 1
    seed: int | None = None


class AppState:
    def __init__(self, config_path: Path, results_dir: Path):
        self.config_store = ConfigStore(config_path)
        self.results = ResultStore(results_dir)
        self.dataset: Dataset | None = None
        self.last_result: dict | None = None
        self.lock = threading.Lock()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def dataset_from_raw(raw: dict, cfg: Config) -> Dataset:
    """Parse raw RAPID strings (as read from the controller) into a data set."""
    try:
        probe = parse_robtarget_array(raw["probe"])
        tool0 = parse_robtarget_array(raw["tool0"])
    except RapidParseError as exc:
        raise HTTPException(502, f"Could not parse robtarget arrays: {exc}") from exc
    tooldata, td_err = None, raw.get("tooldata_error")
    if raw.get("tooldata"):
        try:
            tooldata = parse_tooldata(raw["tooldata"])
        except RapidParseError as exc:
            td_err = f"parse error: {exc}"
    ds = build_dataset(
        probe, tool0,
        approx_center=cfg.sphere.approx_center,
        effective_radius=cfg.sphere.effective_radius,
        approx_tolerance_mm=cfg.fit.approx_center_tolerance_mm,
        tcp_tolerance_mm=cfg.fit.tcp_consistency_tolerance_mm,
        source=raw.get("source", "robot"),
        read_time=raw.get("read_time", _now()),
        tooldata=tooldata,
    )
    ds.tooldata_error = td_err
    ds.controller_info = raw.get("controller_info", {})
    ds.demo_truth = raw.get("demo_truth")
    ds.raw = raw
    return ds


def _read_array(rws: RwsClient, task: str, module: str, name: str) -> str:
    text = rws.read_symbol(task, module, name)
    try:
        parse_robtarget_array(text)
        return text
    except RapidParseError:
        pass
    # Fallback: the value may be truncated for large arrays -> read element by element.
    props = rws.symbol_properties(task, module, name)
    dim = str(props.get("dim", "")).strip().strip("[]").split(",")[0].strip()
    if not dim.isdigit():
        raise RwsError(f"Could not parse '{name}' and its dimension is unknown")
    elems = [rws.read_array_element(task, module, name, i) for i in range(1, int(dim) + 1)]
    return "[" + ",".join(elems) + "]"


def _mask_config(cfg: Config) -> dict:
    d = cfg.model_dump()
    d["controller"]["password_set"] = bool(cfg.controller.password)
    d["controller"]["password"] = ""
    return d


def create_app(config_path: str | Path = "config.json", results_dir: str | Path = "results") -> FastAPI:
    state = AppState(Path(config_path), Path(results_dir))
    app = FastAPI(title="SphereCalib", version="0.1.0")
    app.state.sc = state

    # ------------------------------------------------------------ static / pages
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/settings", include_in_schema=False)
    def settings_page():
        return FileResponse(STATIC_DIR / "settings.html")

    @app.get("/vendor/plotly.min.js", include_in_schema=False)
    def plotly_js():
        # Frozen builds ship the file in static/vendor/ (copied at build time) so the
        # whole plotly Python package does not need to be bundled.
        vendored = STATIC_DIR / "vendor" / "plotly.min.js"
        if vendored.exists():
            path = vendored
        else:
            import plotly
            path = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
        return FileResponse(path, media_type="application/javascript")

    # -------------------------------------------------------------------- config
    @app.get("/api/config")
    def get_config():
        return _mask_config(state.config_store.config)

    @app.put("/api/config")
    def put_config(partial: dict[str, Any] = Body(...)):
        ctrl = partial.get("controller")
        if isinstance(ctrl, dict):
            ctrl.pop("password_set", None)
            if not ctrl.get("password"):
                ctrl.pop("password", None)  # empty = keep the stored password
        try:
            cfg = state.config_store.update(partial)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc
        return _mask_config(cfg)

    # ---------------------------------------------------------------- controller
    @app.post("/api/connection/test")
    def test_connection():
        cfg = state.config_store.config
        r = cfg.rapid
        checks: list[dict] = []
        try:
            with RwsClient(cfg.controller) as rws:
                info = rws.system_info()
                checks.append({"item": "Login / system", "ok": True,
                               "detail": f"{info.get('name', '?')} – RobotWare {info.get('rwversion', '?')}"})
                for label, mod, name in (
                    ("Probe array", r.module, r.probe_array),
                    ("tool0 array", r.module, r.tool0_array),
                    ("Probe tooldata", r.tooldata_module, r.tooldata_name),
                ):
                    try:
                        props = rws.symbol_properties(r.task, mod, name)
                        detail = ", ".join(f"{k}={v}" for k, v in props.items()
                                           if not k.startswith("_") and isinstance(v, (str, int, float)))
                        checks.append({"item": f"{label} {r.task}/{mod}/{name}", "ok": True, "detail": detail})
                    except RwsError as exc:
                        checks.append({"item": f"{label} {r.task}/{mod}/{name}", "ok": False, "detail": str(exc)})
        except RwsError as exc:
            checks.append({"item": "Login / system", "ok": False, "detail": str(exc)})
        return {"ok": all(c["ok"] for c in checks), "checks": checks}

    # ---------------------------------------------------------------------- data
    @app.post("/api/data/read")
    def read_data():
        cfg = state.config_store.config
        r = cfg.rapid
        raw: dict[str, Any] = {"source": "robot", "read_time": _now()}
        try:
            with RwsClient(cfg.controller) as rws:
                try:
                    raw["controller_info"] = rws.system_info()
                except RwsError:
                    raw["controller_info"] = {}
                raw["probe"] = _read_array(rws, r.task, r.module, r.probe_array)
                raw["tool0"] = _read_array(rws, r.task, r.module, r.tool0_array)
                try:
                    raw["tooldata"] = rws.read_symbol(r.task, r.tooldata_module, r.tooldata_name)
                except RwsError as exc:
                    raw["tooldata"] = None
                    raw["tooldata_error"] = str(exc)
        except RwsError as exc:
            raise HTTPException(502, str(exc)) from exc
        ds = dataset_from_raw(raw, cfg)
        with state.lock:
            state.dataset, state.last_result = ds, None
        return ds.summary()

    @app.post("/api/data/demo")
    def demo_data(body: DemoBody = Body(default_factory=DemoBody)):
        cfg = state.config_store.config
        import numpy as np
        rng = np.random.default_rng(body.seed)
        sph = cfg.sphere
        center = np.asarray(sph.approx_center, float) + rng.normal(scale=1.5, size=3)
        current = np.array([110.0, 0.0, 190.0])
        true_tcp = current + np.asarray(body.tcp_error, float)
        ry38 = (float(np.cos(np.radians(19))), 0.0, float(np.sin(np.radians(19))), 0.0)
        probe, tool0, td = synthetic.generate(
            center=center, true_tcp=true_tcp, current_tcp=current, tcp_rot=ry38, sphere_d=sph.diameter_mm,
            rod_d=sph.rod_diameter_mm, tip_d=sph.probe_tip_diameter_mm, n=body.n,
            noise_mm=body.noise_mm, outliers=body.outliers, seed=int(rng.integers(1 << 31)),
        )
        raw = {
            "source": "demo", "read_time": _now(),
            "controller_info": {"name": "Demo data (synthetic)"},
            "probe": synthetic.to_rapid_array(probe),
            "tool0": synthetic.to_rapid_array(tool0),
            "tooldata": td.to_rapid(),
            "demo_truth": {"center": center.tolist(), "tcp": true_tcp.tolist(),
                           "outlier_indices": list(range(1, body.outliers + 1))},
        }
        ds = dataset_from_raw(raw, cfg)
        with state.lock:
            state.dataset, state.last_result = ds, None
        return ds.summary()

    @app.get("/api/data")
    def get_data():
        if state.dataset is None:
            raise HTTPException(404, "No data loaded")
        return state.dataset.summary()

    @app.post("/api/data/reprocess")
    def reprocess():
        """Re-run filtering after the approximate centre or tolerances changed."""
        if state.dataset is None:
            raise HTTPException(404, "No data loaded")
        ds = dataset_from_raw(state.dataset.raw, state.config_store.config)
        with state.lock:
            state.dataset = ds
        return ds.summary()

    # ---------------------------------------------------------------- calculate
    @app.post("/api/calc")
    def calculate(body: CalcBody):
        if state.dataset is None:
            raise HTTPException(400, "Read data from the robot first")
        cfg = state.config_store.config
        try:
            result = run_calibration(state.dataset, cfg, CalcRequest(**body.model_dump()))
        except CalibrationError as exc:
            raise HTTPException(400, str(exc)) from exc
        with state.lock:
            state.last_result = result
        return result

    # ----------------------------------------------------------------- results
    @app.post("/api/results")
    def save_result():
        if state.last_result is None or state.dataset is None:
            raise HTTPException(400, "Nothing to save – calculate first")
        rid = state.results.save(state.last_result, state.dataset.summary(), state.dataset.raw)
        return {"id": rid}

    @app.get("/api/results")
    def list_results():
        return state.results.list()

    @app.get("/api/results/{rid}")
    def get_result(rid: str):
        try:
            return state.results.load(rid)["result"]
        except (FileNotFoundError, KeyError) as exc:
            raise HTTPException(404, "Result not found") from exc

    @app.post("/api/results/{rid}/load")
    def load_result(rid: str):
        try:
            saved = state.results.load(rid)
        except (FileNotFoundError, KeyError) as exc:
            raise HTTPException(404, "Result not found") from exc
        raw = dict(saved["raw"])
        raw["source"] = f"history ({rid})"
        ds = dataset_from_raw(raw, state.config_store.config)
        with state.lock:
            state.dataset, state.last_result = ds, saved["result"]
        return {"dataset": ds.summary(), "result": saved["result"]}

    return app
