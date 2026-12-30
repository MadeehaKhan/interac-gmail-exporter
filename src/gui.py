"""Simple tkinter GUI for INTERAC e-Transfer export."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from .export_job import run_export

DEFAULT_OUTPUT = "output/interac_transfers.csv"
FILE_TYPES = [
    ("Mail files", "*.mbox *.eml *.mbx *.box *.zip"),
    ("Mbox", "*.mbox"),
    ("EML", "*.eml"),
    ("Zip", "*.zip"),
    ("All files", "*.*"),
]


class InteracExportApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("INTERAC E-Transfer Export")
        self.geometry("680x640")
        self.minsize(620, 560)

        self._running = False
        self.files: list[str] = []
        self._build_ui()
        self._sync_source()

    def _build_ui(self) -> None:
        pad = {"padx": 10, "pady": 4}
        main = ttk.Frame(self, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main, text="INTERAC E-Transfer → CSV", font=("", 12, "bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 8)
        )

        ttk.Label(main, text="Source:").grid(row=1, column=0, sticky="w", **pad)
        source = ttk.Frame(main)
        source.grid(row=1, column=1, columnspan=2, sticky="w", **pad)
        self.source_var = tk.StringVar(value="files")
        ttk.Radiobutton(
            source, text="Email files", variable=self.source_var, value="files", command=self._sync_source
        ).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Radiobutton(
            source, text="Gmail", variable=self.source_var, value="gmail", command=self._sync_source
        ).pack(side=tk.LEFT)

        ttk.Label(main, text="Mail files:").grid(row=2, column=0, sticky="nw", **pad)
        self.file_list = tk.Listbox(main, height=6, width=52)
        self.file_list.grid(row=2, column=1, sticky="nsew", **pad)
        file_btns = ttk.Frame(main)
        file_btns.grid(row=2, column=2, sticky="n", **pad)
        self.add_files_btn = ttk.Button(file_btns, text="Add files", command=self._add_files)
        self.add_files_btn.pack(fill=tk.X, pady=(0, 4))
        self.add_folder_btn = ttk.Button(file_btns, text="Add folder", command=self._add_folder)
        self.add_folder_btn.pack(fill=tk.X, pady=(0, 4))
        self.remove_btn = ttk.Button(file_btns, text="Remove", command=self._remove_selected)
        self.remove_btn.pack(fill=tk.X)

        ttk.Label(
            main,
            text="Google Takeout .mbox, .eml, .box, or a .zip of those. A batch of about 50 is a good size; larger files are fine.",
            wraplength=640,
        ).grid(row=3, column=0, columnspan=3, sticky="w", padx=10)

        ttk.Label(main, text="Save to:").grid(row=4, column=0, sticky="w", **pad)
        self.output_var = tk.StringVar(value=DEFAULT_OUTPUT)
        ttk.Entry(main, textvariable=self.output_var, width=48).grid(row=4, column=1, sticky="ew", **pad)
        ttk.Button(main, text="Save as…", command=self._pick_save_path).grid(row=4, column=2, **pad)

        self.append_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            main,
            text="Append to this file (skip emails already in it)",
            variable=self.append_var,
        ).grid(row=5, column=1, columnspan=2, sticky="w", **pad)

        ttk.Label(main, text="After (YYYY/MM/DD):").grid(row=6, column=0, sticky="w", **pad)
        self.after_var = tk.StringVar()
        self.after_entry = ttk.Entry(main, textvariable=self.after_var, width=20)
        self.after_entry.grid(row=6, column=1, sticky="w", **pad)

        ttk.Label(main, text="Before (YYYY/MM/DD):").grid(row=7, column=0, sticky="w", **pad)
        self.before_var = tk.StringVar()
        self.before_entry = ttk.Entry(main, textvariable=self.before_var, width=20)
        self.before_entry.grid(row=7, column=1, sticky="w", **pad)

        ttk.Label(main, text="Max emails:").grid(row=8, column=0, sticky="w", **pad)
        self.max_var = tk.StringVar(value="500")
        self.max_entry = ttk.Entry(main, textvariable=self.max_var, width=10)
        self.max_entry.grid(row=8, column=1, sticky="w", **pad)

        btn_frame = ttk.Frame(main)
        btn_frame.grid(row=9, column=0, columnspan=3, sticky="w", pady=12)
        self.export_btn = ttk.Button(btn_frame, text="Export", command=self._on_export)
        self.export_btn.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(btn_frame, text="Quit", command=self.destroy).pack(side=tk.LEFT)

        ttk.Label(main, text="Status:").grid(row=10, column=0, sticky="nw", **pad)
        self.status = scrolledtext.ScrolledText(main, height=12, width=62, state="disabled")
        self.status.grid(row=10, column=1, columnspan=2, sticky="nsew", **pad)

        main.columnconfigure(1, weight=1)
        main.rowconfigure(2, weight=1)
        main.rowconfigure(10, weight=1)

        self._file_widgets = [self.file_list, self.add_files_btn, self.add_folder_btn, self.remove_btn]
        self._gmail_widgets = [self.after_entry, self.before_entry, self.max_entry]

    def _sync_source(self) -> None:
        files_mode = self.source_var.get() == "files"
        file_state = "normal" if files_mode else "disabled"
        gmail_state = "disabled" if files_mode else "normal"
        for widget in self._file_widgets:
            widget.configure(state=file_state)
        for widget in self._gmail_widgets:
            widget.configure(state=gmail_state)

    def _add_files(self) -> None:
        paths = filedialog.askopenfilenames(title="Add mail files", filetypes=FILE_TYPES)
        self._remember(paths)

    def _add_folder(self) -> None:
        path = filedialog.askdirectory(title="Add a folder of mail files")
        if path:
            self._remember([path])

    def _remember(self, paths: tuple[str, ...] | list[str]) -> None:
        for path in paths:
            if path and path not in self.files:
                self.files.append(path)
                self.file_list.insert(tk.END, path)

    def _remove_selected(self) -> None:
        selected = list(self.file_list.curselection())
        for index in reversed(selected):
            self.file_list.delete(index)
            del self.files[index]

    def _pick_save_path(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save CSV as",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            initialfile=Path(self.output_var.get()).name or "interac_transfers.csv",
            initialdir=str(Path(self.output_var.get()).parent) if self.output_var.get() else ".",
        )
        if path:
            self.output_var.set(path)

    def _log(self, message: str) -> None:
        def update() -> None:
            self.status.configure(state="normal")
            self.status.insert(tk.END, message + "\n")
            self.status.see(tk.END)
            self.status.configure(state="disabled")

        self.after(0, update)

    def _set_running(self, running: bool) -> None:
        self._running = running
        state = "disabled" if running else "normal"
        self.export_btn.configure(state=state)
        if not running:
            self._sync_source()

    def _on_export(self) -> None:
        if self._running:
            return

        output = self.output_var.get().strip()
        if not output:
            messagebox.showerror("Error", "Please choose an output file path.")
            return

        use_files = self.source_var.get() == "files"
        files = list(self.files)
        if use_files and not files:
            messagebox.showerror("Error", "Add at least one mail file or folder.")
            return

        try:
            max_results = int(self.max_var.get().strip() or "500")
            if max_results < 1:
                raise ValueError
        except ValueError:
            messagebox.showerror("Error", "Max emails must be a positive number.")
            return

        append = bool(self.append_var.get())
        if not append and Path(output).exists():
            replace = messagebox.askyesno(
                "Overwrite file",
                f"{output} already exists. Replace it instead of appending?",
            )
            if not replace:
                return

        after = self.after_var.get().strip() or None
        before = self.before_var.get().strip() or None

        self.status.configure(state="normal")
        self.status.delete("1.0", tk.END)
        self.status.configure(state="disabled")
        self._set_running(True)

        def worker() -> None:
            try:
                result = run_export(
                    output_path=output,
                    after=None if use_files else after,
                    before=None if use_files else before,
                    max_results=max_results,
                    append=append,
                    input_paths=files if use_files else None,
                    on_progress=self._log,
                )
                status = "included" if result.status_column else "omitted"
                self.after(
                    0,
                    lambda result=result, status=status: messagebox.showinfo(
                        "Export complete",
                        f"Found {result.messages_found} Interac emails.\n"
                        f"Amount and reference found: {result.parse_ok_count}\n"
                        f"New rows written: {result.rows_written}\n"
                        f"Status column: {status}\n"
                        f"Saved to: {result.output_path}",
                    ),
                )
            except FileNotFoundError as exc:
                detail = str(exc)
                if not use_files:
                    detail += "\n\nSee README for Google Cloud setup."
                self.after(0, lambda detail=detail: messagebox.showerror("Missing file", detail))
            except Exception as exc:
                self._log(f"Error: {exc}")
                self.after(0, lambda exc=exc: messagebox.showerror("Export failed", str(exc)))
            finally:
                self.after(0, lambda: self._set_running(False))

        threading.Thread(target=worker, daemon=True).start()


def main() -> None:
    app = InteracExportApp()
    app.mainloop()


if __name__ == "__main__":
    main()
