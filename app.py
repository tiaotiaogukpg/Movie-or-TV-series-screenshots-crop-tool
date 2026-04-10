import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from tkinter import (
    BOTH,
    END,
    LEFT,
    RIGHT,
    W,
    X,
    Canvas,
    DISABLED,
    NORMAL,
    StringVar,
    Tk,
    filedialog,
    messagebox,
    ttk,
)

from PIL import Image, ImageTk


SUPPORTED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
RATIO_TOLERANCE = 0.02
TARGET_RATIO_16_9 = 16 / 9
TARGET_RATIO_CINEMA = 2.39
BLACK_THRESHOLD = 12
BLACK_PIXEL_RATIO = 0.98
MIN_CONSECUTIVE_BLACK_ROWS = 5
MIN_BLACK_BAR_THICKNESS = 8
AUTO_CROP_EXTRA_PIXELS = 2
SCAN_REGION_RATIO = 0.2
SAMPLE_STEP = 3
PREVIEW_MAX_SIZE = (520, 320)


@dataclass
class ProcessingSettings:
    mode: str
    manual_top_crop: int
    manual_bottom_crop: int
    output_width: int
    output_height: int
    scale_mode: str


def is_supported_image(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS


def list_supported_images(folder: Path) -> list[Path]:
    return [path for path in sorted(folder.iterdir()) if is_supported_image(path)]


def classify_ratio(width: int, height: int) -> str:
    if height <= 0:
        return "invalid"
    ratio = width / height
    if abs(ratio - TARGET_RATIO_16_9) <= RATIO_TOLERANCE:
        return "16:9"
    if abs(ratio - TARGET_RATIO_CINEMA) <= RATIO_TOLERANCE:
        return "2.39"
    return "other"


def row_is_black(image: Image.Image, y: int) -> bool:
    width = image.width
    pixels = image.load()
    total = 0
    near_black = 0

    for x in range(0, width, SAMPLE_STEP):
        pixel = pixels[x, y]
        if len(pixel) >= 3:
            r, g, b = pixel[:3]
        else:
            r = g = b = pixel
        total += 1
        if r < BLACK_THRESHOLD and g < BLACK_THRESHOLD and b < BLACK_THRESHOLD:
            near_black += 1

    return total > 0 and (near_black / total) >= BLACK_PIXEL_RATIO


def detect_black_bars(image: Image.Image) -> tuple[int, int]:
    rgb_image = image.convert("RGB")
    height = rgb_image.height
    scan_limit = max(1, int(height * SCAN_REGION_RATIO))

    top_last_black = -1
    consecutive = 0
    for y in range(scan_limit):
        if row_is_black(rgb_image, y):
            consecutive += 1
            top_last_black = y
            continue
        if consecutive >= MIN_CONSECUTIVE_BLACK_ROWS:
            break
        consecutive = 0
        top_last_black = -1

    top_crop = top_last_black + 1 if consecutive >= MIN_CONSECUTIVE_BLACK_ROWS else 0

    bottom_last_black = height
    consecutive = 0
    for y in range(height - 1, height - scan_limit - 1, -1):
        if row_is_black(rgb_image, y):
            consecutive += 1
            bottom_last_black = y
            continue
        if consecutive >= MIN_CONSECUTIVE_BLACK_ROWS:
            break
        consecutive = 0
        bottom_last_black = height

    bottom_crop = height - bottom_last_black if consecutive >= MIN_CONSECUTIVE_BLACK_ROWS else 0

    if top_crop < MIN_BLACK_BAR_THICKNESS:
        top_crop = 0
    if bottom_crop < MIN_BLACK_BAR_THICKNESS:
        bottom_crop = 0

    if top_crop > 0:
        top_crop = min(top_crop + AUTO_CROP_EXTRA_PIXELS, height - 1)
    if bottom_crop > 0:
        bottom_crop = min(bottom_crop + AUTO_CROP_EXTRA_PIXELS, height - 1)

    return top_crop, bottom_crop


def crop_image(image: Image.Image, top_crop: int, bottom_crop: int) -> Image.Image:
    if top_crop < 0 or bottom_crop < 0:
        raise ValueError("裁剪像素不能为负数。")
    if top_crop + bottom_crop >= image.height:
        raise ValueError("裁剪高度超过或等于图片高度。")
    if top_crop == 0 and bottom_crop == 0:
        return image.copy()
    return image.crop((0, top_crop, image.width, image.height - bottom_crop))


def resize_with_padding(image: Image.Image, target_width: int, target_height: int) -> Image.Image:
    src_ratio = image.width / image.height
    dst_ratio = target_width / target_height

    if src_ratio > dst_ratio:
        new_width = target_width
        new_height = max(1, round(target_width / src_ratio))
    else:
        new_height = target_height
        new_width = max(1, round(target_height * src_ratio))

    resized = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (target_width, target_height), (0, 0, 0))
    paste_x = (target_width - new_width) // 2
    paste_y = (target_height - new_height) // 2
    canvas.paste(resized.convert("RGB"), (paste_x, paste_y))
    return canvas


def resize_stretch(image: Image.Image, target_width: int, target_height: int) -> Image.Image:
    return image.resize((target_width, target_height), Image.Resampling.LANCZOS)


def process_image(image: Image.Image, settings: ProcessingSettings) -> tuple[Image.Image, str]:
    ratio_type = classify_ratio(image.width, image.height)
    if ratio_type == "2.39":
        raise RuntimeError("检测为 2.39:1，默认视为已无黑边，已跳过。")
    if ratio_type != "16:9":
        raise RuntimeError("图片比例异常，不属于 16:9，已跳过。")

    if settings.scale_mode == "fit":
        scaled = resize_with_padding(image, settings.output_width, settings.output_height)
    elif settings.scale_mode == "stretch":
        scaled = resize_stretch(image, settings.output_width, settings.output_height)
    else:
        raise ValueError("未知缩放模式。")

    if settings.mode == "auto":
        top_crop, bottom_crop = detect_black_bars(scaled)
        cropped = crop_image(scaled, top_crop, bottom_crop)
        return (
            cropped,
            (
                f"先缩放到 {scaled.width}x{scaled.height}，"
                f"再自动裁剪: 上 {top_crop}px / 下 {bottom_crop}px | "
                f"输出尺寸: {cropped.width}x{cropped.height}"
            ),
        )

    if settings.mode == "manual":
        top_crop = settings.manual_top_crop
        bottom_crop = settings.manual_bottom_crop
        cropped = crop_image(scaled, top_crop, bottom_crop)
        return (
            cropped,
            (
                f"先缩放到 {scaled.width}x{scaled.height}，"
                f"再手动裁剪: 上 {top_crop}px / 下 {bottom_crop}px | "
                f"输出尺寸: {cropped.width}x{cropped.height}"
            ),
        )

    if settings.mode == "scale_only":
        return scaled, f"仅缩放输出: {scaled.width}x{scaled.height}"

    raise ValueError("未知处理模式。")


def save_processed_image(image: Image.Image, output_path: Path, original_suffix: str) -> None:
    suffix = original_suffix.lower()
    save_image = image

    if suffix in {".jpg", ".jpeg"}:
        if save_image.mode != "RGB":
            save_image = save_image.convert("RGB")
        save_image.save(output_path, quality=100, subsampling=0, optimize=True)
        return

    if suffix == ".png":
        save_image.save(output_path, optimize=True)
        return

    if suffix == ".webp":
        if save_image.mode != "RGB":
            save_image = save_image.convert("RGB")
        save_image.save(output_path, quality=100, method=6)
        return

    save_image.save(output_path)


def make_preview_image(image: Image.Image, max_size: tuple[int, int]) -> Image.Image:
    preview = image.copy()
    preview.thumbnail(max_size, Image.Resampling.LANCZOS)
    return preview


class SnapshotCropApp:
    def __init__(self, root: Tk) -> None:
        self.root = root
        self.root.title("影视截图批量处理工具")
        self.root.geometry("1180x760")
        self.root.minsize(1080, 700)

        self.folder_path: Path | None = None
        self.image_files: list[Path] = []
        self.preview_source_path: Path | None = None
        self.preview_original_tk = None
        self.preview_processed_tk = None
        self.processing = False

        self.mode_var = StringVar(value="auto")
        self.output_width_var = StringVar(value="2560")
        self.output_height_var = StringVar(value="1440")
        self.manual_top_var = StringVar(value="0")
        self.manual_bottom_var = StringVar(value="0")
        self.scale_mode_var = StringVar(value="fit")
        self.folder_var = StringVar(value="未选择文件夹")
        self.preview_info_var = StringVar(value="选择文件夹后会自动加载第一张图片进行预览。")
        self.status_var = StringVar(value="已处理: 0 | 跳过: 0 | 错误: 0")

        self._build_ui()
        self._bind_preview_updates()
        self._update_control_states()

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=BOTH, expand=True)

        control_frame = ttk.LabelFrame(main, text="处理设置", padding=12)
        control_frame.pack(fill=X)

        top_row = ttk.Frame(control_frame)
        top_row.pack(fill=X, pady=(0, 10))
        ttk.Button(top_row, text="选择文件夹", command=self.select_folder).pack(side=LEFT)
        ttk.Label(top_row, textvariable=self.folder_var).pack(side=LEFT, padx=12)

        mode_frame = ttk.Frame(control_frame)
        mode_frame.pack(fill=X, pady=(0, 10))
        ttk.Label(mode_frame, text="处理模式:").pack(side=LEFT)
        ttk.Radiobutton(mode_frame, text="自动检测黑边", value="auto", variable=self.mode_var).pack(side=LEFT, padx=8)
        ttk.Radiobutton(mode_frame, text="手动裁剪", value="manual", variable=self.mode_var).pack(side=LEFT, padx=8)
        ttk.Radiobutton(mode_frame, text="仅缩放", value="scale_only", variable=self.mode_var).pack(side=LEFT, padx=8)

        manual_frame = ttk.Frame(control_frame)
        manual_frame.pack(fill=X, pady=(0, 10))
        ttk.Label(manual_frame, text="上裁剪像素:").pack(side=LEFT)
        self.manual_top_entry = ttk.Entry(manual_frame, width=8, textvariable=self.manual_top_var)
        self.manual_top_entry.pack(side=LEFT, padx=(6, 20))
        ttk.Label(manual_frame, text="下裁剪像素:").pack(side=LEFT)
        self.manual_bottom_entry = ttk.Entry(manual_frame, width=8, textvariable=self.manual_bottom_var)
        self.manual_bottom_entry.pack(side=LEFT, padx=(6, 20))

        output_frame = ttk.Frame(control_frame)
        output_frame.pack(fill=X, pady=(0, 10))
        ttk.Label(output_frame, text="统一缩放目标宽度:").pack(side=LEFT)
        self.output_width_entry = ttk.Entry(output_frame, width=8, textvariable=self.output_width_var)
        self.output_width_entry.pack(side=LEFT, padx=(6, 20))
        ttk.Label(output_frame, text="统一缩放目标高度:").pack(side=LEFT)
        self.output_height_entry = ttk.Entry(output_frame, width=8, textvariable=self.output_height_var)
        self.output_height_entry.pack(side=LEFT, padx=(6, 20))

        scale_frame = ttk.Frame(control_frame)
        scale_frame.pack(fill=X, pady=(0, 10))
        ttk.Label(scale_frame, text="统一缩放方式:").pack(side=LEFT)
        self.fit_radio = ttk.Radiobutton(
            scale_frame,
            text="保持比例 + 补黑边",
            value="fit",
            variable=self.scale_mode_var,
        )
        self.fit_radio.pack(side=LEFT, padx=8)
        self.stretch_radio = ttk.Radiobutton(
            scale_frame,
            text="拉伸填满",
            value="stretch",
            variable=self.scale_mode_var,
        )
        self.stretch_radio.pack(side=LEFT, padx=8)

        action_frame = ttk.Frame(control_frame)
        action_frame.pack(fill=X)
        ttk.Button(action_frame, text="刷新预览", command=self.refresh_preview).pack(side=LEFT)
        ttk.Button(action_frame, text="开始批量处理", command=self.start_batch_processing).pack(side=LEFT, padx=8)
        ttk.Label(action_frame, textvariable=self.status_var).pack(side=RIGHT)

        preview_frame = ttk.LabelFrame(main, text="预览", padding=12)
        preview_frame.pack(fill=BOTH, expand=True, pady=(12, 0))

        ttk.Label(preview_frame, textvariable=self.preview_info_var, anchor=W).pack(fill=X, pady=(0, 10))

        compare_frame = ttk.Frame(preview_frame)
        compare_frame.pack(fill=BOTH, expand=True)

        before_frame = ttk.LabelFrame(compare_frame, text="处理前", padding=8)
        before_frame.pack(side=LEFT, fill=BOTH, expand=True, padx=(0, 6))
        self.before_canvas = Canvas(before_frame, width=540, height=340, bg="#202020", highlightthickness=0)
        self.before_canvas.pack(fill=BOTH, expand=True)

        after_frame = ttk.LabelFrame(compare_frame, text="处理后", padding=8)
        after_frame.pack(side=RIGHT, fill=BOTH, expand=True, padx=(6, 0))
        self.after_canvas = Canvas(after_frame, width=540, height=340, bg="#202020", highlightthickness=0)
        self.after_canvas.pack(fill=BOTH, expand=True)

        log_frame = ttk.LabelFrame(main, text="日志", padding=12)
        log_frame.pack(fill=BOTH, expand=False, pady=(12, 0))
        self.log_text = ttk.Treeview(log_frame, columns=("message",), show="headings", height=8)
        self.log_text.heading("message", text="处理信息")
        self.log_text.column("message", width=1100, anchor=W)
        self.log_text.pack(fill=BOTH, expand=True)

    def _bind_preview_updates(self) -> None:
        self.mode_var.trace_add("write", lambda *_: self._on_settings_changed())
        self.scale_mode_var.trace_add("write", lambda *_: self._schedule_preview_refresh())
        for variable in (
            self.output_width_var,
            self.output_height_var,
            self.manual_top_var,
            self.manual_bottom_var,
        ):
            variable.trace_add("write", lambda *_: self._schedule_preview_refresh())

    def _on_settings_changed(self) -> None:
        self._update_control_states()
        self._schedule_preview_refresh()

    def _update_control_states(self) -> None:
        manual_state = NORMAL if self.mode_var.get() == "manual" else DISABLED
        scale_state = NORMAL

        self.manual_top_entry.config(state=manual_state)
        self.manual_bottom_entry.config(state=manual_state)
        self.output_width_entry.config(state=scale_state)
        self.output_height_entry.config(state=scale_state)
        self.fit_radio.config(state=scale_state)
        self.stretch_radio.config(state=scale_state)

    def _schedule_preview_refresh(self) -> None:
        if self.preview_source_path is None or self.processing:
            return
        self.root.after(200, self.refresh_preview)

    def add_log(self, message: str) -> None:
        self.log_text.insert("", END, values=(message,))
        children = self.log_text.get_children()
        if children:
            self.log_text.see(children[-1])

    def clear_log(self) -> None:
        for item in self.log_text.get_children():
            self.log_text.delete(item)

    def parse_settings(self) -> ProcessingSettings:
        try:
            output_width = int(self.output_width_var.get().strip())
            output_height = int(self.output_height_var.get().strip())
            manual_top = int(self.manual_top_var.get().strip())
            manual_bottom = int(self.manual_bottom_var.get().strip())
        except ValueError as exc:
            raise ValueError("输出尺寸和手动裁剪参数必须是整数。") from exc

        if output_width <= 0 or output_height <= 0:
            raise ValueError("目标输出宽度和高度必须大于 0。")
        if manual_top < 0 or manual_bottom < 0:
            raise ValueError("手动裁剪像素不能为负数。")

        return ProcessingSettings(
            mode=self.mode_var.get(),
            manual_top_crop=manual_top,
            manual_bottom_crop=manual_bottom,
            output_width=output_width,
            output_height=output_height,
            scale_mode=self.scale_mode_var.get(),
        )

    def select_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择截图文件夹")
        if not folder:
            return

        selected = Path(folder)
        self.folder_path = selected
        self.folder_var.set(str(selected))
        self.image_files = list_supported_images(selected)
        self.clear_log()
        self.status_var.set("已处理: 0 | 跳过: 0 | 错误: 0")

        if not self.image_files:
            self.preview_source_path = None
            self.preview_info_var.set("该文件夹中没有可处理的图片文件。")
            self._clear_canvas(self.before_canvas)
            self._clear_canvas(self.after_canvas)
            return

        self.preview_source_path = self.image_files[0]
        self.preview_info_var.set(f"当前预览文件: {self.preview_source_path.name}")
        self.refresh_preview()

    def _clear_canvas(self, canvas: Canvas) -> None:
        canvas.delete("all")
        canvas.create_text(
            canvas.winfo_reqwidth() // 2,
            canvas.winfo_reqheight() // 2,
            text="暂无预览",
            fill="white",
            font=("Microsoft YaHei UI", 14),
        )

    def refresh_preview(self) -> None:
        if self.preview_source_path is None:
            return

        try:
            settings = self.parse_settings()
            with Image.open(self.preview_source_path) as image:
                original = image.convert("RGB")
                processed, info = process_image(original, settings)
                self._display_preview(self.before_canvas, make_preview_image(original, PREVIEW_MAX_SIZE), "before")
                self._display_preview(self.after_canvas, make_preview_image(processed, PREVIEW_MAX_SIZE), "after")
                self.preview_info_var.set(f"当前预览文件: {self.preview_source_path.name} | {info}")
        except Exception as exc:
            self._clear_canvas(self.after_canvas)
            self.preview_info_var.set(f"预览失败: {exc}")
            try:
                with Image.open(self.preview_source_path) as image:
                    self._display_preview(
                        self.before_canvas,
                        make_preview_image(image.convert("RGB"), PREVIEW_MAX_SIZE),
                        "before",
                    )
            except Exception:
                self._clear_canvas(self.before_canvas)

    def _display_preview(self, canvas: Canvas, image: Image.Image, slot: str) -> None:
        canvas.delete("all")
        tk_image = ImageTk.PhotoImage(image)
        canvas_width = max(canvas.winfo_width(), int(canvas["width"]))
        canvas_height = max(canvas.winfo_height(), int(canvas["height"]))
        canvas.create_image(canvas_width // 2, canvas_height // 2, image=tk_image, anchor="center")
        if slot == "before":
            self.preview_original_tk = tk_image
        else:
            self.preview_processed_tk = tk_image

    def start_batch_processing(self) -> None:
        if self.processing:
            messagebox.showinfo("处理中", "当前已有任务在处理中，请稍候。")
            return

        if self.folder_path is None or not self.image_files:
            messagebox.showwarning("未选择图片", "请先选择包含截图的文件夹。")
            return

        try:
            settings = self.parse_settings()
        except Exception as exc:
            messagebox.showerror("参数错误", str(exc))
            return

        if not messagebox.askyesno("确认处理", "预览确认无误后，是否开始批量处理当前文件夹中的图片？"):
            return

        self.processing = True
        self.clear_log()
        self.status_var.set("已处理: 0 | 跳过: 0 | 错误: 0")
        worker = threading.Thread(target=self._process_batch, args=(settings,), daemon=True)
        worker.start()

    def _process_batch(self, settings: ProcessingSettings) -> None:
        processed_count = 0
        skipped_count = 0
        error_count = 0
        output_dir = self.folder_path / "processed_output"
        output_dir.mkdir(exist_ok=True)

        for image_path in self.image_files:
            try:
                with Image.open(image_path) as source_image:
                    source_image.load()
                    result, info = process_image(source_image, settings)
                    output_path = output_dir / f"processed_{image_path.name}"
                    save_processed_image(result, output_path, image_path.suffix)
                    processed_count += 1
                    self.root.after(0, self.add_log, f"[已处理] {image_path.name} -> {output_path.name} | {info}")
            except RuntimeError as exc:
                skipped_count += 1
                self.root.after(0, self.add_log, f"[已跳过] {image_path.name} | {exc}")
            except Exception as exc:
                error_count += 1
                self.root.after(0, self.add_log, f"[错误] {image_path.name} | {exc}")
                traceback.print_exc()
            finally:
                self.root.after(
                    0,
                    self.status_var.set,
                    f"已处理: {processed_count} | 跳过: {skipped_count} | 错误: {error_count}",
                )

        self.processing = False
        self.root.after(
            0,
            lambda: messagebox.showinfo(
                "处理完成",
                (
                    f"批量处理完成。\n\n"
                    f"已处理: {processed_count}\n"
                    f"跳过: {skipped_count}\n"
                    f"错误: {error_count}\n\n"
                    f"输出目录:\n{output_dir}"
                ),
            ),
        )


def main() -> None:
    Image.MAX_IMAGE_PIXELS = None
    root = Tk()
    style = ttk.Style()
    if "vista" in style.theme_names():
        style.theme_use("vista")
    app = SnapshotCropApp(root)
    app._clear_canvas(app.before_canvas)
    app._clear_canvas(app.after_canvas)
    root.mainloop()


if __name__ == "__main__":
    main()
