# Build Murmury for Windows: dist\Murmury-<version>-windows-x64.zip, a folder with Murmury.exe inside.
#
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
#
# Needs: Windows 10/11 x64, uv (https://docs.astral.sh/uv/), and a C++ compiler for the audio helper:
# Visual Studio Build Tools with "Desktop development with C++" (found through vswhere), or MinGW-w64 g++
# on PATH. The same script runs in the hand-started GitHub workflow (.github/workflows/windows-build.yml).
#
# Steps: audio helper -> icon and version info -> PyInstaller -> self-check of the built app -> zip.
param(
    [switch]$SkipSpeechCheck  # skip the self-check that downloads the smallest speech model (about 75 MB)
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Version = (Select-String -Path pyproject.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Murmury $Version for Windows"

# 1. The audio helper (audiotap\windows\main.cpp, WASAPI loopback and microphone)
$Helper = "audiotap\audiotap.exe"
$VsWhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$VsPath = if (Test-Path $VsWhere) {
    & $VsWhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if ($VsPath) {
    $VcVars = Join-Path $VsPath "VC\Auxiliary\Build\vcvars64.bat"
    cmd /c "call `"$VcVars`" >nul && cl /nologo /O2 /EHsc /std:c++17 audiotap\windows\main.cpp /Fe:$Helper /Fo:audiotap\ ole32.lib winmm.lib"
} elseif (Get-Command g++ -ErrorAction SilentlyContinue) {
    g++ -O2 -std=c++17 audiotap/windows/main.cpp -o $Helper -lole32 -lwinmm -static
} else {
    throw "No C++ compiler: install Visual Studio Build Tools (Desktop development with C++) or MinGW-w64"
}
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Helper)) { throw "The audio helper did not build" }

# 2. Icon (from the app's own icon) and the version shown in the file's Properties
uv run --locked --with pillow python -c "from PIL import Image; Image.open('copilot/assets/icon.png').save('packaging/murmury.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
if ($LASTEXITCODE -ne 0) { throw "The icon did not build" }
$Parts = ($Version.Split(".") + @("0", "0", "0", "0"))[0..3] -join ", "
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($Parts), prodvers=($Parts)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'Murmury'),
    StringStruct('FileDescription', 'Murmury'),
    StringStruct('FileVersion', '$Version'),
    StringStruct('LegalCopyright', 'GPL-3.0'),
    StringStruct('OriginalFilename', 'Murmury.exe'),
    StringStruct('ProductName', 'Murmury'),
    StringStruct('ProductVersion', '$Version')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"@ | Set-Content -Encoding UTF8 packaging\windows-version.txt

# 3. PyInstaller
Remove-Item -Recurse -Force dist\Murmury, build -ErrorAction SilentlyContinue
Push-Location packaging
uv run --locked pyinstaller murmury-windows.spec --noconfirm --distpath ..\dist --workpath ..\build
$Built = $LASTEXITCODE
Pop-Location
if ($Built -ne 0) { throw "PyInstaller failed" }

# 4. Self-check: the built app loads every part of itself and writes the result to a file
$Report = Join-Path $env:TEMP "murmury-self-check.txt"
Remove-Item $Report -ErrorAction SilentlyContinue
$env:MURMURY_SELF_CHECK = $Report
$env:MURMURY_TEST_SETTINGS = "1"
$env:QT_QPA_PLATFORM = "offscreen"
if (-not $SkipSpeechCheck) { $env:MURMURY_SELF_CHECK_STT = "tiny" }
$App = Start-Process -FilePath dist\Murmury\Murmury.exe -PassThru
if (-not $App.WaitForExit(600000)) { $App.Kill(); throw "The self-check did not finish in 10 minutes" }
Remove-Item Env:MURMURY_SELF_CHECK, Env:MURMURY_SELF_CHECK_STT, Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
if (-not (Test-Path $Report)) { throw "The built app wrote no self-check report: it did not start" }
Get-Content $Report
if ((Get-Content $Report -TotalCount 1) -ne "ok") { throw "The built app failed its self-check" }

# 5. Zip
$Zip = "dist\Murmury-$Version-windows-x64.zip"
Remove-Item $Zip -ErrorAction SilentlyContinue
Compress-Archive -Path dist\Murmury -DestinationPath $Zip
$Size = [math]::Round((Get-Item $Zip).Length / 1MB, 1)
$Hash = (Get-FileHash $Zip -Algorithm SHA256).Hash.ToLower()
Write-Host "Built $Zip ($Size MB)"
Write-Host "SHA-256 $Hash"
