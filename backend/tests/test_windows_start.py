"""The Windows parts of the starter that do not need Windows; its CI job uses the rest."""

from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from native import windows  # noqa: E402


@pytest.mark.parametrize(
    ("ram", "card", "profile"),
    [
        (8, None, "cpu_small"),
        (16, None, "cpu_medium"),
        (16, ("RTX 3050", 4096), "nvidia_small"),
        (16, ("RTX 3060", 12288), "nvidia_medium"),
        (64, ("RTX 4090", 24564), "nvidia_large"),
        (64, ("RTX 5090", 32607), "nvidia_xlarge"),
    ],
)
def test_the_recommended_profile(ram, card, profile):
    assert windows.recommended(ram, card) == profile


def test_a_graphics_card_that_does_not_answer_is_none(tmp_path):
    program = tmp_path / "nvidia-smi"
    env = {"PATH": str(tmp_path)}
    assert windows.nvidia(env) is None
    for answer, expected in (
        ("NVIDIA GeForce RTX 3060, 12288", ("NVIDIA GeForce RTX 3060", 12288)),
        ("NVIDIA-SMI has failed because it could not talk to the driver", None),
    ):
        program.write_text(f"#!/bin/sh\necho '{answer}'\n")
        program.chmod(0o755)
        assert windows.nvidia(env) == expected


def test_postgresql_is_stopped_first_and_asked_politely(tmp_path, monkeypatch):
    calls = []

    class Cfg:
        env = {}

        def postgres_bin(self, name):
            return name

    def run(command, **_):
        calls.append(command[4:])
        (tmp_path / "postmaster.pid").write_text("4321\nmore")
        return type("Done", (), {"returncode": 0})

    monkeypatch.setattr(windows.subprocess, "run", run)
    monkeypatch.setattr(windows, "runs", lambda pid: False)
    server = windows.Postgres(Cfg(), tmp_path, 47832, tmp_path / "log")
    assert [call[0] for call in calls] == ["stop", "start"]
    assert calls[1][-1] == "-h 127.0.0.1 -p 47832"
    assert server.pid == 4321 and server.poll() == 0
    server.send_signal(None)
    assert server.wait(20) == 0
    assert calls[-1][:3] == ["stop", "-m", "fast"]
