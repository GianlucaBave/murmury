"""Entry point of the packaged app (Murmury.app on macOS, Murmury.exe on Windows)."""
import multiprocessing
import os


def self_check(report: str) -> None:
    """Build check, run by scripts/build_windows.ps1 and the Windows build workflow: load every part of the
    packaged app, check the audio helper is inside, and optionally transcribe a second of silence with the
    smallest speech model. Writes "ok" or the error to the file named by MURMURY_SELF_CHECK. A windowed app
    that fails to start shows a dialog and keeps running, so a file is the only reliable answer."""
    import traceback
    try:
        import copilot.app  # noqa: F401  the whole app: Qt, providers, connectors, MCP, managed settings
        import copilot.setup  # noqa: F401
        from copilot import audio, stt
        if not audio.AUDIOTAP.is_file():
            raise FileNotFoundError(f"audio helper missing: {audio.AUDIOTAP}")
        import keyring
        backend = type(keyring.get_keyring()).__name__
        lines = [f"audio helper: {audio.AUDIOTAP.name}", f"keyring: {backend}"]
        if os.environ.get("MURMURY_SELF_CHECK_STT"):
            import numpy as np
            stt.FASTER_WHISPER_MODEL = os.environ["MURMURY_SELF_CHECK_STT"]  # "tiny" in the build check
            text = stt.transcribe(np.zeros(16000, dtype=np.float32))
            lines.append(f"speech model {stt.FASTER_WHISPER_MODEL}: ran, {len(text)} characters")
        result = "ok\n" + "\n".join(lines) + "\n"
    except BaseException:
        result = "failed\n" + traceback.format_exc()
    with open(report, "w", encoding="utf-8") as out:
        out.write(result)


if __name__ == "__main__":
    # a frozen app is also started as multiprocessing's helper (the resource tracker the speech model's
    # downloads use): this runs the helper and exits, instead of starting a second Murmury
    multiprocessing.freeze_support()
    if report := os.environ.get("MURMURY_SELF_CHECK"):
        self_check(report)
    else:
        from copilot.app import main
        main()
