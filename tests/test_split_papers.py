from pathlib import Path
from pypdf import PdfReader, PdfWriter
import pytest

from scraper.split_papers import extract_course_code, split_bundle


def test_extract_course_code_standard():
    text = "APJ ABDUL KALAM TECHNOLOGICAL UNIVERSITY\nCourse Code: PCCST302\nCourse Name: DATA STRUCTURES"
    assert extract_course_code(text) == "PCCST302"


def test_extract_course_code_same_line_course_name():
    text = "Course Code: PERUT412 Course Name: CNC MACHINES\nMax Marks: 100"
    assert extract_course_code(text) == "PERUT412"


def test_extract_course_code_stray_whitespace():
    text = "Course Code:  PBCVT 404 \nDuration: 3 Hours"
    assert extract_course_code(text) == "PBCVT404"


def test_extract_course_code_stray_punctuation():
    text = "Course Code: -PCMET205\nMax. Marks: 100"
    assert extract_course_code(text) == "PCMET205"


def test_extract_course_code_with_tabs():
    text = "Course Code:\t\tGCMAT101\nSemester: 1"
    assert extract_course_code(text) == "GCMAT101"


def test_extract_course_code_missing_or_empty():
    assert extract_course_code("Some random page without course code label") is None
    assert extract_course_code("Course Code: \nCourse Name: Something") is None
    assert extract_course_code("Course Code: ---") is None


def test_split_bundle_synthetic(tmp_path: Path):
    # Create a synthetic PDF with 4 pages:
    # Page 0: Cover / leading page without code
    # Page 1: Course Code: TEST101
    # Page 2: Course Code: TEST101 (continuation page without header)
    # Page 3: Course Code: TEST102
    pdf_writer = PdfWriter()
    pdf_writer.add_blank_page(width=200, height=200)
    pdf_writer.add_blank_page(width=200, height=200)
    pdf_writer.add_blank_page(width=200, height=200)
    pdf_writer.add_blank_page(width=200, height=200)

    bundle_path = tmp_path / "bundle.pdf"
    with open(bundle_path, "wb") as f:
        pdf_writer.write(f)

    out_dir = tmp_path / "output"

    # We monkeypatch extract_course_code to simulate page texts
    page_map = {
        0: None,
        1: "TEST101",
        2: None,
        3: "TEST102",
    }

    import scraper.split_papers as sp
    orig_extract = sp.extract_course_code

    def fake_extract(text: str) -> str | None:
        return None

    # Instead of monkeypatching reader extract, let's create actual text or mock page texts
    # Or monkeypatch sp.extract_course_code based on a global or mock reader
    # A cleaner way is to mock extract_course_code to return by page index
    call_idx = [-1]

    def mock_extract(text: str) -> str | None:
        call_idx[0] += 1
        return page_map.get(call_idx[0])

    sp.extract_course_code = mock_extract
    try:
        saved = split_bundle(bundle_path, semester_num="3", branch_name="Computer Science", output_dir=out_dir)
    finally:
        sp.extract_course_code = orig_extract

    assert len(saved) == 2
    p1 = out_dir / "3" / "Computer Science" / "TEST101" / "TEST101 (MOD).pdf"
    p2 = out_dir / "3" / "Computer Science" / "TEST102" / "TEST102 (MOD).pdf"

    assert p1.exists()
    assert p2.exists()

    # TEST101 should contain 2 pages (page 1 and page 2)
    r1 = PdfReader(p1)
    assert len(r1.pages) == 2

    # TEST102 should contain 1 page (page 3)
    r2 = PdfReader(p2)
    assert len(r2.pages) == 1
