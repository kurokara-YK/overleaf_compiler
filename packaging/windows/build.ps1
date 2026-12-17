# overleaf-compiler-setup-<版>.exe を作る（Windows）。GitHub Actions（.github/workflows/release.yml）も同じものを使う。
#
#   powershell -ExecutionPolicy Bypass -File packaging\windows\build.ps1
#
# 要るもの: Python 3.10 以上、Inno Setup 6（ISCC.exe。winget install JRSoftware.InnoSetup）
# 作るもの: dist\overleaf-compiler\（exe と同梱物）と dist\overleaf-compiler-setup-<版>.exe
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $Root

$Version = (Select-String -Path pyproject.toml -Pattern '^version\s*=\s*"([^"]+)"').Matches[0].Groups[1].Value
if ($env:OC_VERSION) { $Version = $env:OC_VERSION }   # タグ（v0.2.0）から渡すとき
Write-Host "overleaf-compiler $Version を作る"

# 作るための Python（PyInstaller と PySide6 だけを入れる。ふだんの Python を汚さない）
$Venv = Join-Path $Root "build\venv"
if (-not (Test-Path "$Venv\Scripts\python.exe")) {
    $py = if (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { "python" }
    & $py -m venv $Venv
}
$Py = "$Venv\Scripts\python.exe"
& $Py -m pip install --quiet --upgrade pip
& $Py -m pip install --quiet "pyinstaller>=6.10" "PySide6-Essentials>=6.7"

# アイコン（SVG から .ico）
New-Item -ItemType Directory -Force build | Out-Null
& $Py -c @"
import sys
from PySide6.QtGui import QGuiApplication, QIcon
app = QGuiApplication(sys.argv)
ok = QIcon(r'$Root\share\overleaf-compiler.svg').pixmap(256, 256).save(r'$Root\build\overleaf-compiler.ico', 'ICO')
sys.exit(0 if ok else 1)
"@
if ($LASTEXITCODE) { throw "アイコンを作れなかった" }

# exe（dist\overleaf-compiler）
& $Py -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller packaging\windows\overleaf-compiler.spec
if ($LASTEXITCODE) { throw "PyInstaller が失敗した" }
& "dist\overleaf-compiler\overleaf-compiler.exe" --build-check
if ($LASTEXITCODE) { throw "作った exe が UTF-8 モードで動かない・同梱物が足りない" }
$help = & "dist\overleaf-compiler\overleaf-compiler.exe" --help
if ($LASTEXITCODE) { throw "作った exe が動かない" }
$help | Select-Object -First 1

# インストーラ（dist\overleaf-compiler-setup-<版>.exe）
$Iscc = @(
    (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source,
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $Iscc) { throw "Inno Setup 6 が見つからない（winget install JRSoftware.InnoSetup）" }
& $Iscc "/DAppVersion=$Version" packaging\windows\setup.iss
if ($LASTEXITCODE) { throw "Inno Setup が失敗した" }
Get-Item "dist\overleaf-compiler-setup-$Version.exe" | Select-Object Name, @{n = "MB"; e = { [math]::Round($_.Length / 1MB, 1) } }
