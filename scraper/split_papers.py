import argparse
import re
from pathlib import Path

from pypdf import PdfReader, PdfWriter

DOWNLOADS_DIR = Path(__file__).parent / "downloads"
OUTPUT_DIR = Path(__file__).parent / "papers"

# [ \t]* (not \s*) between the label and the code — \s also matches
# newlines, which previously let an empty code field bleed into
# capturing the *next line* ("Course Name: ...") as if it were the code.
COURSE_CODE_RE = re.compile(r"Course Code:[ \t]*([^\n]*)")
SEMESTER_NUM_RE = re.compile(r"(\d+)")


def extract_course_code(text: str) -> str | None:
    m = COURSE_CODE_RE.search(text)
    if not m:
        return None
    raw = m.group(1)
    # Some layouts put "Course Name:" on the same line as the code
    # (e.g. "PERUT412 Course Name: CNC MACHINES") — cut it off there so
    # it doesn't get swept into the code.
    raw = re.split(r"Course Name", raw, maxsplit=1)[0]
    # PDF text extraction sometimes inserts stray whitespace or punctuation
    # inside/around a course code (e.g. "PBCVT 404" or "-PCMET205" instead
    # of "PBCVT404"/"PCMET205") — keep only letters and digits.
    code = re.sub(r"[^A-Za-z0-9]", "", raw)
    return code or None


def split_bundle(pdf_path: Path, semester_num: str, branch_name: str, output_dir: Path = OUTPUT_DIR) -> list[Path]:
    """Split a bundled PDF into individual subject papers.
    Returns the list of generated PDF paths."""
    reader = PdfReader(pdf_path)
    page_texts = [page.extract_text() or "" for page in reader.pages]
    page_codes = [extract_course_code(t) for t in page_texts]

    # A page with a "Course Code:" line is the start of a new subject —
    # layout-order-independent, unlike checking the literal first line for
    # "MODEL QUESTION PAPER" (some archived/scanned PDFs extract text in a
    # different line order, which made that check miss real boundaries).
    boundaries = [i for i, code in enumerate(page_codes) if code]

    if not boundaries:
        print(f"  [warn] no subject boundaries found in {pdf_path.name}, skipping")
        return []

    if boundaries[0] != 0:
        print(f"  [warn] {pdf_path.name}: {boundaries[0]} leading page(s) before first "
              f"subject boundary — discarding them")

    saved_paths: list[Path] = []
    seen_codes: dict[str, int] = {}  # subject_code -> first start page, for dup detection

    for idx, start in enumerate(boundaries):
        end = boundaries[idx + 1] if idx + 1 < len(boundaries) else len(reader.pages)
        subject_code = page_codes[start]
        assert subject_code is not None

        if subject_code in seen_codes:
            print(f"  [warn] {subject_code} appears again at pages {start}-{end - 1} "
                  f"(first seen at page {seen_codes[subject_code]}) — keeping first occurrence, skipping this one")
            continue
        seen_codes[subject_code] = start

        writer = PdfWriter()
        for p in range(start, end):
            writer.add_page(reader.pages[p])

        out_dir = output_dir / semester_num / branch_name / subject_code
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{subject_code} (MOD).pdf"

        with open(out_path, "wb") as f:
            writer.write(f)
        print(f"  [saved] {out_path}")
        saved_paths.append(out_path)

    return saved_paths


def split_all_bundles(downloads_dir: Path = DOWNLOADS_DIR, output_dir: Path = OUTPUT_DIR) -> None:
    if not downloads_dir.exists():
        raise SystemExit(f"{downloads_dir} does not exist — run fetch_qps.py first")

    for semester_dir in sorted(downloads_dir.iterdir()):
        if not semester_dir.is_dir():
            continue

        m = SEMESTER_NUM_RE.search(semester_dir.name)
        if not m:
            print(f"[warn] could not parse semester number from '{semester_dir.name}', skipping")
            continue
        semester_num = m.group(1)

        for pdf_path in sorted(semester_dir.glob("*.pdf")):
            branch_name = pdf_path.stem  # e.g. "GROUP A" or "COMPUTER SCIENCE AND ENGINEERING"
            print(f"\n[{semester_dir.name}] {branch_name}")
            split_bundle(pdf_path, semester_num, branch_name, output_dir)

    print("\nFinished splitting all bundles :]")


def main() -> None:
    parser = argparse.ArgumentParser(description="Split bundled KTU question papers into per-subject PDFs")
    parser.add_argument("--downloads-dir", type=Path, default=DOWNLOADS_DIR, help="Path to raw downloads directory")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help="Path to papers output directory")
    parser.add_argument("--file", type=Path, help="Split a single PDF file (requires --semester and --branch)")
    parser.add_argument("--semester", type=str, help="Semester number for single file mode")
    parser.add_argument("--branch", type=str, help="Branch name for single file mode")
    args = parser.parse_args()

    if args.file:
        if not args.semester or not args.branch:
            raise SystemExit("Single file mode requires --semester and --branch to be specified.")
        split_bundle(args.file, args.semester, args.branch, args.output_dir)
    else:
        split_all_bundles(args.downloads_dir, args.output_dir)


if __name__ == "__main__":
    main()
