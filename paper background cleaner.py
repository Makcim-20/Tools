#!/usr/bin/env python3
"""
Interactive batch PDF -> PNG exporter (one image per page) for a selected page range.

- Input: all *.pdf in the current working directory
- Output: ./output_images/<per-pdf-subfolder>/page_####.png
- Range: 1-based, inclusive (e.g., 105-112 exports 8 images)
- Uses safe/short names to avoid Windows MAX_PATH issues.

Dependency:
  pip install pymupdf
"""

from __future__ import annotations

import re
import hashlib
from pathlib import Path

import fitz  # PyMuPDF


def prompt_int(msg: str, min_value: int | None = None) -> int:
    while True:
        raw = input(msg).strip()
        try:
            val = int(raw)
            if min_value is not None and val < min_value:
                print(f"Please enter an integer >= {min_value}.")
                continue
            return val
        except ValueError:
            print("Please enter a valid integer.")


def safe_out_stem(original_stem: str, max_len: int = 80) -> str:
    """
    Windows-safe: remove illegal chars, collapse whitespace, truncate,
    append short hash for uniqueness.
    """
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", original_stem)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned.rstrip(". ")  # Windows disallows trailing dot/space
    h = hashlib.sha1(original_stem.encode("utf-8")).hexdigest()[:10]
    truncated = cleaned[:max_len].rstrip(". ")
    return (truncated if truncated else "pdf") + "_" + h


def export_range_to_pngs(pdf_path: Path, out_dir: Path, start_1based: int, end_1based: int, dpi: int) -> int:
    doc = fitz.open(str(pdf_path))
    n = doc.page_count

    if start_1based < 1 or end_1based < 1:
        raise ValueError("start/end must be >= 1 (1-based).")
    if start_1based > end_1based:
        raise ValueError("start must be <= end.")
    if end_1based > n:
        raise ValueError(f"end page {end_1based} exceeds page count {n}.")

    # PDF base resolution is 72 dpi
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)

    out_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    for p in range(start_1based, end_1based + 1):
        page = doc.load_page(p - 1)
        pix = page.get_pixmap(matrix=mat, alpha=False)  # alpha=False => smaller PNGs
        out_path = out_dir / f"page_{p:04d}.png"
        pix.save(str(out_path))
        written += 1

    doc.close()
    return written


def main() -> int:
    cwd = Path.cwd()
    pdfs = sorted([p for p in cwd.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"])

    print(f"Current folder: {cwd}")
    print(f"Found {len(pdfs)} PDF(s).")
    if not pdfs:
        print("No PDFs to process. Exiting.")
        return 0

    print("\nEnter page range (1-based, inclusive).")
    start = prompt_int("Start page: ", min_value=1)
    end = prompt_int("End page: ", min_value=1)
    if start > end:
        print("Start page cannot be greater than end page. Exiting.")
        return 2

    dpi = prompt_int("\nPNG export DPI (recommended 150–300): ", min_value=50)

    out_root = cwd / "output_images"
    suffix = f"_p{start}-{end}"

    print("\nProcessing...\n")

    ok = 0
    failed = 0
    total_images = 0

    for pdf in pdfs:
        try:
            safe_stem = safe_out_stem(pdf.stem, max_len=80)
            per_pdf_dir = out_root / f"{safe_stem}{suffix}"
            written = export_range_to_pngs(pdf, per_pdf_dir, start, end, dpi=dpi)
            total_images += written
            ok += 1
            print(f"[OK] {pdf.name} -> {per_pdf_dir} ({written} PNG(s))")
        except Exception as e:
            failed += 1
            print(f"[FAIL] {pdf.name}: {e}")

    print("\nDone.")
    print(f"PDFs OK={ok}, FAILED={failed}")
    print(f"Total PNGs written: {total_images}")
    print(f"Output root: {out_root}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
