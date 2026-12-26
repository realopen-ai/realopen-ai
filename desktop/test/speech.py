"""Install speech in the installed app, say a sentence and understand it.

    env/bin/python3 speech.py RUNTIME_FOLDER

Downloads several gigabytes, so it only runs when the workflow is started by hand.
"""

import json
from pathlib import Path
import subprocess
import sys
import urllib.request

ROOT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "scripts"))

from native.config import Config  # noqa: E402
from native.processes import Processes, wait_http  # noqa: E402

SENTENCE = "The library opens at nine in the morning and closes in the evening."
WORDS = ("library", "opens", "nine", "morning", "closes", "evening")


def ask(url, body, kind):
    request = urllib.request.Request(url, body, {"Content-Type": kind})
    with urllib.request.urlopen(request, timeout=400) as answer:
        return answer.read()


def main():
    cfg = Config(ROOT)
    profile = "apple_medium" if sys.platform == "darwin" else "cpu_medium"
    install = [sys.executable, "-m", "app.services.voice.model_installer", "--profile", profile]
    subprocess.run(install, cwd=ROOT / "backend", env=cfg.env, check=True)
    port = cfg.ports["runtime"]
    processes = Processes(cfg.data)
    try:
        server = processes.start(
            "host-runtime",
            [sys.executable, ROOT / "scripts/host-runtime-server.py"],
            ROOT,
            {**cfg.env, "HOST_RUNTIME_PORT": str(port)},
            port,
        )
        runtime = f"http://127.0.0.1:{port}"
        wait_http(f"{runtime}/health", server)
        said = ask(f"{runtime}/v1/tts", json.dumps({"text": SENTENCE}).encode(), "application/json")
        convert = ["ffmpeg", "-v", "error", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-"]
        convert += ["-f", "s16le", "-ar", "16000", "-ac", "1", "-"]
        ffmpeg = cfg.tool(convert[0])
        heard = subprocess.run(
            [ffmpeg, *convert[1:]], input=said, env=cfg.env, stdout=subprocess.PIPE, check=True
        ).stdout
        answer = ask(f"{runtime}/v1/asr?language=English", heard, "application/octet-stream")
        text = answer.decode()
        print(text)
        missing = [word for word in WORDS if word not in text.lower()]
        assert not missing, f"Not understood: {missing}"
        print("Speech: fine")
    except BaseException:
        print((cfg.data / "logs/native/host-runtime.log").read_text(errors="replace")[-6000:])
        raise
    finally:
        processes.close()


if __name__ == "__main__":
    main()
