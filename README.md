# SphereCalib

Web application for an ABB OmniCore (RobotWare 7) robot with a touch probe and a Ø25 mm
calibration sphere on a Ø10 mm rod. It reads the touch data over **RWS 2.0** and

1. **Locate sphere centre** – fits the sphere centre using the current probe TCP (`pProbe_A`).
2. **Correct probe TCP** – with the sphere centre known exactly, fits the TCP position in the
   flange frame from the tool0 poses (`pTool0_A`).
3. **Fit centre and TCP together** – solves both at once (requires varied tool orientations).

The application is **read-only**: it never writes to the controller. The corrected `tooldata`
is shown as RAPID text to be copied to the robot manually. Only the TCP position
(`tframe.trans`) is corrected; `robhold`, `tframe.rot` and `tload` are copied from the
controller's `tProbe`.

## Installation

Requires Python 3.11+.

```
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux: source .venv/bin/activate)
pip install -e .[dev]
```

## Running

```
python -m spherecalib            # opens http://127.0.0.1:8000/
python -m spherecalib --port 8080 --config my_config.json --no-browser
```

The server binds to `127.0.0.1` by default, because `config.json` holds the controller
credentials. Use `--host 0.0.0.0` only on a trusted network.

* **Settings page** – controller IP, HTTP/HTTPS ports, protocol, credentials, task/module/variable
  names, sphere/stylus geometry and limits. Every change is saved to `config.json`
  immediately. *Test connection* checks login and that all RAPID symbols exist.
* **Calibration page** – read data from the robot (or generate *Demo data*), set the approximate
  centre, pick a mode, calculate. Touches can be excluded by clicking a bar in the residual
  chart, a point in the 3D view, or the checkbox in the table. *Save result* writes the run to
  `results/` (history with TCP trend).

## Standalone Windows build

To ship SphereCalib to PCs without Python, build a self-contained folder with PyInstaller:

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

This produces `dist\SphereCalib\SphereCalib.exe` and `dist\SphereCalib-<version>-win64.zip`.
Users unzip it anywhere and run `SphereCalib.exe`. A console window shows the server log, and
closing it stops the app. The exe keeps `config.json` and `results\` next to itself, or in
`%APPDATA%\SphereCalib` if that folder is not writable (e.g. under Program Files). If port 8000
is taken, the next free port is used. Build on the oldest Windows version you need to support.

## Controller requirements

* RWS must be reachable from the PC (WAN or MGMT port; enable RWS for that port in the OmniCore
  firewall settings). OmniCore uses HTTPS on port 443 with a self-signed certificate.
* The RWS user needs only read access to RAPID data.
* Default RAPID names: task `T_ROB1`, module `CalibData`, arrays `pProbe_A` / `pTool0_A`,
  tooldata `tProbe` in `CalibData`. Robtargets must be recorded in wobj0, the probe TCP with the
  probe tool and the tool0 pose at the same touch, with the same array index.
* Unused array elements must be all-zero positions (the robot program clears the arrays before
  each run).

## Calculation model

The probe TCP is the centre of the stylus ball. At contact the TCP is at distance
`R_eff = sphere Ø/2 + stylus Ø/2` (13.5 mm with the default 2 mm stylus) from the sphere centre.
For touch *i* with tool0 pose (Rᵢ, tᵢ) and TCP *x* in the flange frame:

    ‖Rᵢ·x + tᵢ − c‖ = R_eff

Mode 1 solves *c* (TCP positions from `pProbe_A`), mode 2 solves *x* with *c* known, mode 3
solves *c* and *x*. Optionally `R_eff` is fitted as well (e.g. to absorb probe pre-travel); a
fitted value can be stored as the effective radius. Non-linear least squares (SciPy) gives
per-parameter 1σ uncertainties and a conditioning check that warns when the touch set does not
constrain all parameters.

Checks before fitting: empty elements are dropped; the TCP implied by each
`pProbe_A`/`pTool0_A` pair must be the same for all touches (otherwise the touch is excluded);
the recorded TCP is compared with `tProbe` on the controller; touches far from the
approximate centre are excluded. After fitting, outliers (robust σ) and possible rod contacts
are flagged.

## Tests

```
pytest
```

Synthetic data (`spherecalib.synthetic`) is used to check that all three modes recover a known
centre and TCP, plus parser, API and RWS-client tests with a mocked controller.

## Status

The RWS client has only been tested against mocked responses. Before production use, verify it
against a RobotStudio virtual controller or the real OmniCore (see PLAN.md §5).
