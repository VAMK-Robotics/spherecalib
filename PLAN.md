# SphereCalib – Implementation Plan

Web application (Python backend + browser GUI) that reads sphere-touch data from an
ABB OmniCore / RobotWare 7 controller over RWS 2.0 and

1. **Locates the calibration sphere centre** using the current probe TCP, or
2. **Calculates a corrected probe TCP** when the sphere centre is known exactly.

The application is **read-only** with respect to the controller. It never writes the
TCP (or anything else) through RWS; the corrected `tooldata` is only displayed so that
the user can copy it to the robot by hand. No robot (RAPID) code is part of this plan.

---

## 0. Decisions (answers to §12, 2026-11-11)

* Stylus ball diameter is a user parameter, default **2 mm** (→ `R_eff` = 13.5 mm).
* The robot program **clears the arrays** before each run → unused elements are all-zero
  positions and are dropped.
* Probe tooldata: **`tProbe` in module `CalibData`** (read-only, used for the full declaration).
* **Only the TCP position** is corrected (A4 confirmed).
* Password is stored in **`config.json`** (git-ignored).
* The **simultaneous centre + TCP fit** (§7.4) is a regular third mode.
* About a third of the touches are in the **lower half** of the sphere, so a free-radius
  fit is reasonably conditioned. Fixed radius stays the default, and free radius is
  selectable.

---

## 1. Assumptions (to be confirmed – see §12)

| # | Assumption |
|---|------------|
| A1 | The probe has a spherical tip (ball stylus) of radius `r_tip`, and the probe TCP is at the **centre of the tip ball**. Then, at every touch, the distance from TCP to the sphere centre is `R_eff = 12.5 mm + r_tip` (minus any probe pre-travel). |
| A2 | `pProbe_A{i}` = `CRobT(\Tool:=<probe tool>, \WObj:=wobj0)` and `pTool0_A{i}` = `CRobT(\Tool:=tool0, \WObj:=wobj0)`, captured at the same instant (same touch). Index `i` in both arrays refers to the same touch. |
| A3 | The tool is robot-held (`robhold = TRUE`), single robot, no coordinated external axes / track. wobj0 coincides with world. |
| A4 | Only the **position** part of the TCP (`tframe.trans`) is corrected. A point contact on a sphere carries no information about the tool's orientation, so `tframe.rot`, `tload` and `robhold` are kept as they are. |
| A5 | All units are mm; quaternions are ABB order `[q1,q2,q3,q4] = [w,x,y,z]`. |
| A6 | Arrays have a fixed declared size (e.g. 30). Unused elements are left at their default value (all-zero `trans`, quaternion `[1,0,0,0]`) or are otherwise distinguishable. |

---

## 2. Technology stack

| Layer | Choice | Reason |
|-------|--------|--------|
| Backend | Python 3.11+, **FastAPI** + Uvicorn | Async, simple REST API, auto-generated OpenAPI docs, Pydantic models. |
| RWS client | **httpx** (sync or async) | Session/cookie handling, Basic/Digest auth, TLS options. |
| Math | **NumPy**, **SciPy** (`scipy.optimize.least_squares`, `scipy.spatial.transform.Rotation`) | Robust non-linear least squares, quaternion handling. |
| Config | Pydantic model ↔ `config.json` | Validated, auto-saved on change. |
| Frontend | Static HTML + vanilla JS (or Alpine.js) served by FastAPI, **Plotly.js** for 3D and residual charts | No build step, easy to deploy on a shop-floor PC. |
| Tests | pytest, synthetic data generator, mocked RWS (respx) | Math verified without a robot. |
| Packaging | `pyproject.toml`, run with `python -m spherecalib` (optional PyInstaller exe later) | |

*Alternative:* if the team prefers pure Python for the GUI, **NiceGUI** could replace the
HTML/JS frontend. I recommend FastAPI + plain JS because it keeps the calculation core
cleanly separated from the GUI and makes the API testable on its own.

---

## 3. Project structure

```
spherecalib/
├── PLAN.md
├── README.md
├── pyproject.toml
├── config.example.json          # committed; real config.json is git-ignored
├── src/spherecalib/
│   ├── __main__.py              # starts uvicorn, opens browser
│   ├── app.py                   # FastAPI app, routes, static files
│   ├── config.py                # Pydantic Config model, load/save
│   ├── rws/
│   │   ├── client.py            # RWS 2.0 session, login/logout, GET helpers
│   │   └── rapid_parser.py      # parse RAPID value strings (robtarget, arrays, tooldata)
│   ├── model/
│   │   ├── types.py             # Pose, Touch, ToolData, results dataclasses
│   │   ├── transforms.py        # quaternion <-> matrix, pose composition
│   │   └── validation.py        # empty-element filtering, consistency checks, outliers
│   ├── calc/
│   │   ├── sphere_fit.py        # Mode 1: locate sphere centre
│   │   ├── tcp_fit.py           # Mode 2: TCP correction
│   │   └── stats.py             # residuals, covariance, conditioning, diagnostics
│   ├── storage.py               # result history (JSON per run)
│   └── static/
│       ├── index.html           # Calibration page
│       ├── settings.html        # Controller / RAPID settings page
│       ├── app.js
│       └── style.css
├── results/                     # git-ignored, one JSON per calibration run
└── tests/
    ├── synthetic.py             # generate touch data from known centre/TCP + noise
    ├── test_rapid_parser.py
    ├── test_sphere_fit.py
    ├── test_tcp_fit.py
    └── test_rws_client.py       # against mocked HTTP responses
```

---

## 4. Configuration (Settings page → `config.json`)

Saved automatically whenever a field changes on the Settings page (debounced PUT to the
backend, which validates and writes the file atomically: write temp file → rename).

```json
{
  "controller": {
    "ip": "192.168.125.1",
    "http_port": 80,
    "https_port": 443,
    "use_https": true,
    "verify_tls": false,
    "username": "Default User",
    "password": "robotics",
    "timeout_s": 5
  },
  "rapid": {
    "task": "T_ROB1",
    "module": "SphereCalib",
    "probe_array": "pProbe_A",
    "tool0_array": "pTool0_A",
    "tooldata_name": "tProbe",
    "tooldata_module": "SphereCalib",
    "count_variable": ""
  },
  "sphere": {
    "diameter_mm": 25.0,
    "rod_diameter_mm": 10.0,
    "probe_tip_diameter_mm": 2.0,
    "approx_center": [0.0, 0.0, 0.0],
    "known_center": null,
    "effective_radius_mm": null
  },
  "fit": {
    "outlier_threshold_sigma": 3.0,
    "max_tcp_correction_mm": 5.0,
    "approx_center_tolerance_mm": 20.0
  }
}
```

* `tooldata_name` / `tooldata_module` – optional; used to read the current probe tooldata
  (read-only) so the full corrected `tooldata` (incl. `tload`) can be printed.
* `count_variable` – optional name of a `num` holding the number of valid touches (if
  such a variable exists; otherwise empty elements are filtered automatically, A6).
* `known_center`, `effective_radius_mm` – written by the app when the user accepts a
  Mode 1 result, so Mode 2 can use them. They can also be typed in manually.
* **Credentials:** `config.json` is git-ignored. Optionally the password can be stored in
  the OS credential store with the `keyring` package instead of plain text (see §12, Q8).
* A "Test connection" button performs a login + reads the RobotWare version and checks that
  the task, module and variables exist.

---

## 5. RWS 2.0 communication

All calls are **GET** (read-only). No mastership is required for reading RAPID data.
Endpoints below must be verified against the RWS 2.0 documentation
(https://developercenter.robotstudio.com/api/RWS) and a RobotStudio virtual controller
during implementation.

| Purpose | Request (RWS 2.0) |
|---------|-------------------|
| Login / test | `GET /rw/system` (Basic auth) → stores session cookies (`-http-session-`, `ABBCX`) |
| RobotWare info | `GET /rw/system` |
| Symbol exists / dims | `GET /rw/rapid/symbol/RAPID/{task}/{module}/{name}/properties` |
| Read array | `GET /rw/rapid/symbol/RAPID/{task}/{module}/{name}/data` |
| Read tooldata | `GET /rw/rapid/symbol/RAPID/{task}/{module}/{tool}/data` |
| Read count (opt.) | `GET /rw/rapid/symbol/RAPID/{task}/{module}/{count}/data` |
| Logout | `GET /logout` |

Implementation details:

* Headers: `Accept: application/hal+json;v=2.0`.
* **HTTPS by default** (OmniCore RWS 2.0 uses HTTPS, port 443). HTTP port kept in the
  config for virtual controllers / special setups. TLS verification is configurable
  (OmniCore ships a self-signed certificate); optionally pin the controller certificate.
* One `httpx.Client` per backend process; session cookies are reused between requests,
  because OmniCore limits the number of concurrent RWS sessions. Re-login automatically
  on 401; explicit logout on shutdown.
* If reading a whole array in one request turns out to be too large / truncated, fall
  back to reading elements one by one (`.../{name}{i}/data` or the documented array-index
  syntax – to be verified).
* Network note for the user (README): the PC must be on the controller's WAN or MGMT
  port, and RWS must be enabled for that port in the OmniCore firewall settings.
* Optional later: RWS WebSocket subscription on the array to auto-refresh the GUI when
  the robot program updates the data. First version: a manual **"Read data from robot"**
  button.

### RAPID value parser (`rapid_parser.py`)

RWS returns RAPID values as strings, e.g.
`[[[512.3,10.1,700.0],[0.7071,0,0.7071,0],[0,0,0,0],[9E+09,9E+09,9E+09,9E+09,9E+09,9E+09]], ...]`.

* Small recursive-descent parser for nested `[...]`, numbers (incl. `9E+09`),
  `TRUE/FALSE`.
* Typed conversion to `RobTarget(trans, rot, robconf, extax)` and
  `ToolData(robhold, tframe, tload)`.
* Unit-tested with real strings captured from a virtual controller.

---

## 6. Data pipeline

1. Read `pProbe_A`, `pTool0_A` (and optional count variable, tooldata).
2. **Pairing & filtering**
   * Arrays must be equal length; pair by index.
   * Drop default / empty elements (A6) or use only the first `count` elements.
   * Normalise quaternions; reject elements with invalid quaternions.
   * Drop touches farther than `approx_center_tolerance_mm` from the expected surface
     distance relative to `approx_center` (catches stale data and wrong touches).
3. **Consistency check of the current TCP.** For every touch compute the TCP implied by
   the two poses:
   `tcp_i = R_tool0,iᵀ · (p_probe,i − t_tool0,i)`, `q_tcp,i = q_tool0,i⁻¹ ⊗ q_probe,i`.
   All `tcp_i` must be identical (spread < ~0.01 mm). This proves the arrays belong
   together and gives the *current* TCP even without reading the tooldata. If the tooldata
   is read as well, it is compared against this value.
4. **Rod-contact check.** The rod (Ø10) joins the sphere at 11.46 mm below the centre.
   Touches whose tip-centre position lies in the zone where the stylus can contact the
   rod (low elevation angle relative to the sphere centre, computed from `r_tip`) are
   flagged as suspicious.
5. Run Mode 1 or Mode 2 fit (§7).
6. **Outlier handling:** points with |residual| > `outlier_threshold_sigma` × robust σ
   (MAD-based) are flagged; the user can include/exclude individual touches in the GUI
   and recompute without re-reading the robot.
7. Save the run (raw data, settings, result, diagnostics) to `results/YYYYMMDD_HHMMSS_<mode>.json`.

---

## 7. Calculation methods

Notation: `c` sphere centre (wobj0), `R_eff` distance from TCP to sphere centre at contact
(`= D_sphere/2 + r_tip`, nominal 12.5 mm + r_tip), touch `i` with tool0 pose
`(R_i, t_i)` and probe TCP position `p_i`.

### 7.1 Mode 1 – Locate sphere centre (current TCP assumed correct)

Unknowns: `c` (3), optionally `R_eff` (1).

* Residual: `e_i(c) = ‖p_i − c‖ − R_eff`.
* Initial guess: algebraic (linear) sphere fit; fallback to the approximate centre
  from the GUI. Final solution with `scipy.optimize.least_squares` (Levenberg–Marquardt,
  optional robust loss `soft_l1`).
* Two variants selectable in the GUI:
  * **Fixed radius** (default): `R_eff` from nominal sphere + tip radius (or the stored
    effective radius). Best conditioned, because the touches only cover the upper part
    of the sphere (a spherical cap), where centre-height and radius are strongly
    correlated.
  * **Free radius**: also fits `R_eff`. Reported as a diagnostic (e.g. probe pre-travel);
    the user may store it as `effective_radius_mm` for Mode 2.
* Sanity: distance between fitted `c` and `approx_center` shown; warning if large.

### 7.2 Mode 2 – TCP correction (sphere centre known exactly)

Unknowns: TCP position in the flange frame `x` (3), optionally `R_eff` (1).

* Residual: `e_i(x) = ‖R_i·x + t_i − c‖ − R_eff`  (tool0 poses only; the probe
  array is used for the initial guess and consistency check).
* Initial guess: current TCP from §6 step 3.
* Solved with `least_squares` as above.
* Output: corrected `tframe.trans`, correction vector `Δ = x − x_current` and `‖Δ‖`
  (in the flange/tool0 frame); warning if `‖Δ‖ > max_tcp_correction_mm`.
* Orientation diversity is essential: each touch constrains `x` only along the contact
  direction expressed in the flange frame, `n_i = R_iᵀ·(p_i − c)/‖p_i − c‖`. The app
  computes the singular values of the stacked `n_i` and warns if any direction is poorly
  constrained (typical: if all touches are made along the tool axis, an error in `R_eff`
  goes directly into the TCP z-component).

### 7.3 Diagnostics (both modes)

* Residual per touch, RMS, max, robust σ.
* Parameter covariance `σ²·(JᵀJ)⁻¹` → 1σ uncertainty per parameter (x, y, z, R).
* Condition number of `J` and the weakest direction.
* Coverage: elevation/azimuth of contact points on the sphere, spread of tool orientations.
* Pass/warn/fail traffic-light based on thresholds (RMS, uncertainty, correction size).

### 7.4 Suggested extra mode (optional): simultaneous fit

With sufficiently varied orientations both `c` and `x` (6 unknowns) can be solved from the
same data set (`‖R_i·x + t_i − c‖ = R_eff`). This is useful as a **diagnostic** — it shows
whether the probe has changed independently of a previously stored sphere centre — and to
bootstrap the system the first time when no reference TCP exists. I suggest adding it as a
third, "advanced" option after Modes 1 and 2 work.

---

## 8. Output to the user

* **Mode 1:** sphere centre `[x, y, z]` in wobj0 with uncertainty, fitted radius (if free),
  residuals. Button **"Use as known sphere centre"** stores it in the config for Mode 2.
* **Mode 2:** a copy-ready RAPID declaration, e.g.

  ```
  PERS tooldata tProbe:=[TRUE,[[12.345,-0.512,215.873],[1,0,0,0]],[0.5,[0,0,80],[1,0,0,0],0,0,0]];
  ```

  * Translation = corrected values (3 decimals); `rot`, `tload`, `robhold` copied from the
    controller's current tooldata (if read) or from the arrays (rot only, with a note that
    `tload` must be kept from the existing declaration).
  * Old vs new TCP table and `Δ`. **Copy** button. Clearly states that the app did not
    change anything on the robot.

---

## 9. GUI

### Page 1 – Calibration (`index.html`)

* Connection status indicator (controller name, RW version, last read time).
* Inputs:
  * Approximate sphere centre X/Y/Z (wobj0, mm).
  * Mode selector: **Locate sphere centre** / **Correct TCP** (/ Simultaneous, later).
  * Known sphere centre X/Y/Z (Mode 2; prefilled from config).
  * Radius option: fixed / free; probe tip diameter.
* Buttons: **Read data from robot**, **Calculate**, **Save result**.
* Results panel: numerical results, quality indicator, warnings, RAPID output with copy button.
* **3D view** (Plotly): sphere (Ø25) and rod (Ø10) at the fitted/known centre, touch
  points coloured by residual, contact normals, optional tool0 frames / probe axis per
  touch, approximate centre marker. Excluded touches shown greyed out.
* **Residual chart:** bar chart of residual per touch index; click a bar or a point in the
  3D view to toggle exclusion.
* Touch table: index, TCP position, tool orientation (Euler angles for readability),
  residual, flags (outlier / rod-contact / empty).
* History list of previous runs (from `results/`), with a trend of the TCP over time —
  useful to see how the probe drifts.

### Page 2 – Settings (`settings.html`)

* Controller: IP, HTTP port, HTTPS port, protocol, verify TLS, username, password.
* RAPID: task, module, probe array, tool0 array, tooldata name/module, optional count variable.
* Sphere: diameter, rod diameter, probe tip diameter, thresholds.
* Auto-save with "Saved ✓" feedback; **Test connection** button with per-item result
  (login OK, task found, module found, each variable found + type + dimension).

### Backend API

| Method | Path | Description |
|--------|------|-------------|
| GET/PUT | `/api/config` | Read / update (auto-save) configuration (password masked on GET) |
| POST | `/api/connection/test` | Login and check symbols |
| POST | `/api/data/read` | Read arrays (+tooldata) from controller, return touches + flags |
| POST | `/api/calc/locate` | Mode 1 on the current data set (with excluded indices) |
| POST | `/api/calc/tcp` | Mode 2 |
| GET | `/api/results`, `/api/results/{id}` | History |

The backend binds to `127.0.0.1` by default (configurable) since it holds controller
credentials.

---

## 10. Testing & verification

1. **Synthetic tests:** generate 20–30 tool0 poses around a known centre with a known TCP,
   compute probe targets, add noise (0.01–0.05 mm) and outliers; verify Modes 1, 2 and the
   simultaneous fit recover the true values within tolerance; verify degenerate
   orientation sets are detected.
2. **Parser tests** with real RWS response strings.
3. **RWS client tests** with mocked responses (login, 401 re-login, missing symbol, timeout).
4. **Virtual controller:** RobotStudio with an OmniCore RW7 VC, module containing the two
   arrays filled with test values → end-to-end read and calculation.
5. **Real cell:** run with the reference probe, repeat 3×, check repeatability of the
   sphere centre; deliberately offset the TCP by a known amount in RAPID and verify that
   Mode 2 recovers the offset.

---

## 11. Milestones

1. Project skeleton, config model, settings page with auto-save.
2. RWS client + RAPID parser + "Test connection" (verified against VC).
3. Data pipeline: read, pair, filter, consistency check, touch table.
4. Mode 1 + diagnostics + 3D/residual visualisation.
5. Mode 2 + tooldata output.
6. Outlier exclusion, result history, warnings/thresholds.
7. (Optional) Simultaneous fit, WebSocket auto-refresh, packaging as an executable.

---

## 12. Open questions

1. **Probe tip:** What is the stylus ball diameter, and is the probe TCP defined at the
   ball centre (A1)? If the TCP is defined elsewhere (e.g. at the tip's front surface), the
   distance model must change.
2. **Probe type / touch detection:** Is it a touch-trigger probe used with `SearchL` (or
   similar)? Is the approach speed constant? Pre-travel shifts the effective radius, which
   is why the plan supports a fitted/stored effective radius.
3. **Valid entries:** What is the declared array size, and how can unused / stale elements
   be recognised? Are the arrays cleared before each measurement run? Is there (or could
   there be) a counter variable?
4. **Current tooldata:** Which `tooldata` variable (name and module) does the probe use?
   Reading it allows printing a complete declaration including `tload`.
5. **Orientation:** Confirm that only the TCP translation needs correcting (A4).
6. **Source of the "exact" sphere centre in Mode 2:** always from a Mode 1 run with a
   reference/verified probe, or also measured by other means (e.g. laser tracker)? This
   affects whether the stored centre and effective radius should be bound together.
7. **System layout:** single robot task (`T_ROB1`), no MultiMove, track or positioner?
   Is wobj0 = world, and is the sphere fixed relative to the robot base?
8. **Credentials:** Is storing the password in plain text in `config.json` acceptable, or
   should the OS credential store (`keyring`) be used? Dedicated RWS user with read-only
   grants recommended.
9. **Deployment:** Runs on a single local PC/laptop for one user, or on a shared server
   accessed by several users? (Affects bind address, auth to the GUI, concurrent sessions.)
10. **Accuracy targets:** What correction size and residual levels are acceptable? Used for
    the pass/warn/fail thresholds.

## 13. Suggestions (things I would do slightly differently / additionally)

* **Simultaneous centre + TCP fit** as a third, diagnostic mode (§7.4).
* **Fixed radius by default**, since all touches lie on the upper cap of the sphere (the
  rod blocks the lower part), which makes a free-radius fit poorly conditioned.
* **Result history** with TCP trend plot to monitor probe bending over time and to
  decide when the probe should be replaced instead of corrected.
* **Read-only RWS user** on the controller so the application technically cannot change
  anything, not just by design.
* A **counter (or timestamp) variable** in the RAPID module would make detection of valid
  and fresh data much more reliable than heuristics — if adding it to the robot program
  is an option.
