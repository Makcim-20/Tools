import argparse
from pathlib import Path
import fitz  # PyMuPDF

MM_TO_PT = 72.0 / 25.4

def mm(v: float) -> float:
    return v * MM_TO_PT

def paper_size_pt(width_mm: float, height_mm: float):
    return mm(width_mm), mm(height_mm)

def place_page(dst_page: fitz.Page, src_doc: fitz.Document, src_index: int,
               target_rect: fitz.Rect, fit: str = "contain",
               shift_x_pt: float = 0.0, shift_y_pt: float = 0.0):
    sp = src_doc.load_page(src_index)
    sb = sp.rect

    sx = target_rect.width / sb.width
    sy = target_rect.height / sb.height
    fit_scale = min(sx, sy) if fit == "contain" else max(sx, sy)

    pw = sb.width * fit_scale
    ph = sb.height * fit_scale

    x0 = target_rect.x0 + (target_rect.width - pw) / 2.0 + shift_x_pt
    y0 = target_rect.y0 + (target_rect.height - ph) / 2.0 + shift_y_pt
    place_rect = fitz.Rect(x0, y0, x0 + pw, y0 + ph)

    dst_page.show_pdf_page(place_rect, src_doc, src_index)

def normalize_to_paper_center_file(input_pdf: Path, output_pdf: Path, paper_w_pt: float, paper_h_pt: float, fit: str):
    src = fitz.open(str(input_pdf))
    dst = fitz.open()

    canvas = fitz.Rect(0, 0, paper_w_pt, paper_h_pt)

    for i in range(src.page_count):
        dp = dst.new_page(width=paper_w_pt, height=paper_h_pt)
        place_page(dp, src, i, canvas, fit=fit)

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    dst.save(str(output_pdf))
    dst.close()
    src.close()

def apply_margins_paper_center_file(
    input_pdf: Path, output_pdf: Path,
    paper_w_pt: float, paper_h_pt: float,
    left_odd: float, right_odd: float, top_odd: float, bottom_odd: float,
    left_even: float, right_even: float, top_even: float, bottom_even: float,
    fit: str,
    shift_x_odd: float, shift_y_odd: float,
    shift_x_even: float, shift_y_even: float,
):
    src = fitz.open(str(input_pdf))
    dst = fitz.open()

    for i in range(src.page_count):
        page_no = i + 1
        if page_no % 2 == 1:
            target = fitz.Rect(
                mm(left_odd),
                mm(top_odd),
                paper_w_pt - mm(right_odd),
                paper_h_pt - mm(bottom_odd),
            )
            sx = mm(shift_x_odd)
            sy = mm(shift_y_odd)
        else:
            target = fitz.Rect(
                mm(left_even),
                mm(top_even),
                paper_w_pt - mm(right_even),
                paper_h_pt - mm(bottom_even),
            )
            sx = mm(shift_x_even)
            sy = mm(shift_y_even)

        dp = dst.new_page(width=paper_w_pt, height=paper_h_pt)
        place_page(dp, src, i, target, fit=fit, shift_x_pt=sx, shift_y_pt=sy)

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    dst.save(str(output_pdf))
    dst.close()
    src.close()

def iter_pdfs(in_dir: Path):
    for p in sorted(in_dir.glob("*.pdf")):
        yield p

def suffix_path(out_dir: Path, in_pdf: Path, suffix: str) -> Path:
    return out_dir / f"{in_pdf.stem}{suffix}.pdf"

def main():
    p = argparse.ArgumentParser(description="Batch: normalize PDFs to paper size and/or apply margins; supports odd/even + custom paper mm.")
    p.add_argument("--in-dir", required=True)
    p.add_argument("--out-dir", default="")
    p.add_argument("--run", choices=["stage1", "stage2", "both"], default="both")
    p.add_argument("--fit", choices=["contain", "cover"], default="contain")

    p.add_argument("--paper-width-mm", type=float, default=176.0)
    p.add_argument("--paper-height-mm", type=float, default=250.0)

    p.add_argument("--stage1-suffix", default="_paper_center")
    p.add_argument("--stage2-suffix", default="_paper_margins")
    p.add_argument("--delete-stage1", action="store_true")

    p.add_argument("--left-odd", type=float, default=15.0)
    p.add_argument("--right-odd", type=float, default=15.0)
    p.add_argument("--top-odd", type=float, default=18.0)
    p.add_argument("--bottom-odd", type=float, default=20.0)

    p.add_argument("--left-even", type=float, default=15.0)
    p.add_argument("--right-even", type=float, default=15.0)
    p.add_argument("--top-even", type=float, default=18.0)
    p.add_argument("--bottom-even", type=float, default=20.0)

    p.add_argument("--shift-x-odd", type=float, default=0.0)
    p.add_argument("--shift-y-odd", type=float, default=0.0)
    p.add_argument("--shift-x-even", type=float, default=0.0)
    p.add_argument("--shift-y-even", type=float, default=0.0)

    args = p.parse_args()

    in_dir = Path(args.in_dir).expanduser().resolve()
    if not in_dir.exists() or not in_dir.is_dir():
        raise SystemExit(f"in-dir not found or not a directory: {in_dir}")

    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else (in_dir / "out_paper")
    out_dir.mkdir(parents=True, exist_ok=True)

    paper_w_pt, paper_h_pt = paper_size_pt(args.paper_width_mm, args.paper_height_mm)

    pdfs = list(iter_pdfs(in_dir))
    if not pdfs:
        print("처리할 PDF가 없습니다 (*.pdf).")
        return

    print(f"입력 폴더: {in_dir}")
    print(f"출력 폴더: {out_dir}")
    print(f"대상 PDF 수: {len(pdfs)}")
    print(f"paper(mm): {args.paper_width_mm} x {args.paper_height_mm}")
    print(f"fit: {args.fit}, run: {args.run}")

    for idx, pdf_path in enumerate(pdfs, start=1):
        print(f"\n[{idx}/{len(pdfs)}] 처리 중: {pdf_path.name}")

        stage1_out = suffix_path(out_dir, pdf_path, args.stage1_suffix)
        stage2_out = suffix_path(out_dir, pdf_path, args.stage2_suffix)

        if args.run in ("stage1", "both"):
            normalize_to_paper_center_file(pdf_path, stage1_out, paper_w_pt, paper_h_pt, fit=args.fit)

        if args.run in ("stage2", "both"):
            stage2_in = stage1_out if args.run == "both" else pdf_path
            apply_margins_paper_center_file(
                stage2_in, stage2_out,
                paper_w_pt, paper_h_pt,
                args.left_odd, args.right_odd, args.top_odd, args.bottom_odd,
                args.left_even, args.right_even, args.top_even, args.bottom_even,
                args.fit,
                args.shift_x_odd, args.shift_y_odd,
                args.shift_x_even, args.shift_y_even,
            )

        if args.run == "both" and args.delete_stage1:
            if stage1_out.exists():
                stage1_out.unlink(missing_ok=True)

    print("\n완료.")

if __name__ == "__main__":
    main()
