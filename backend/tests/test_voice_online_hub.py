"""Voice preparation supports old/new hub clients and always restores offline policy."""

import os
from types import SimpleNamespace

import pytest

from app.voice.hf_cache import online_hub


@pytest.mark.parametrize("api", ["close_session", "reset_sessions"])
@pytest.mark.parametrize("prior", [None, "1"])
def test_online_hub_uses_supported_http_reset_and_restores_flags(monkeypatch, api, prior):
    import huggingface_hub.constants as constants
    from huggingface_hub import utils

    calls = []
    monkeypatch.setattr(
        utils, "_http", SimpleNamespace(**{api: lambda: calls.append(constants.HF_HUB_OFFLINE)})
    )
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", True)
    if prior is None:
        monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    else:
        monkeypatch.setenv("HF_HUB_OFFLINE", prior)
    with online_hub():
        assert os.environ["HF_HUB_OFFLINE"] == "0"
        assert constants.HF_HUB_OFFLINE is False
    assert os.environ.get("HF_HUB_OFFLINE") == prior
    assert constants.HF_HUB_OFFLINE is True
    assert calls == [False, True]


def test_download_failure_restores_original_offline_policy(monkeypatch):
    import huggingface_hub.constants as constants
    from huggingface_hub import utils

    monkeypatch.setattr(utils, "_http", SimpleNamespace(close_session=lambda: None))
    monkeypatch.setattr(constants, "HF_HUB_OFFLINE", True)
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    with pytest.raises(ValueError):
        with online_hub():
            raise ValueError("download failed")
    assert constants.HF_HUB_OFFLINE is True
    assert os.environ["HF_HUB_OFFLINE"] == "1"


def test_unsupported_hub_does_not_leave_network_access_enabled(monkeypatch):
    from huggingface_hub import utils

    monkeypatch.setattr(utils, "_http", SimpleNamespace())
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    with pytest.raises(RuntimeError):
        with online_hub():
            pytest.fail("Unsupported client must not execute download")
    assert os.environ["HF_HUB_OFFLINE"] == "1"
