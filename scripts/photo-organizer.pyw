import argparse
import json
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

sys.dont_write_bytecode = True

from PIL import Image, ImageOps, ImageTk

from photo_organizer_core import existing_assignments, existing_tags, image_number, list_images


POST_FOLDER = Path(__file__).resolve().parents[1] / "content" / "post"


class PhotoOrganizer:
    def __init__(self, root, initial_folder, start_number=None):
        self.root = root
        self.folder = None
        self.photos = []
        self.position = 0
        self.tags = []
        self.existing = {}
        self.decisions = {}
        self.pending_export = False
        self.image = None
        self.preview = None
        self.resize_job = None

        root.title("博客照片整理")
        root.geometry("1120x740")
        root.minsize(660, 585)
        root.configure(background="#f4f3ef")
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(1, weight=1)

        style = ttk.Style(root)
        style.theme_use("clam")
        for widget in ("TFrame", "TLabel", "TCheckbutton"):
            style.configure(widget, background="#f4f3ef", foreground="#202c27")
        style.configure("TButton", padding=(9, 5))
        style.configure("Primary.TButton", background="#d7e9dd", foreground="#163b2d")
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 16, "bold"))
        style.configure("Secondary.TLabel", foreground="#535c57")

        header = ttk.Frame(root, padding=(16, 12))
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="照片整理", style="Title.TLabel").grid(row=0, column=0)
        self.folder_label = ttk.Label(header, style="Secondary.TLabel", wraplength=520)
        self.folder_label.grid(row=0, column=1, sticky="w", padx=14)
        ttk.Button(header, text="打开文件夹…", command=self.choose_folder).grid(row=0, column=2)

        body = ttk.Frame(root, padding=(16, 0, 16, 0))
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)
        viewer = ttk.Frame(body)
        viewer.grid(row=0, column=0, sticky="nsew")
        viewer.rowconfigure(0, weight=1)
        viewer.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(viewer, background="#202623", highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", self.schedule_redraw)
        navigation = ttk.Frame(viewer, padding=(0, 8))
        navigation.grid(row=1, column=0, sticky="ew")
        navigation.columnconfigure(1, weight=1)
        self.back = ttk.Button(navigation, text="← 上一张", command=lambda: self.move(-1))
        self.back.grid(row=0, column=0)
        self.counter = ttk.Label(navigation, anchor="center")
        self.counter.grid(row=0, column=1, sticky="ew", padx=8)
        self.next = ttk.Button(navigation, text="下一张 →", command=lambda: self.move(1))
        self.next.grid(row=0, column=2)

        panel = ttk.Frame(body, padding=(14, 0, 0, 0), width=264)
        panel.grid(row=0, column=1, sticky="ns")
        panel.columnconfigure(0, weight=1, minsize=248)
        panel.rowconfigure(4, weight=1)
        self.current_label = ttk.Label(panel, text="请选择照片文件夹", wraplength=248)
        self.current_label.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(panel, text="新建标签").grid(row=1, column=0, sticky="w")
        add_row = ttk.Frame(panel)
        add_row.grid(row=2, column=0, sticky="ew", pady=(3, 9))
        add_row.columnconfigure(0, weight=1)
        self.tag_entry = ttk.Entry(add_row, width=15)
        self.tag_entry.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.new_button = ttk.Button(
            add_row, text="新建并加入", style="Primary.TButton", command=self.add_new_tag
        )
        self.new_button.grid(row=0, column=1)
        self.tag_entry.bind("<Return>", lambda event: self.add_new_tag())

        ttk.Label(panel, text="已有标签（Ctrl 可多选）").grid(row=3, column=0, sticky="w")
        tag_list = ttk.Frame(panel)
        tag_list.grid(row=4, column=0, sticky="nsew", pady=(3, 6))
        tag_list.rowconfigure(0, weight=1)
        tag_list.columnconfigure(0, weight=1)
        self.tag_list = tk.Listbox(
            tag_list, width=23, height=6, selectmode="extended", exportselection=False,
            background="#fdfcf8", foreground="#202c27", selectbackground="#396650",
            selectforeground="#ffffff", borderwidth=0, highlightthickness=1,
            highlightbackground="#b9c4bc", font=("Microsoft YaHei UI", 10),
        )
        self.tag_list.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(tag_list, orient="vertical", command=self.tag_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tag_list.configure(yscrollcommand=scrollbar.set)
        self.tag_list.bind("<Double-Button-1>", lambda event: self.add_selected_tags())
        self.tag_list.bind("<Return>", lambda event: self.add_selected_tags())

        self.actions = {}
        for row, (label, command) in enumerate((
            ("加入选中标签", self.add_selected_tags),
            ("沿用上一张标签", self.use_previous_tags),
            ("标为不写入", lambda: self.mark("不写入")),
            ("标为待删除", lambda: self.mark("待删除")),
            ("清除这张的决定", self.clear_decision),
        ), start=5):
            button = ttk.Button(panel, text=label, command=command)
            button.grid(row=row, column=0, sticky="ew", pady=(0, 4))
            self.actions[label] = button
        self.auto_next = tk.BooleanVar(value=True)
        ttk.Checkbutton(panel, variable=self.auto_next, text="标记后自动下一张").grid(
            row=10, column=0, sticky="w", pady=(3, 7)
        )

        footer = ttk.Frame(root, padding=(16, 5, 16, 12))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        self.status = ttk.Label(footer, style="Secondary.TLabel", wraplength=470)
        self.status.grid(row=0, column=0, sticky="w")
        self.copy_button = ttk.Button(
            footer, text="复制整理清单", command=self.copy_manifest, style="Primary.TButton"
        )
        self.copy_button.grid(row=0, column=1, padx=5)
        self.save_button = ttk.Button(footer, text="保存清单…", command=self.save_manifest)
        self.save_button.grid(row=0, column=2)

        root.bind("<Left>", lambda event: self.navigate_by_key(event, -1))
        root.bind("<Right>", lambda event: self.navigate_by_key(event, 1))

        if initial_folder is not None:
            self.open_folder(initial_folder, start_number)
        if self.folder is None:
            self.show_photo()

    @property
    def current_name(self):
        return self.photos[self.position].name if self.photos else None

    def confirm_discard(self):
        return not self.pending_export or messagebox.askyesno(
            "整理清单尚未导出", "要放弃本次整理记录吗？", parent=self.root
        )

    def close(self):
        if self.confirm_discard():
            self.root.destroy()

    def choose_folder(self):
        selected = filedialog.askdirectory(parent=self.root, initialdir=self.folder or POST_FOLDER)
        if selected and self.confirm_discard():
            self.open_folder(Path(selected))

    def open_folder(self, folder, start_number=None):
        try:
            folder = folder.resolve()
            photos = list_images(folder)
            article = folder / "index.md"
            content = article.read_text(encoding="utf-8-sig") if article.is_file() else ""
        except (OSError, UnicodeError) as error:
            messagebox.showerror("无法打开文件夹", str(error), parent=self.root)
            return
        position = 0
        if start_number is not None:
            for position, photo in enumerate(photos):
                number = image_number(photo.name)
                if number is not None and number >= start_number:
                    break
            else:
                messagebox.showwarning(
                    "找不到指定照片", f"文件夹中没有编号达到 {start_number} 的照片。", parent=self.root
                )
                return
        try:
            tags = existing_tags(content)
            assignments = existing_assignments(content)
        except ValueError as error:
            messagebox.showwarning("无法读取文章标签", str(error), parent=self.root)
            tags, assignments = [], {}

        self.folder = folder
        self.photos = photos
        self.position = position
        self.decisions.clear()
        self.pending_export = False
        self.tags = tags
        self.existing = {}
        actual_names = {photo.name.casefold(): photo.name for photo in photos}
        for tag, names in assignments.items():
            for name in names:
                if actual_name := actual_names.get(name.casefold()):
                    self.existing.setdefault(actual_name, []).append(tag)
        self.folder_label.configure(text=str(folder))
        self.tag_entry.delete(0, tk.END)
        self.tag_list.delete(0, tk.END)
        for tag in self.tags:
            self.tag_list.insert(tk.END, tag)
        self.show_photo()

    def show_photo(self):
        self.image = None
        self.preview_error = "文件夹内没有图片" if self.folder else "请选择照片文件夹"
        if self.photos:
            try:
                with Image.open(self.photos[self.position]) as source:
                    source.seek(0)
                    source.draft("RGB", (1500, 1500))
                    self.image = ImageOps.exif_transpose(source)
                    self.image.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
            except (OSError, ValueError, Image.DecompressionBombError) as error:
                self.image = None
                self.preview_error = f"无法预览当前文件\n{error}"
        self.redraw()
        self.update_controls()

    def schedule_redraw(self, _event):
        if self.resize_job is not None:
            self.root.after_cancel(self.resize_job)
        self.resize_job = self.root.after(60, self.redraw)

    def redraw(self):
        if self.resize_job is not None:
            self.root.after_cancel(self.resize_job)
            self.resize_job = None
        self.canvas.delete("all")
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if self.image is None:
            self.preview = None
            self.canvas.create_text(
                width / 2, height / 2, text=self.preview_error,
                fill="#e4e9e6", width=max(1, width - 28), justify="center"
            )
        else:
            scaled = self.image.copy()
            scaled.thumbnail((max(1, width - 20), max(1, height - 20)), Image.Resampling.LANCZOS)
            self.preview = ImageTk.PhotoImage(scaled, master=self.root)
            self.canvas.create_image(width / 2, height / 2, image=self.preview)

    def move(self, delta):
        if 0 <= self.position + delta < len(self.photos):
            self.position += delta
            self.show_photo()

    def navigate_by_key(self, event, delta):
        if event.widget not in (self.tag_entry, self.tag_list):
            self.move(delta)

    def previous_tags(self):
        if self.position == 0:
            return []
        previous = self.photos[self.position - 1].name
        decision = self.decisions.get(previous)
        if decision is None:
            return self.existing.get(previous, [])
        return decision if isinstance(decision, list) else []

    def add_new_tag(self):
        if not self.current_name:
            return
        tag = self.tag_entry.get().strip()
        if not tag:
            self.tag_entry.focus_set()
            return
        if tag not in self.tags:
            self.tags.append(tag)
            self.tag_list.insert(tk.END, tag)
        self.tag_entry.delete(0, tk.END)
        self.root.focus_set()
        self.add_tags([tag])

    def add_selected_tags(self):
        selected = [self.tag_list.get(index) for index in self.tag_list.curselection()]
        if selected:
            self.add_tags(selected)
        else:
            self.status.configure(text="请先从列表选择标签。")

    def use_previous_tags(self):
        if previous := self.previous_tags():
            self.add_tags(previous)

    def add_tags(self, tags):
        decision = self.decisions.get(self.current_name)
        current_tags = decision if isinstance(decision, list) else []
        self.mark(list(dict.fromkeys(current_tags + tags)))

    def mark(self, decision):
        if self.current_name:
            self.decisions[self.current_name] = decision
            self.pending_export = True
            self.update_controls()
            if self.auto_next.get():
                self.move(1)

    def clear_decision(self):
        if self.current_name in self.decisions:
            del self.decisions[self.current_name]
            self.pending_export = bool(self.decisions)
            self.update_controls()

    def update_controls(self):
        name = self.current_name
        self.root.title(f"博客照片整理 - {name}" if name else "博客照片整理")
        self.counter.configure(text=f"{self.position + 1} / {len(self.photos)}" if name else "0 / 0")
        decision = self.decisions.get(name)
        current = [name] if name else ["请选择照片文件夹" if not self.folder else "文件夹内没有图片"]
        if existing := self.existing.get(name):
            current.append("文章里已有：" + "、".join(existing))
        if decision:
            current.append("本次：" + ("、".join(decision) if isinstance(decision, list) else decision))
        self.current_label.configure(text="\n".join(current))
        self.back.configure(state="normal" if self.position > 0 else "disabled")
        self.next.configure(state="normal" if self.position + 1 < len(self.photos) else "disabled")
        self.tag_entry.configure(state="normal" if name else "disabled")
        self.new_button.configure(state="normal" if name else "disabled")
        for label, button in self.actions.items():
            button.configure(state="normal" if name else "disabled")
        self.actions["沿用上一张标签"].configure(state="normal" if self.previous_tags() else "disabled")
        self.actions["清除这张的决定"].configure(state="normal" if decision else "disabled")
        for button in (self.copy_button, self.save_button):
            button.configure(state="normal" if self.decisions else "disabled")
        self.status.configure(
            text=f"已标记 {len(self.decisions)} 张 · 按 ← → 浏览" if name else "打开文件夹开始整理"
        )

    def manifest(self):
        groups = {}
        omitted, deletion = [], []
        for photo in self.photos:
            name = photo.name
            decision = self.decisions.get(name)
            if isinstance(decision, list):
                for tag in decision:
                    groups.setdefault(tag, []).append(name)
            elif decision == "不写入":
                omitted.append(name)
            elif decision == "待删除":
                deletion.append(name)
        data = {
            "照片文件夹": str(self.folder),
            "文章": str(self.folder / "index.md") if (self.folder / "index.md").is_file() else None,
            "标签及照片": groups,
            "不写入": omitted,
            "待删除": deletion,
        }
        return (
            "请根据这份照片整理清单操作。标签对应文章小节，照片在各小节内按清单顺序引用，"
            "已有引用请避免重复。不写入的照片保留原文件。"
            "待删除的照片请先核对是否已有引用。未列出的照片保持原样。\n\n"
            + json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        )

    def copy_manifest(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.manifest())
        self.pending_export = False
        self.status.configure(text=f"已复制 {len(self.decisions)} 张照片的整理清单")

    def save_manifest(self):
        selected = filedialog.asksaveasfilename(
            parent=self.root, initialfile="照片整理清单.txt", defaultextension=".txt",
            filetypes=[("文本文件", "*.txt")],
        )
        if not selected:
            return
        destination = Path(selected)
        if destination.suffix.lower() != ".txt":
            messagebox.showwarning("请选择文本文件", "清单的文件后缀应为 .txt。", parent=self.root)
            return
        try:
            destination.write_text(self.manifest(), encoding="utf-8")
        except OSError as error:
            messagebox.showerror("无法保存清单", str(error), parent=self.root)
            return
        self.pending_export = False
        self.status.configure(text=f"清单已保存 · {destination.name}")


if __name__ == "__main__":
    arguments = argparse.ArgumentParser(description="整理博客照片")
    arguments.add_argument("folder", nargs="?", type=Path, help="照片文件夹")
    arguments.add_argument("--start", type=int, help="从此编号或其后的第一张照片开始")
    options = arguments.parse_args()
    root = tk.Tk()
    folder = options.folder.expanduser() if options.folder is not None else None
    PhotoOrganizer(root, folder, options.start)
    root.mainloop()
