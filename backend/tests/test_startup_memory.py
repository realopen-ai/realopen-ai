"""The app starts without the libraries that only some tasks need."""

import re
import subprocess
import sys
from pathlib import Path


def test_the_pdf_reader_is_loaded_with_the_first_pdf():
    code = "import sys, app.main; print({'pypdfium2', 'pikepdf'} & set(sys.modules))"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert run.stdout.splitlines()[-1] == "set()"


def test_the_app_does_not_use_the_library_that_only_tests_have():
    """PyMuPDF has a licence (AGPL) that would count for the whole app."""
    folder = Path(__file__).resolve().parents[1] / "app"
    uses = re.compile(r"^\s*(?:import|from) (?:fitz|pymupdf)\b", re.MULTILINE)
    assert not [path for path in folder.rglob("*.py") if uses.search(path.read_text("utf-8"))]
