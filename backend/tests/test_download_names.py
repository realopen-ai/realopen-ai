"""Downloaded files keep the name they have in the app."""

import uuid
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.responses import Response

from app.api import reports
from app.services.download_names import attachment, download_name, media_stem


@pytest.mark.parametrize(
    "title,suffix,name",
    [
        ("Budget v1.2 final", ".xlsx", "Budget v1.2 final.xlsx"),
        ("Budget.xlsx", ".pdf", "Budget.pdf"),
        ("خطة العمل.docx", ".docx", "خطة العمل.docx"),
        (".pdf", ".pdf", "report.pdf"),
        (None, ".pptx", "report.pptx"),
    ],
)
def test_download_name(title, suffix, name):
    assert download_name(title, suffix) == name


def test_any_language_fits_in_the_header():
    header = Response(b"", headers=attachment('خطة "1".txt')).headers["content-disposition"]
    assert header == "attachment; filename*=UTF-8''" + quote('خطة "1".txt')


def _database(monkeypatch, get):
    class Session:
        async def __aenter__(self):
            return SimpleNamespace(get=get)

        async def __aexit__(self, *args):
            return None

    monkeypatch.setattr(reports, "async_session_factory", Session)


@pytest.mark.asyncio
async def test_a_generated_file_downloads_under_its_title(tmp_path, monkeypatch):
    identifier = uuid.uuid4()

    async def get(model, key):
        assert key == identifier
        return SimpleNamespace(title="Ventes été.xlsx")

    _database(monkeypatch, get)
    monkeypatch.setattr(reports, "_get_data_dir", lambda: tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / f"{identifier}.xlsx").write_bytes(b"x")
    response = await reports.download_report(str(identifier))
    assert quote("Ventes été.xlsx") in response.headers["content-disposition"]


@pytest.mark.asyncio
async def test_a_file_downloads_without_its_title(tmp_path, monkeypatch):
    async def get(model, key):
        raise OSError("database is down")

    _database(monkeypatch, get)
    monkeypatch.setattr(reports, "_get_data_dir", lambda: tmp_path)
    (tmp_path / "reports").mkdir()
    identifier = uuid.uuid4()
    (tmp_path / "reports" / f"{identifier}.pdf").write_bytes(b"x")
    response = await reports.download_report(str(identifier))
    assert 'filename="report.pdf"' in response.headers["content-disposition"]


@pytest.mark.parametrize(
    "name,stem",
    [
        ("Holiday_2024 (final)", "holiday-2024-final"),
        ("Été à Fès", "été-à-fès"),
        # As written by a Mac: letters and accents apart.
        ("E\u0301te\u0301", "été"),
        ("رحلة إلى فاس", "رحلة-إلى-فاس"),
        ("مَرْحَبًا", "مرحبا"),
        ('../a"\r\nb', "a-b"),
        ("???", ""),
        ("x" * 80, "x" * 60),
    ],
)
def test_media_names_keep_every_language(name, stem):
    assert media_stem(name) == stem
