# Build a standalone SphereCalib folder + zip (no Python needed on the target PC).
# Usage (from the repo root, with the venv active or present in .venv):
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }

& $py -m pip install --quiet -e . pyinstaller
if ($LASTEXITCODE) { throw "pip install failed" }

# Vendor plotly.min.js so the plotly Python package need not be bundled.
$plotlyJs = & $py -c "import plotly, pathlib; print(pathlib.Path(plotly.__file__).parent / 'package_data' / 'plotly.min.js')"
$vendor = "src\spherecalib\static\vendor"
New-Item -ItemType Directory -Force $vendor | Out-Null
Copy-Item $plotlyJs "$vendor\plotly.min.js" -Force

& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\spherecalib.spec
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$version = & $py -c "import importlib.metadata as m; print(m.version('spherecalib'))"
$zip = "dist\SphereCalib-$version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path "dist\SphereCalib" -DestinationPath $zip
Write-Host "Built dist\SphereCalib\SphereCalib.exe and $zip"
