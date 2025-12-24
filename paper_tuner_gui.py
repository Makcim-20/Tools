# paper_tuner_gui_export_scale_with_fontguide_drag_apply_pan_center.py
#
# 통합본:
# - 중심선(가로/세로)
# - 폰트 가이드: 표시/pt 변경은 '적용' 버튼 / 드래그로 위치 이동
# - View Zoom(프리뷰 표시만 확대/축소): Spinbox + +/- + Ctrl+휠
# - 줌 상태에서 드래그 패닝(pan): 왼쪽 버튼 드래그로 이동 (가이드 박스 잡으면 가이드 이동 우선)
# - 프리뷰 기본값: 가운데 정렬 (캔버스보다 이미지가 작으면 자동 중앙 배치)
# - Export: 새 PDF 저장
#
# 설치:
#   pip install pymupdf pillow
#
# 실행:
#   python paper_tuner_gui_export_scale_with_fontguide_drag_apply_pan_center.py

import tkinter as tk
from tkinter import filedialog, messagebox
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image, ImageTk, ImageDraw, ImageFont

MM_PER_INCH = 25.4
MM_TO_PT = 72.0 / 25.4

def mm_to_px(mm: float, dpi: int) -> int:
    return int(round(mm * dpi / MM_PER_INCH))

def mm_to_pt(mm: float) -> float:
    return mm * MM_TO_PT

@dataclass
class PageSpec:
    left_mm: float = 15.0
    right_mm: float = 15.0
    top_mm: float = 18.0
    bottom_mm: float = 20.0
    shift_x_mm: float = 0.0
    shift_y_mm: float = 0.0

@dataclass
class PaperSpec:
    width_mm: float = 176.0
    height_mm: float = 250.0

@dataclass
class Config:
    dpi: int = 150
    fit: str = "contain"
    global_scale: float = 1.0
    paper: PaperSpec = field(default_factory=PaperSpec)
    odd: PageSpec = field(default_factory=PageSpec)
    even: PageSpec = field(default_factory=PageSpec)

    # font guide
    show_font_guide: bool = False
    guide_pt: int = 11

def place_page(dst_page: fitz.Page, src_doc: fitz.Document, src_index: int,
               target_rect: fitz.Rect, fit: str,
               shift_x_pt: float = 0.0, shift_y_pt: float = 0.0,
               global_scale: float = 1.0):
    sp = src_doc.load_page(src_index)
    sb = sp.rect

    sx = target_rect.width / sb.width
    sy = target_rect.height / sb.height
    base_scale = min(sx, sy) if fit == "contain" else max(sx, sy)
    scale = base_scale * float(global_scale)

    pw = sb.width * scale
    ph = sb.height * scale

    x0 = target_rect.x0 + (target_rect.width - pw) / 2.0 + shift_x_pt
    y0 = target_rect.y0 + (target_rect.height - ph) / 2.0 + shift_y_pt
    place_rect = fitz.Rect(x0, y0, x0 + pw, y0 + ph)

    dst_page.show_pdf_page(place_rect, src_doc, src_index)

class PaperTunerApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("PDF WYSIWYG 튜너 + Export + Global Scale + Drag Font Guide + View Zoom + Pan + Center")

        self.cfg = Config()
        self.doc = None
        self.pdf_path = None
        self.page_index = 0
        self.preview_imgtk = None

        # Font guide drag state (paper px coords)
        self.guide_x_px = 12
        self.guide_y_px = 40
        self._dragging_guide = False
        self._drag_offset_x = 0
        self._drag_offset_y = 0

        # panning state
        self._panning = False

        # last paper size px
        self._last_paper_w_px = None
        self._last_paper_h_px = None

        # display scale: paper_px * _last_disp_scale = canvas_px
        self._last_disp_scale = 1.0
        self._last_disp_w = None
        self._last_disp_h = None

        # image origin on canvas (canvas coords, scroll-region coordinates)
        self._img_origin_x = 0
        self._img_origin_y = 0

        self._build_ui()

    # ---------------- UI ----------------
    def _build_ui(self):
        top = tk.Frame(self.root)
        top.pack(fill="x", padx=8, pady=6)

        tk.Button(top, text="PDF 열기", command=self.open_pdf).pack(side="left")
        tk.Button(top, text="PDF 저장(Export)", command=self.export_pdf).pack(side="left", padx=6)

        self.lbl_file = tk.Label(top, text="(파일 없음)", anchor="w")
        self.lbl_file.pack(side="left", padx=10, fill="x", expand=True)

        nav = tk.Frame(self.root)
        nav.pack(fill="x", padx=8, pady=4)

        tk.Button(nav, text="◀ 이전", command=self.prev_page).pack(side="left")
        tk.Button(nav, text="다음 ▶", command=self.next_page).pack(side="left", padx=6)

        self.lbl_page = tk.Label(nav, text="페이지: - / -")
        self.lbl_page.pack(side="left", padx=10)

        tk.Label(nav, text="프리뷰 DPI").pack(side="left")
        self.var_dpi = tk.IntVar(value=self.cfg.dpi)
        tk.Spinbox(nav, from_=72, to=300, increment=10, width=6,
                   textvariable=self.var_dpi, command=self.on_params_changed).pack(side="left", padx=6)

        tk.Label(nav, text="fit").pack(side="left")
        self.var_fit = tk.StringVar(value=self.cfg.fit)
        tk.OptionMenu(nav, self.var_fit, "contain", "cover",
                      command=lambda _: self.on_params_changed()).pack(side="left", padx=6)

        self.var_guides = tk.BooleanVar(value=True)
        tk.Checkbutton(nav, text="가이드 표시", variable=self.var_guides, command=self.render_preview).pack(side="left", padx=10)

        # View Zoom (프리뷰 표시 전용)
        tk.Label(nav, text="View Zoom(%)").pack(side="left", padx=(12, 2))
        self.var_view_zoom = tk.IntVar(value=100)
        tk.Spinbox(nav, from_=25, to=400, increment=25, width=6,
                   textvariable=self.var_view_zoom, command=self.render_preview).pack(side="left", padx=4)
        tk.Button(nav, text="＋", command=self.view_zoom_in).pack(side="left")
        tk.Button(nav, text="－", command=self.view_zoom_out).pack(side="left", padx=(2, 0))

        main = tk.Frame(self.root)
        main.pack(fill="both", expand=True, padx=8, pady=8)

        controls = tk.Frame(main)
        controls.pack(side="left", fill="y")

        preview = tk.Frame(main, bd=1, relief="sunken")
        preview.pack(side="right", fill="both", expand=True)

        # Canvas + scrollbars
        self.canvas = tk.Canvas(preview, bg="gray90")
        ysb = tk.Scrollbar(preview, orient="vertical", command=self.canvas.yview)
        xsb = tk.Scrollbar(preview, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)

        ysb.pack(side="right", fill="y")
        xsb.pack(side="bottom", fill="x")
        self.canvas.pack(side="left", fill="both", expand=True)

        # mouse bindings
        self.canvas.bind("<Button-1>", self.on_canvas_click)
        self.canvas.bind("<B1-Motion>", self.on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_release)
        self.canvas.bind("<MouseWheel>", self.on_mousewheel)  # ctrl+wheel zoom, else scroll

        # ---- Paper size ----
        paper_box = tk.LabelFrame(controls, text="용지 크기")
        paper_box.pack(fill="x", pady=4)

        self.var_paper_preset = tk.StringVar(value="B5")
        preset_row = tk.Frame(paper_box)
        preset_row.pack(fill="x", pady=2)
        tk.Label(preset_row, text="Preset", width=8, anchor="w").pack(side="left")
        tk.OptionMenu(preset_row, self.var_paper_preset, "B5", "A4", "Custom",
                      command=lambda _: self.on_paper_preset_changed()).pack(side="left", fill="x", expand=True)

        wh_row = tk.Frame(paper_box)
        wh_row.pack(fill="x", pady=2)
        tk.Label(wh_row, text="W(mm)", width=8, anchor="w").pack(side="left")
        self.var_paper_w = tk.DoubleVar(value=self.cfg.paper.width_mm)
        tk.Entry(wh_row, textvariable=self.var_paper_w, width=8).pack(side="left", padx=4)
        tk.Label(wh_row, text="H(mm)", width=6, anchor="w").pack(side="left")
        self.var_paper_h = tk.DoubleVar(value=self.cfg.paper.height_mm)
        tk.Entry(wh_row, textvariable=self.var_paper_h, width=8).pack(side="left", padx=4)
        tk.Button(wh_row, text="적용", command=self.apply_paper_size).pack(side="left", padx=6)

        # ---- Font guide ----
        guide_box = tk.LabelFrame(controls, text="폰트 사이즈 가이드(프리뷰 오버레이)")
        guide_box.pack(fill="x", pady=4)

        self.var_font_guide = tk.BooleanVar(value=False)
        tk.Checkbutton(guide_box, text="폰트 가이드 표시", variable=self.var_font_guide,
                       command=self.on_font_guide_toggle).pack(anchor="w")

        rowg = tk.Frame(guide_box)
        rowg.pack(fill="x", pady=2)
        tk.Label(rowg, text="Guide pt", width=8, anchor="w").pack(side="left")
        self.var_guide_pt_ui = tk.IntVar(value=self.cfg.guide_pt)
        tk.Spinbox(rowg, from_=6, to=36, increment=1, width=6,
                   textvariable=self.var_guide_pt_ui).pack(side="left")
        tk.Button(rowg, text="적용", command=self.apply_font_guide_settings).pack(side="left", padx=8)
        tk.Label(rowg, text="(pt 변경 후 적용 클릭)", anchor="w").pack(side="left", padx=6)

        # ---- Global scale ----
        scale_box = tk.LabelFrame(controls, text="전체 확대/축소(%) — 컨텐츠 크기만 조절")
        scale_box.pack(fill="x", pady=4)
        self.ctrl_scale = self._make_slider_entry(scale_box, "Scale", 60, 140, 1.0, self.on_scale_changed)
        self.ctrl_scale["var"].set(100.0)

        # ---- Scope ----
        self.var_scope = tk.StringVar(value="all")
        scope_box = tk.LabelFrame(controls, text="편집 대상(여백/이동)")
        scope_box.pack(fill="x", pady=4)
        tk.Radiobutton(scope_box, text="전체(홀/짝 동시 적용)", value="all",
                       variable=self.var_scope, command=self.load_controls_from_cfg).pack(anchor="w")
        tk.Radiobutton(scope_box, text="홀수 페이지(1,3,5...)", value="odd",
                       variable=self.var_scope, command=self.load_controls_from_cfg).pack(anchor="w")
        tk.Radiobutton(scope_box, text="짝수 페이지(2,4,6...)", value="even",
                       variable=self.var_scope, command=self.load_controls_from_cfg).pack(anchor="w")

        # ---- Margins ----
        margins_box = tk.LabelFrame(controls, text="여백(mm) — 내부 컨텐츠 박스")
        margins_box.pack(fill="x", pady=4)

        self.ctrl_left = self._make_slider_entry(margins_box, "Left", 0, 50, 1.0, self.on_control_changed)
        self.ctrl_right = self._make_slider_entry(margins_box, "Right", 0, 50, 1.0, self.on_control_changed)
        self.ctrl_top = self._make_slider_entry(margins_box, "Top", 0, 50, 1.0, self.on_control_changed)
        self.ctrl_bottom = self._make_slider_entry(margins_box, "Bottom", 0, 50, 1.0, self.on_control_changed)

        # ---- Shift ----
        shift_box = tk.LabelFrame(controls, text="미세 이동(mm) — 컨텐츠 평행 이동")
        shift_box.pack(fill="x", pady=4)

        self.ctrl_shiftx = self._make_slider_entry(shift_box, "Shift X", -20, 20, 1.0, self.on_control_changed)
        self.ctrl_shifty = self._make_slider_entry(shift_box, "Shift Y", -20, 20, 1.0, self.on_control_changed)

        self.load_controls_from_cfg()

    def _make_slider_entry(self, parent, label, frm, to, res, on_change):
        row = tk.Frame(parent)
        row.pack(fill="x", pady=2)

        tk.Label(row, text=label, width=8, anchor="w").pack(side="left")

        var = tk.DoubleVar(value=0.0)
        tk.Scale(row, from_=frm, to=to, resolution=res, orient="horizontal",
                 variable=var, command=lambda _=None: on_change()).pack(side="left", fill="x", expand=True)

        entry = tk.Entry(row, width=7)
        entry.pack(side="left", padx=6)

        def sync_entry(*_):
            try:
                entry.delete(0, "end")
                entry.insert(0, f"{var.get():.0f}")
            except tk.TclError:
                pass

        def apply_entry(event=None):
            try:
                var.set(float(entry.get().strip()))
                on_change()
            except ValueError:
                messagebox.showwarning("입력 오류", f"{label}: 숫자를 입력해 주세요.")
                sync_entry()

        var.trace_add("write", sync_entry)
        entry.bind("<Return>", apply_entry)
        entry.bind("<FocusOut>", apply_entry)
        sync_entry()

        return {"var": var, "entry": entry}

    # ---------------- View zoom helpers ----------------
    def view_zoom_in(self):
        v = int(self.var_view_zoom.get())
        self.var_view_zoom.set(min(400, v + 25))
        self.render_preview()

    def view_zoom_out(self):
        v = int(self.var_view_zoom.get())
        self.var_view_zoom.set(max(25, v - 25))
        self.render_preview()

    def on_mousewheel(self, event):
        # Windows: Ctrl pressed => zoom; else vertical scroll
        ctrl_pressed = (event.state & 0x0004) != 0
        if ctrl_pressed:
            step = 25 if event.delta > 0 else -25
            v = int(self.var_view_zoom.get())
            self.var_view_zoom.set(min(400, max(25, v + step)))
            self.render_preview()
        else:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    # ---------------- Paper methods ----------------
    def on_paper_preset_changed(self):
        preset = self.var_paper_preset.get()
        if preset == "B5":
            self.var_paper_w.set(176.0)
            self.var_paper_h.set(250.0)
        elif preset == "A4":
            self.var_paper_w.set(210.0)
            self.var_paper_h.set(297.0)
        self.apply_paper_size()

    def apply_paper_size(self):
        try:
            w = float(self.var_paper_w.get())
            h = float(self.var_paper_h.get())
            if w <= 0 or h <= 0:
                raise ValueError
            self.cfg.paper.width_mm = w
            self.cfg.paper.height_mm = h
            self.render_preview()
        except Exception:
            messagebox.showwarning("입력 오류", "용지 크기(W/H)는 양수 숫자여야 합니다.")

    # ---------------- Font guide ----------------
    def on_font_guide_toggle(self):
        self.cfg.show_font_guide = bool(self.var_font_guide.get())
        self.render_preview()

    def apply_font_guide_settings(self):
        try:
            self.cfg.guide_pt = int(self.var_guide_pt_ui.get())
        except Exception:
            messagebox.showwarning("입력 오류", "Guide pt는 정수여야 합니다.")
            return
        self.render_preview()

    # ---------------- Coordinate mapping ----------------
    def _canvas_to_paper_px(self, cx: int, cy: int):
        # canvas 좌표(스크롤 반영된 scrollregion 좌표) -> paper px
        if self._last_disp_scale <= 0:
            return None, None
        px = (cx - self._img_origin_x) / self._last_disp_scale
        py = (cy - self._img_origin_y) / self._last_disp_scale
        return int(round(px)), int(round(py))

    # ---------------- Font guide box helpers ----------------
    def _current_guide_box(self, dpi: int, paper_w_px: int):
        pt = int(self.cfg.guide_pt)
        px_size = max(6, int(round(pt * dpi / 72.0)))
        pad = 10
        box_w = int(paper_w_px * 0.92)
        box_h = int(px_size * 3.2) + 2 * pad
        x0 = int(self.guide_x_px)
        y0 = int(self.guide_y_px)
        return (x0, y0, x0 + box_w, y0 + box_h)

    def _clamp_guide_position(self, dpi: int, paper_w_px: int, paper_h_px: int):
        x0, y0, x1, y1 = self._current_guide_box(dpi, paper_w_px)
        dx = 0
        dy = 0
        if x0 < 0:
            dx = -x0
        elif x1 > paper_w_px:
            dx = paper_w_px - x1
        if y0 < 0:
            dy = -y0
        elif y1 > paper_h_px:
            dy = paper_h_px - y1
        self.guide_x_px += dx
        self.guide_y_px += dy

    # ---------------- Canvas click/drag/release (guide drag or pan) ----------------
    def on_canvas_click(self, event):
        if self._last_paper_w_px is None:
            return

        # scroll 반영된 canvas 좌표
        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        px, py = self._canvas_to_paper_px(cx, cy)

        # 1) 가이드 박스 잡으면 가이드 드래그 우선
        if self.cfg.show_font_guide and px is not None:
            box = self._current_guide_box(self.cfg.dpi, self._last_paper_w_px)
            x0, y0, x1, y1 = box
            if x0 <= px <= x1 and y0 <= py <= y1:
                self._dragging_guide = True
                self._drag_offset_x = px - self.guide_x_px
                self._drag_offset_y = py - self.guide_y_px
                self._panning = False
                return

        # 2) 아니면 패닝 시작
        self._panning = True
        self.canvas.scan_mark(event.x, event.y)

    def on_canvas_drag(self, event):
        # 1) 가이드 드래그
        if self._dragging_guide and self._last_paper_w_px is not None:
            cx = self.canvas.canvasx(event.x)
            cy = self.canvas.canvasy(event.y)
            px, py = self._canvas_to_paper_px(cx, cy)
            if px is None:
                return
            self.guide_x_px = px - self._drag_offset_x
            self.guide_y_px = py - self._drag_offset_y
            self._clamp_guide_position(self.cfg.dpi, self._last_paper_w_px, self._last_paper_h_px)
            self.render_preview()
            return

        # 2) 패닝
        if self._panning:
            self.canvas.scan_dragto(event.x, event.y, gain=1)

    def on_canvas_release(self, event):
        self._dragging_guide = False
        self._panning = False

    # ---------------- Other params ----------------
    def on_scale_changed(self):
        self.cfg.global_scale = float(self.ctrl_scale["var"].get()) / 100.0
        self.render_preview()

    def on_params_changed(self):
        self.cfg.dpi = int(self.var_dpi.get())
        self.cfg.fit = self.var_fit.get()
        self.render_preview()

    # ---------------- PDF open/nav ----------------
    def open_pdf(self):
        path = filedialog.askopenfilename(filetypes=[("PDF files", "*.pdf")])
        if not path:
            return
        self._load_pdf(Path(path))

    def _load_pdf(self, path: Path):
        try:
            if self.doc:
                self.doc.close()
            self.doc = fitz.open(str(path))
            self.pdf_path = path
            self.page_index = 0
            self.lbl_file.config(text=str(path))
            self._update_page_label()
            self.render_preview()
        except Exception as e:
            messagebox.showerror("오류", f"PDF 열기 실패: {e}")

    def _update_page_label(self):
        if not self.doc:
            self.lbl_page.config(text="페이지: - / -")
            return
        self.lbl_page.config(text=f"페이지: {self.page_index+1} / {self.doc.page_count}")

    def prev_page(self):
        if not self.doc:
            return
        self.page_index = max(0, self.page_index - 1)
        self._update_page_label()
        self.render_preview()

    def next_page(self):
        if not self.doc:
            return
        self.page_index = min(self.doc.page_count - 1, self.page_index + 1)
        self._update_page_label()
        self.render_preview()

    # ---------------- Scope + controls ----------------
    def load_controls_from_cfg(self):
        scope = self.var_scope.get()
        spec = self.cfg.odd if scope in ("all", "odd") else self.cfg.even

        self.ctrl_left["var"].set(spec.left_mm)
        self.ctrl_right["var"].set(spec.right_mm)
        self.ctrl_top["var"].set(spec.top_mm)
        self.ctrl_bottom["var"].set(spec.bottom_mm)
        self.ctrl_shiftx["var"].set(spec.shift_x_mm)
        self.ctrl_shifty["var"].set(spec.shift_y_mm)

        self.ctrl_scale["var"].set(self.cfg.global_scale * 100.0)
        self.var_font_guide.set(self.cfg.show_font_guide)
        self.var_guide_pt_ui.set(self.cfg.guide_pt)

        self.on_params_changed()

    def on_control_changed(self):
        scope = self.var_scope.get()
        values = PageSpec(
            left_mm=float(self.ctrl_left["var"].get()),
            right_mm=float(self.ctrl_right["var"].get()),
            top_mm=float(self.ctrl_top["var"].get()),
            bottom_mm=float(self.ctrl_bottom["var"].get()),
            shift_x_mm=float(self.ctrl_shiftx["var"].get()),
            shift_y_mm=float(self.ctrl_shifty["var"].get()),
        )
        if scope == "odd":
            self.cfg.odd = values
        elif scope == "even":
            self.cfg.even = values
        else:
            self.cfg.odd = values
            self.cfg.even = PageSpec(**values.__dict__)
        self.render_preview()

    # ---------------- Preview helpers ----------------
    def is_odd_page(self) -> bool:
        return (self.page_index + 1) % 2 == 1

    def spec_for_page_no(self, page_no_1based: int) -> PageSpec:
        return self.cfg.odd if (page_no_1based % 2 == 1) else self.cfg.even

    def _draw_font_guide_overlay(self, base_img: Image.Image, dpi: int):
        pt = int(self.cfg.guide_pt)
        px_size = max(6, int(round(pt * dpi / 72.0)))

        overlay = Image.new("RGBA", base_img.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        try:
            font = ImageFont.truetype("arial.ttf", px_size)
        except Exception:
            font = ImageFont.load_default()

        english = "The quick brown fox jumps over the lazy dog. 0123456789"
        hanja = "天地玄黃 宇宙洪荒 仁義禮智信"

        pad = 10
        x = int(self.guide_x_px)
        y = int(self.guide_y_px)
        box_w = int(base_img.size[0] * 0.92)
        box_h = int(px_size * 3.2) + 2 * pad

        d.rounded_rectangle([x, y, x + box_w, y + box_h], radius=12,
                            fill=(255, 255, 255, 160), outline=(0, 0, 0, 90), width=2)
        d.text((x + pad, y + pad), f"Font guide: {pt} pt  (~{px_size}px at dpi={dpi})", fill=(0, 0, 0, 220), font=font)
        d.text((x + pad, y + pad + int(px_size * 1.1)), english, fill=(0, 0, 0, 220), font=font)
        d.text((x + pad, y + pad + int(px_size * 2.2)), hanja, fill=(0, 0, 0, 220), font=font)

        return Image.alpha_composite(base_img.convert("RGBA"), overlay).convert("RGB")

    def render_preview(self):
        if not self.doc:
            return

        dpi = int(self.var_dpi.get())
        self.cfg.dpi = dpi
        self.cfg.fit = self.var_fit.get()
        self.cfg.global_scale = float(self.ctrl_scale["var"].get()) / 100.0
        self.cfg.show_font_guide = bool(self.var_font_guide.get())

        paper_w_px = mm_to_px(self.cfg.paper.width_mm, dpi)
        paper_h_px = mm_to_px(self.cfg.paper.height_mm, dpi)
        self._last_paper_w_px = paper_w_px
        self._last_paper_h_px = paper_h_px

        page = self.doc.load_page(self.page_index)
        pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0), alpha=False)
        src = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

        spec = self.spec_for_page_no(self.page_index + 1)

        left_px = mm_to_px(spec.left_mm, dpi)
        right_px = mm_to_px(spec.right_mm, dpi)
        top_px = mm_to_px(spec.top_mm, dpi)
        bottom_px = mm_to_px(spec.bottom_mm, dpi)

        target_w = max(1, paper_w_px - left_px - right_px)
        target_h = max(1, paper_h_px - top_px - bottom_px)

        sw, sh = src.size
        sx = target_w / sw
        sy = target_h / sh
        base_scale = min(sx, sy) if self.cfg.fit == "contain" else max(sx, sy)
        scale = base_scale * self.cfg.global_scale

        pw = int(round(sw * scale))
        ph = int(round(sh * scale))
        resized = src.resize((pw, ph), resample=Image.BICUBIC)

        shift_x = mm_to_px(spec.shift_x_mm, dpi)
        shift_y = mm_to_px(spec.shift_y_mm, dpi)

        x0 = left_px + (target_w - pw) // 2 + shift_x
        y0 = top_px + (target_h - ph) // 2 + shift_y

        canvas_img = Image.new("RGB", (paper_w_px, paper_h_px), "white")
        canvas_img.paste(resized, (x0, y0))

        if self.var_guides.get():
            draw = ImageDraw.Draw(canvas_img)
            # paper border
            draw.rectangle([0, 0, paper_w_px - 1, paper_h_px - 1], outline="black", width=2)
            # target rect border
            draw.rectangle([left_px, top_px, paper_w_px - right_px - 1, paper_h_px - bottom_px - 1],
                           outline="gray", width=2)
            # center lines
            cx = paper_w_px // 2
            cy = paper_h_px // 2
            draw.line([cx, 0, cx, paper_h_px], fill="lightgray", width=1)
            draw.line([0, cy, paper_w_px, cy], fill="lightgray", width=1)

            tag = "홀수(odd)" if self.is_odd_page() else "짝수(even)"
            draw.text((10, 10),
                      f"{tag} | paper {self.cfg.paper.width_mm:.0f}x{self.cfg.paper.height_mm:.0f}mm | scale {self.cfg.global_scale*100:.0f}%",
                      fill="black")

        if self.cfg.show_font_guide:
            self._clamp_guide_position(dpi, paper_w_px, paper_h_px)
            canvas_img = self._draw_font_guide_overlay(canvas_img, dpi)

        self._display_on_canvas(canvas_img)

    def _display_on_canvas(self, img: Image.Image):
        self.root.update_idletasks()
        cw = max(300, self.canvas.winfo_width())
        ch = max(300, self.canvas.winfo_height())

        iw, ih = img.size
        base_fit = min(cw / iw, ch / ih)

        view_zoom = max(0.25, min(4.0, float(self.var_view_zoom.get()) / 100.0))
        disp_scale = base_fit * view_zoom

        disp_w = int(round(iw * disp_scale))
        disp_h = int(round(ih * disp_scale))
        disp = img.resize((disp_w, disp_h), Image.BICUBIC)

        self._last_disp_scale = disp_scale
        self._last_disp_w = disp_w
        self._last_disp_h = disp_h

        # center alignment when image smaller than canvas
        origin_x = max(0, (cw - disp_w) // 2)
        origin_y = max(0, (ch - disp_h) // 2)
        self._img_origin_x = origin_x
        self._img_origin_y = origin_y

        self.preview_imgtk = ImageTk.PhotoImage(disp)
        self.canvas.delete("all")
        self.canvas.create_image(origin_x, origin_y, image=self.preview_imgtk, anchor="nw")

        # scrollregion: at least canvas size so centering is stable
        scroll_w = max(disp_w + origin_x * 2, cw)
        scroll_h = max(disp_h + origin_y * 2, ch)
        self.canvas.config(scrollregion=(0, 0, scroll_w, scroll_h))

    # ---------------- Export ----------------
    def export_pdf(self):
        if not self.doc:
            messagebox.showinfo("안내", "먼저 PDF를 여세요.")
            return

        try:
            self.cfg.fit = self.var_fit.get()
            self.cfg.dpi = int(self.var_dpi.get())
            self.cfg.paper.width_mm = float(self.var_paper_w.get())
            self.cfg.paper.height_mm = float(self.var_paper_h.get())
            self.cfg.global_scale = float(self.ctrl_scale["var"].get()) / 100.0
        except Exception:
            pass

        default_name = (self.pdf_path.stem + "_export.pdf") if self.pdf_path else "export.pdf"
        out_path = filedialog.asksaveasfilename(defaultextension=".pdf",
                                                filetypes=[("PDF files", "*.pdf")],
                                                initialfile=default_name)
        if not out_path:
            return

        try:
            self._export_pdf_to(Path(out_path))
            messagebox.showinfo("완료", f"PDF 저장 완료:\n{out_path}")
        except Exception as e:
            messagebox.showerror("저장 실패", str(e))

    def _export_pdf_to(self, out_path: Path):
        paper_w_pt = mm_to_pt(self.cfg.paper.width_mm)
        paper_h_pt = mm_to_pt(self.cfg.paper.height_mm)

        dst = fitz.open()
        total = self.doc.page_count

        prog = tk.Toplevel(self.root)
        prog.title("저장 중")
        lbl = tk.Label(prog, text="처리 중...")
        lbl.pack(padx=14, pady=10)
        bar = tk.Label(prog, text="")
        bar.pack(padx=14, pady=6)

        def update_progress(i):
            lbl.config(text=f"{i}/{total} 페이지 처리 중...")
            bar.config(text="█" * int(30 * (i / total)))
            self.root.update_idletasks()

        for i in range(total):
            page_no = i + 1
            spec = self.cfg.odd if (page_no % 2 == 1) else self.cfg.even

            target = fitz.Rect(
                mm_to_pt(spec.left_mm),
                mm_to_pt(spec.top_mm),
                paper_w_pt - mm_to_pt(spec.right_mm),
                paper_h_pt - mm_to_pt(spec.bottom_mm),
            )

            dp = dst.new_page(width=paper_w_pt, height=paper_h_pt)
            place_page(dp, self.doc, i, target, fit=self.cfg.fit,
                       shift_x_pt=mm_to_pt(spec.shift_x_mm),
                       shift_y_pt=mm_to_pt(spec.shift_y_mm),
                       global_scale=self.cfg.global_scale)

            if (i + 1) % 5 == 0 or (i + 1) == total:
                update_progress(i + 1)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        dst.save(str(out_path))
        dst.close()
        prog.destroy()

def main():
    root = tk.Tk()
    root.geometry("1360x840")
    PaperTunerApp(root)
    root.mainloop()

if __name__ == "__main__":
    main()
