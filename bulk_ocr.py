"""
Bulk PDF OCR Tool
Requires: ocrmypdf, tkinter (built-in)
Install: conda install -c conda-forge tesseract ocrmypdf
         pip install ocrmypdf
"""

import os
import threading
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor, as_completed
from tkinter import filedialog, messagebox, ttk

try:
    import ocrmypdf
except ImportError:
    import subprocess, sys
    subprocess.check_call([sys.executable, "-m", "pip", "install", "ocrmypdf", "--break-system-packages"])
    import ocrmypdf


ACCENT      = "#2563EB"
BG          = "#F8F9FA"
PANEL       = "#FFFFFF"
BORDER      = "#E2E8F0"
TEXT        = "#1E293B"
MUTED       = "#64748B"

ROW_ALT     = "#F8FAFC"          # unselected odd rows
SELECTED_BG = "#DBEAFE"          # highlighted / selected files
FOLDER_BG   = "#F1F5F9"          # folder section header background
FOLDER_FG   = "#334155"          # folder header text

MAX_WORKERS_CAP = 4


class BulkOCRApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Bulk PDF OCR")
        self.root.geometry("820x620")
        self.root.minsize(640, 460)
        self.root.configure(bg=BG)

        self.folder_path   = tk.StringVar(value="No folder selected")
        self.overwrite_var = tk.BooleanVar(value=True)
        self.first_10_var  = tk.BooleanVar(value=False)
        self.recursive_var = tk.BooleanVar(value=False)
        self.workers_var   = tk.IntVar(value=2)

        # File / selection state
        self.pdf_files:       list[str]             = []   # all relative paths found
        self.selected_files:  set[str]              = set()
        self.row_frames:      dict[str, tk.Frame]   = {}   # fname → its row frame
        self.row_base_color:  dict[str, str]        = {}   # fname → unselected bg
        self.folder_file_map: dict[str, list[str]]  = {}   # folder key → [fnames]
        self.folder_count_labels: dict[str, tk.Label] = {} # folder key → count label

        self._processing      = False
        self._completed_count = 0
        self._lock            = threading.Lock()
        self._cancel_event    = threading.Event()

        self._build_ui()

    # ------------------------------------------------------------------ UI build

    def _build_ui(self):
        # ── Header bar ──────────────────────────────────────────────────────────
        header = tk.Frame(self.root, bg="black", height=52)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        tk.Label(
            header, text="Bulk PDF OCR", font=("Helvetica", 15, "bold"),
            bg="black", fg="white"
        ).pack(side="left", padx=18)

        # ── Body ────────────────────────────────────────────────────────────────
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=20, pady=16)

        # Folder row
        folder_row = tk.Frame(body, bg=BG)
        folder_row.pack(fill="x", pady=(0, 12))

        tk.Button(
            folder_row, text="Select Folder", command=self._select_folder,
            bg=ACCENT, fg="black", activebackground="#1D4ED8", activeforeground="black",
            font=("Helvetica", 10, "bold"), relief="flat", padx=14, pady=6, cursor="hand2"
        ).pack(side="left")

        tk.Label(
            folder_row, textvariable=self.folder_path,
            font=("Helvetica", 10), bg=BG, fg=MUTED, anchor="w"
        ).pack(side="left", padx=12, fill="x", expand=True)

        tk.Checkbutton(
            folder_row, text="Include subfolders",
            variable=self.recursive_var,
            command=self._reload_if_folder_set,
            font=("Helvetica", 10), bg=BG, fg=TEXT,
            activebackground=BG, selectcolor=BG
        ).pack(side="right")

        # File list panel
        list_panel = tk.Frame(body, bg=PANEL, relief="flat", bd=1,
                               highlightthickness=1, highlightbackground=BORDER)
        list_panel.pack(fill="both", expand=True)

        # List toolbar
        toolbar = tk.Frame(list_panel, bg=PANEL, pady=6, padx=10)
        toolbar.pack(fill="x")

        self.count_label = tk.Label(
            toolbar, text="No PDF files loaded", font=("Helvetica", 9),
            bg=PANEL, fg=MUTED
        )
        self.count_label.pack(side="left")

        tk.Button(
            toolbar, text="Select All", command=self._select_all,
            font=("Helvetica", 9), bg=PANEL, fg=ACCENT, relief="flat",
            activeforeground=ACCENT, cursor="hand2", pady=0
        ).pack(side="right", padx=(4, 0))

        tk.Button(
            toolbar, text="Deselect All", command=self._deselect_all,
            font=("Helvetica", 9), bg=PANEL, fg=ACCENT, relief="flat",
            activeforeground=ACCENT, cursor="hand2", pady=0
        ).pack(side="right")

        sep = tk.Frame(list_panel, height=1, bg=BORDER)
        sep.pack(fill="x")

        # Scrollable canvas
        canvas_frame = tk.Frame(list_panel, bg=PANEL)
        canvas_frame.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(canvas_frame, bg=PANEL, highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(canvas_frame, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.file_frame = tk.Frame(self.canvas, bg=PANEL)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.file_frame, anchor="nw")

        self.file_frame.bind("<Configure>", self._on_frame_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)
        self.canvas.bind_all("<Button-4>", self._on_mousewheel)
        self.canvas.bind_all("<Button-5>", self._on_mousewheel)

        tk.Label(
            self.file_frame, text="Select a folder to load PDF files",
            font=("Helvetica", 10), bg=PANEL, fg=MUTED, pady=30
        ).pack()

        # ── Bottom controls ──────────────────────────────────────────────────────
        bottom = tk.Frame(body, bg=BG, pady=12)
        bottom.pack(fill="x", side="bottom")

        tk.Checkbutton(
            bottom, text="Overwrite originals  (uncheck to save as filename_OCR.pdf)",
            variable=self.overwrite_var,
            font=("Helvetica", 10), bg=BG, fg=TEXT,
            activebackground=BG, selectcolor=BG
        ).pack(side="left")

        tk.Checkbutton(
            bottom, text="First 10 pages only",
            variable=self.first_10_var,
            font=("Helvetica", 10), bg=BG, fg=TEXT,
            activebackground=BG, selectcolor=BG
        ).pack(side="left", padx=(16, 0))

        # Cancel button (hidden until OCR is running)
        self.cancel_btn = tk.Button(
            bottom, text="Cancel", command=self._request_cancel,
            bg="#DC2626", fg="white", activebackground="#B91C1C", activeforeground="white",
            font=("Helvetica", 10, "bold"), relief="flat", padx=18, pady=7, cursor="hand2"
        )

        # Run button
        self.run_btn = tk.Button(
            bottom, text="Run OCR", command=self._start_ocr,
            bg=ACCENT, fg="white", activebackground="#1D4ED8", activeforeground="white",
            font=("Helvetica", 10, "bold"), relief="flat", padx=18, pady=7,
            cursor="hand2", state="disabled"
        )
        self.run_btn.pack(side="right")

        # Workers spinner
        tk.Label(
            bottom, text="Workers:", font=("Helvetica", 10), bg=BG, fg=MUTED
        ).pack(side="right", padx=(12, 2))

        workers_spin = tk.Spinbox(
            bottom, from_=1, to=MAX_WORKERS_CAP,
            textvariable=self.workers_var, width=2,
            font=("Helvetica", 10), justify="center",
            relief="flat", highlightthickness=1, highlightbackground=BORDER
        )
        workers_spin.pack(side="right")

        info_btn = tk.Label(
            bottom, text="ℹ", font=("Helvetica", 11), fg=ACCENT, bg=BG, cursor="hand2"
        )
        info_btn.pack(side="right", padx=(0, 3))
        info_btn.bind("<Button-1>", self._show_workers_info)

        # ── Status / progress bar ────────────────────────────────────────────────
        status_frame = tk.Frame(self.root, bg=BG)
        status_frame.pack(fill="x", side="bottom", padx=20, pady=(0, 12))

        self.progress = ttk.Progressbar(status_frame, mode="determinate", length=200)
        self.progress.pack(side="right", padx=(8, 0))

        self.status_var = tk.StringVar(value="Ready")
        tk.Label(
            status_frame, textvariable=self.status_var,
            font=("Helvetica", 9), bg=BG, fg=MUTED, anchor="w"
        ).pack(side="left", fill="x", expand=True)

    # ------------------------------------------------------------------ Helpers

    def _on_frame_configure(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfig(self.canvas_window, width=event.width)

    def _on_mousewheel(self, event):
        if event.num == 4:
            self.canvas.yview_scroll(-1, "units")
        elif event.num == 5:
            self.canvas.yview_scroll(1, "units")
        else:
            self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _reload_if_folder_set(self):
        if self.folder_path.get() != "No folder selected":
            self._load_folder(self.folder_path.get())

    def _select_all(self):
        self.selected_files = set(self.pdf_files)
        for fname in self.pdf_files:
            self._paint_row(fname, selected=True)
        self._update_count_label()
        self._update_all_folder_headers()

    def _deselect_all(self):
        self.selected_files.clear()
        for fname in self.pdf_files:
            self._paint_row(fname, selected=False)
        self._update_count_label()
        self._update_all_folder_headers()

    def _set_ui_busy(self, busy: bool):
        if busy:
            self._cancel_event.clear()
            self.run_btn.pack_forget()
            self.cancel_btn.pack(side="right")
        else:
            self.cancel_btn.pack_forget()
            self.run_btn.pack(side="right")
        self._processing = busy

    def _request_cancel(self):
        self._cancel_event.set()
        self.cancel_btn.configure(state="disabled", text="Cancelling…")

    # ------------------------------------------------------------------ Selection

    def _toggle_file(self, fname: str):
        if fname in self.selected_files:
            self.selected_files.discard(fname)
            self._paint_row(fname, selected=False)
        else:
            self.selected_files.add(fname)
            self._paint_row(fname, selected=True)
        self._update_count_label()
        folder_key = self._folder_key(fname)
        self._update_folder_header(folder_key)

    def _toggle_folder(self, folder_key: str):
        files = self.folder_file_map.get(folder_key, [])
        if not files:
            return
        all_selected = all(f in self.selected_files for f in files)
        for fname in files:
            if all_selected:
                self.selected_files.discard(fname)
                self._paint_row(fname, selected=False)
            else:
                self.selected_files.add(fname)
                self._paint_row(fname, selected=True)
        self._update_count_label()
        self._update_folder_header(folder_key)

    def _paint_row(self, fname: str, selected: bool):
        frame = self.row_frames.get(fname)
        if frame is None:
            return
        bg = SELECTED_BG if selected else self.row_base_color.get(fname, PANEL)
        frame.configure(bg=bg)
        for child in frame.winfo_children():
            child.configure(bg=bg)

    def _folder_key(self, fname: str) -> str:
        """Return the folder portion of a relative path ('' for root-level files)."""
        return os.path.dirname(fname)

    def _update_count_label(self):
        total = len(self.pdf_files)
        sel   = len(self.selected_files)
        if total == 0:
            self.count_label.configure(text="No PDF files loaded")
        else:
            suffix = "  (including subfolders)" if self.recursive_var.get() else ""
            self.count_label.configure(text=f"{sel} of {total} selected{suffix}")
        self.run_btn.configure(state="normal" if self.selected_files else "disabled")

    def _update_folder_header(self, folder_key: str):
        lbl = self.folder_count_labels.get(folder_key)
        if lbl is None:
            return
        files    = self.folder_file_map.get(folder_key, [])
        sel      = sum(1 for f in files if f in self.selected_files)
        lbl.configure(text=f"{sel} / {len(files)}")

    def _update_all_folder_headers(self):
        for key in self.folder_file_map:
            self._update_folder_header(key)

    # ------------------------------------------------------------------ Info popups

    def _show_workers_info(self, event=None):
        popup = tk.Toplevel(self.root)
        popup.title("Workers — What does this mean?")
        popup.resizable(False, False)
        popup.configure(bg=PANEL)
        popup.grab_set()

        self.root.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width()  // 2) - 220
        y = self.root.winfo_y() + (self.root.winfo_height() // 2) - 160
        popup.geometry(f"440x320+{x}+{y}")

        content = tk.Frame(popup, bg=PANEL, padx=22, pady=18)
        content.pack(fill="both", expand=True)

        tk.Label(
            content, text="Workers", font=("Helvetica", 13, "bold"),
            bg=PANEL, fg=TEXT, anchor="w"
        ).pack(fill="x", pady=(0, 10))

        tk.Label(
            content,
            text=(
                "Workers controls how many PDF files are processed at the same time.\n\n"
                "Each worker uses CPU resources, so running more workers finishes "
                "large batches faster — but leaves less CPU available for other "
                "programs while OCR is running.\n\n"
                "Recommended settings:\n"
                "  1 — Lightest load; slowest. Good if you need full CPU for other work.\n"
                "  2 — Balanced default. Fast batches with minimal impact on other apps.\n"
                "  3 — Faster, but noticeably busier machine.\n"
                "  4 — Maximum speed. Best for unattended overnight runs."
            ),
            font=("Helvetica", 10), bg=PANEL, fg=TEXT,
            justify="left", wraplength=396, anchor="nw"
        ).pack(fill="both", expand=True)

        tk.Button(
            content, text="Got it", command=popup.destroy,
            bg=ACCENT, fg="white", activebackground="#1D4ED8", activeforeground="white",
            font=("Helvetica", 10, "bold"), relief="flat", padx=16, pady=5, cursor="hand2"
        ).pack(anchor="e", pady=(12, 0))

    # ------------------------------------------------------------------ Folder loading

    def _select_folder(self):
        folder = filedialog.askdirectory(title="Select folder containing PDFs")
        if not folder:
            return
        self.folder_path.set(folder)
        self._load_folder(folder)

    def _load_folder(self, folder: str):
        """Scan for PDFs and rebuild the file list."""
        # --- collect files ---------------------------------------------------
        if self.recursive_var.get():
            found = []
            for root, _, files in os.walk(folder):
                for f in files:
                    if f.lower().endswith(".pdf"):
                        found.append(os.path.relpath(os.path.join(root, f), folder))
            self.pdf_files = sorted(found)
        else:
            self.pdf_files = sorted(
                f for f in os.listdir(folder) if f.lower().endswith(".pdf")
            )

        # --- reset state -----------------------------------------------------
        self.selected_files.clear()
        self.row_frames.clear()
        self.row_base_color.clear()
        self.folder_file_map.clear()
        self.folder_count_labels.clear()

        for widget in self.file_frame.winfo_children():
            widget.destroy()

        if not self.pdf_files:
            tk.Label(
                self.file_frame, text="No PDF files found",
                font=("Helvetica", 10), bg=PANEL, fg=MUTED, pady=30
            ).pack()
            self._update_count_label()
            return

        # --- group by subfolder ----------------------------------------------
        for fname in self.pdf_files:
            key = self._folder_key(fname)
            self.folder_file_map.setdefault(key, []).append(fname)
            self.selected_files.add(fname)   # all selected by default

        # --- build rows ------------------------------------------------------
        show_headers = self.recursive_var.get() and len(self.folder_file_map) > 1
        file_index   = 0   # for alternating row colour across the whole list

        for folder_key in sorted(self.folder_file_map.keys()):
            files_in_group = self.folder_file_map[folder_key]

            if show_headers:
                self._build_folder_header(folder_key, files_in_group)

            for fname in files_in_group:
                base_bg = PANEL if file_index % 2 == 0 else ROW_ALT
                self.row_base_color[fname] = base_bg
                self._build_file_row(fname, base_bg, indent=show_headers)
                file_index += 1

        self._update_count_label()
        self._update_all_folder_headers()
        self._on_frame_configure()

    def _build_folder_header(self, folder_key: str, files: list[str]):
        """Create a clickable folder section header."""
        display = folder_key if folder_key else "Root folder"

        header = tk.Frame(self.file_frame, bg=FOLDER_BG, pady=5, padx=10)
        header.pack(fill="x", pady=(4, 0))

        tk.Label(
            header, text=f"📁  {display}",
            font=("Helvetica", 10, "bold"), bg=FOLDER_BG, fg=FOLDER_FG, anchor="w"
        ).pack(side="left")

        count_lbl = tk.Label(
            header, text=f"{len(files)} / {len(files)}",
            font=("Helvetica", 9), bg=FOLDER_BG, fg=MUTED
        )
        count_lbl.pack(side="right")
        self.folder_count_labels[folder_key] = count_lbl

        tk.Label(
            header, text="click to toggle all",
            font=("Helvetica", 8), bg=FOLDER_BG, fg=MUTED
        ).pack(side="right", padx=(0, 8))

        # bind clicks to every widget in the header row
        for widget in [header] + header.winfo_children():
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda e, k=folder_key: self._toggle_folder(k))

    def _build_file_row(self, fname: str, base_bg: str, indent: bool):
        """Create a single clickable file row, pre-selected (highlighted)."""
        row = tk.Frame(self.file_frame, bg=SELECTED_BG, pady=5,
                       padx=(24 if indent else 10))
        row.pack(fill="x")
        self.row_frames[fname] = row

        display = os.path.basename(fname)   # always show just the filename in the row
        lbl = tk.Label(
            row, text=display, font=("Helvetica", 10),
            bg=SELECTED_BG, fg=TEXT, anchor="w"
        )
        lbl.pack(side="left", fill="x", expand=True)

        for widget in [row, lbl]:
            widget.configure(cursor="hand2")
            widget.bind("<Button-1>", lambda e, f=fname: self._toggle_file(f))

    # ------------------------------------------------------------------ OCR

    def _start_ocr(self):
        selected = sorted(self.selected_files)
        if not selected:
            messagebox.showwarning("Nothing selected", "Please select at least one file to OCR.")
            return

        self._set_ui_busy(True)
        self._completed_count = 0
        self.progress.configure(maximum=len(selected), value=0)
        self._set_status(f"Starting OCR on {len(selected)} file(s)…")

        threading.Thread(
            target=self._run_pool,
            args=(selected, self.first_10_var.get()),
            daemon=True
        ).start()

    def _run_pool(self, filenames: list[str], first_10_only: bool = False):
        folder     = self.folder_path.get()
        overwrite  = self.overwrite_var.get()
        n_workers  = max(1, min(self.workers_var.get(), MAX_WORKERS_CAP))
        total      = len(filenames)
        errors     = []
        cancelled  = False

        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            futures = {
                pool.submit(self._ocr_one, folder, fname, overwrite, first_10_only): fname
                for fname in filenames
            }

            for future in as_completed(futures):
                fname = futures[future]
                error = future.result()

                if error:
                    errors.append(error)

                with self._lock:
                    self._completed_count += 1
                    done = self._completed_count

                self.root.after(0, lambda d=done: self.progress.configure(value=d))
                self.root.after(
                    0,
                    lambda d=done, t=total, f=fname:
                        self.status_var.set(f"Completed {d}/{t}: {f}")
                )

                if self._cancel_event.is_set():
                    cancelled = True
                    for pending in futures:
                        pending.cancel()
                    break

        self.root.after(0, self._finish_ocr, errors, cancelled)

    def _ocr_one(self, folder: str, fname: str, overwrite: bool,
                 first_10_only: bool = False) -> str | None:
        src = os.path.join(folder, fname)

        if overwrite:
            tmp = src + ".ocr_tmp.pdf"
            dst = src
        else:
            base, ext = os.path.splitext(fname)
            dst = os.path.join(folder, f"{base}_OCR{ext}")
            tmp = dst

        try:
            ocrmypdf.ocr(
                src, tmp,
                language=["eng"],
                skip_text=True,
                deskew=False,
                optimize=0,
                progress_bar=False,
                **({"pages": "1-10"} if first_10_only else {}),
            )
            if overwrite:
                os.replace(tmp, dst)
            return None

        except ocrmypdf.exceptions.PriorOcrFoundError:
            if overwrite and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            return None

        except Exception as e:
            if overwrite and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
            return f"{fname}: {e}"

    def _finish_ocr(self, errors: list[str], cancelled: bool = False):
        self.cancel_btn.configure(state="normal", text="Cancel")
        self._set_ui_busy(False)
        if cancelled:
            msg = "OCR cancelled. Files already in progress were completed."
            if errors:
                msg += f"\n\n{len(errors)} error(s) also occurred:\n" + "\n".join(errors)
            messagebox.showwarning("OCR Cancelled", msg)
            self._set_status("Cancelled.")
        elif errors:
            messagebox.showerror("OCR Complete (with errors)",
                                 "OCR complete with errors:\n\n" + "\n".join(errors))
            self._set_status(f"Done — {len(errors)} error(s). Check details.")
        else:
            messagebox.showinfo("OCR Complete", "All selected files processed successfully.")
            self._set_status("Done — all files processed successfully.")

    def _set_status(self, msg: str):
        self.root.after(0, lambda: self.status_var.set(msg))


# ── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    root = tk.Tk()
    app = BulkOCRApp(root)
    root.mainloop()
