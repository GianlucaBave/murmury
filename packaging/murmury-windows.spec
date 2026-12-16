# PyInstaller recipe for Murmury on Windows: a folder with Murmury.exe, zipped by scripts/build_windows.ps1.
#   scripts\build_windows.ps1            (builds audiotap.exe and the icon first, then runs this)
#   cd packaging; uv run pyinstaller murmury-windows.spec --noconfirm --distpath ..\dist --workpath ..\build
# The macOS recipe is murmury.spec; this one leaves it untouched.
from PyInstaller.utils.hooks import collect_all

datas = [("../copilot/assets", "copilot/assets")]
binaries = [("../audiotap/audiotap.exe", "audiotap")]  # found through sys._MEIPASS (copilot/audio.py)
hiddenimports = ["copilot.setup", "copilot.providers", "copilot.openai_copilot", "copilot.managed",
                 "copilot.mcp_client", "copilot.connectors.mcp", "openai", "keyring.backends.Windows"]
# faster-whisper ships its voice-activity model as package data; ctranslate2 and onnxruntime ship DLLs
for package in ("faster_whisper", "ctranslate2", "onnxruntime", "tokenizers", "tiktoken", "tiktoken_ext"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(["murmury.py"], pathex=[".."], binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             # PySide6.QtPdf and QtPdfWidgets stay: the source viewer shows PDF pages with them
             excludes=["torch", "numba", "llvmlite", "scipy", "mlx", "mlx_whisper", "tkinter",
                       "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
                       "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtMultimedia"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Murmury", console=False, upx=False,
          icon="murmury.ico", version="windows-version.txt")
coll = COLLECT(exe, a.binaries, a.datas, name="Murmury", upx=False)
