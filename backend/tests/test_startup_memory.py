"""The app starts without the libraries that only some tasks need."""

import subprocess
import sys


def test_the_pdf_reader_is_loaded_with_the_first_pdf():
    code = "import sys, app.main; print({'fitz', 'pymupdf'} & set(sys.modules))"
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert run.stdout.splitlines()[-1] == "set()"
