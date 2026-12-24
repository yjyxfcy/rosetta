"""Tk project workspace for the LaTeX/Typst project workflow."""
from __future__ import annotations

import difflib
import os
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk

from .project_workflow import ProjectSession, ProjectWorkflowError
from .ui import BG, INK, MUTED, ACCENT, PANEL, LINE, CodePane


class ProjectWindow:
    def __init__(self, parent: tk.Misc, entrypoint: str | Path | None = None,
                 session_file: str | Path | None = None):
        self.parent = parent
        self.entrypoint = Path(entrypoint) if entrypoint is not None else None
        self.session_file = Path(session_file) if session_file is not None else None
        self.window = tk.Toplevel(parent)
        self.window.title("Rosetta · Multi-file project")
        self.window.geometry("1340x820")
        self.window.minsize(1040, 680)
        self.window.configure(bg=BG)
        self.session: ProjectSession | None = None
        self.preview: dict | None = None
        self.busy = False
        self.events: queue.Queue[tuple[str, object, str | None]] = queue.Queue()
        self._poll_job: str | None = None
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        initial = f"Resuming project session: {self.session_file}" if self.session_file else f"Opening project: {self.entrypoint}"
        self.status_var = tk.StringVar(value=initial)
        self.path_var = tk.StringVar(value="Preparing familiar project view…")
        self._build_loading()
        operation = (lambda: ProjectSession.resume_from_metadata(self.session_file)) if self.session_file else (
            lambda: ProjectSession.open(self.entrypoint)
        )
        self._run("open", operation)
        self._poll_job = self.window.after(80, self._poll)

    def _build_loading(self) -> None:
        frame = tk.Frame(self.window, bg=BG, padx=24, pady=24)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text="Opening multi-file project", bg=BG, fg=INK,
                 font=("Segoe UI", 16, "bold")).pack(anchor="w")
        tk.Label(frame, textvariable=self.status_var, bg=BG, fg=MUTED,
                 font=("Segoe UI", 10), wraplength=1000, justify="left").pack(anchor="w", pady=(12, 0))

    def _build_workspace(self) -> None:
        for child in self.window.winfo_children():
            child.destroy()
        top = tk.Frame(self.window, bg=BG, padx=18, pady=12)
        top.pack(fill="x")
        tk.Label(top, text=f"MULTI-FILE PROJECT · {self.session.meta['pair'].upper()}", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Label(top, textvariable=self.status_var, bg=BG, fg=ACCENT,
                 font=("Segoe UI", 9, "bold")).pack(side="right")

        actions = tk.Frame(self.window, bg=PANEL, padx=10, pady=9,
                           highlightbackground=LINE, highlightthickness=1)
        actions.pack(fill="x", padx=18)
        self.refresh_button = ttk.Button(actions, text="Refresh agent files", command=self.refresh)
        self.refresh_button.pack(side="left")
        ttk.Button(actions, text="Open agent-view folder", command=self.open_view_folder).pack(side="left", padx=(6, 0))
        ttk.Button(actions, text="Copy agent instructions", command=self.copy_instructions).pack(side="left", padx=(6, 0))
        self.save_button = ttk.Button(actions, text="Save selected view file", command=self.save_selected)
        self.save_button.pack(side="left", padx=(16, 0))
        self.preview_button = ttk.Button(actions, text="Preview project delivery", command=self.run_preview,
                                         style="Accent.TButton")
        self.preview_button.pack(side="left", padx=(6, 0))
        self.deliver_button = ttk.Button(actions, text="Deliver project", command=self.confirm_delivery,
                                         state="disabled")
        self.deliver_button.pack(side="left", padx=(6, 0))

        pathbar = tk.Frame(self.window, bg=BG, padx=20, pady=7)
        pathbar.pack(fill="x")
        tk.Label(pathbar, text="AGENT VIEW", bg=BG, fg=MUTED,
                 font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 10))
        tk.Label(pathbar, textvariable=self.path_var, bg=BG, fg=INK,
                 font=("Consolas", 9), anchor="w").pack(side="left", fill="x", expand=True)

        body = tk.Frame(self.window, bg=BG, padx=18, pady=8)
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1, uniform="projectpane")
        body.grid_columnconfigure(2, weight=1, uniform="projectpane")
        body.grid_rowconfigure(0, weight=1)
        tree_frame = tk.Frame(body, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        tree_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        tk.Label(tree_frame, text="FAMILIAR PROJECT FILES", bg=PANEL, fg=INK,
                 font=("Segoe UI", 9, "bold"), padx=10, pady=10).pack(anchor="w")
        self.tree = ttk.Treeview(tree_frame, columns=("kind", "size"), show="tree headings", height=22)
        self.tree.heading("#0", text="Path")
        self.tree.heading("kind", text="Type")
        self.tree.heading("size", text="Bytes")
        self.tree.column("#0", width=220, stretch=True)
        self.tree.column("kind", width=58, stretch=False, anchor="center")
        self.tree.column("size", width=72, stretch=False, anchor="e")
        self.tree.pack(fill="both", expand=True, padx=6, pady=(0, 8))
        self.tree.bind("<<TreeviewSelect>>", self._select_file)

        self.target_text = self._make_pane(body, 1, "TARGET PROJECT", "Source file")
        self.view_text = self._make_pane(body, 2, "FAMILIAR AGENT VIEW", "Editable working file")
        self._populate_tree()
        self.status_var.set("Project opened · choose a familiar-view file to inspect or edit")

    @staticmethod
    def _make_pane(parent: tk.Widget, column: int, title: str, subtitle: str) -> tk.Text:
        frame = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1)
        frame.grid(row=0, column=column, sticky="nsew", padx=(8, 0))
        header = tk.Frame(frame, bg=PANEL, padx=10, pady=8)
        header.pack(fill="x")
        tk.Label(header, text=title, bg=PANEL, fg=INK,
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")
        tk.Label(header, text=subtitle, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8)).pack(anchor="w", pady=(2, 0))
        pane = CodePane(frame)
        pane.pack(fill="both", expand=True)
        return pane.text

    def _set_text(self, widget: tk.Text, value: str, *, editable: bool) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        if not editable:
            widget.configure(state="disabled")

    def _populate_tree(self, select: str | None = None) -> None:
        if not self.session:
            return
        self.tree.delete(*self.tree.get_children())
        for item in self.session.summary()["files"]:
            self.tree.insert("", "end", iid=item["path"], text=item["path"],
                             values=(item["kind"], item["bytes"]))
        if select and self.tree.exists(select):
            self.tree.selection_set(select)
            self.tree.focus(select)
            self._show_file(select)

    def _selected_path(self) -> str | None:
        selected = self.tree.selection()
        return selected[0] if selected else None

    def _select_file(self, _event=None) -> None:
        path = self._selected_path()
        if path:
            self._show_file(path)

    def _show_file(self, relative: str) -> None:
        assert self.session is not None
        try:
            familiar = self.session.read_file(relative)
        except ProjectWorkflowError:
            self._set_text(self.view_text, "Binary resource · carried through unchanged.", editable=False)
            self._set_text(self.target_text, "Binary resource · carried through unchanged.", editable=False)
            self.save_button.configure(state="disabled")
            return
        self._set_text(self.view_text, familiar["content"], editable=familiar.get("editable", False))
        target_rel = relative
        if familiar.get("editable"):
            target_rel = str(Path(relative).with_suffix(self.session.meta["targetSuffix"])).replace("\\", "/")
        target = Path(self.session.meta["targetRoot"]) / target_rel
        try:
            raw = target.read_bytes()
            source = raw.decode("utf-8-sig")
        except (OSError, UnicodeDecodeError):
            source = "Source file is missing or binary."
        self._set_text(self.target_text, source, editable=False)
        self.save_button.configure(state="normal" if familiar.get("editable") else "disabled")

    def _run(self, kind: str, callback) -> None:
        if self.busy:
            return
        self.busy = True
        self._set_actions(False)
        def work() -> None:
            try:
                self.events.put((kind, callback(), None))
            except Exception as exc:  # shown in the project window
                self.events.put((kind, None, str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                kind, result, error = self.events.get_nowait()
                self.busy = False
                self._set_actions(True)
                if error:
                    self.status_var.set("Project operation failed")
                    messagebox.showerror("Rosetta project", error, parent=self.window)
                    continue
                if kind == "open":
                    self.session, summary = result
                    self._build_workspace()
                    self.path_var.set(summary["viewRoot"])
                    excluded = summary.get("excludedSensitiveFiles", [])
                    if excluded:
                        self.status_var.set(
                            f"Project opened · {len(excluded)} sensitive file(s) excluded from the agent view"
                        )
                elif kind == "preview":
                    self.preview = result
                    drift = [item["path"] for item in result["files"] if item["targetDrift"]]
                    if drift:
                        self.preview_button.configure(state="normal")
                        self.deliver_button.configure(state="disabled")
                        self.status_var.set("Target project changed on disk · reopen and review before delivery")
                    else:
                        self.deliver_button.configure(state="normal")
                        self.status_var.set(f"Preview ready · {len(result['files'])} project files checked")
                    self._show_preview()
                elif kind == "commit":
                    self.deliver_button.configure(state="disabled")
                    self.status_var.set(f"Delivered project · {len(result['filesWritten'])} files written")
                    messagebox.showinfo("Rosetta project", "Project delivered. Previous files are backed up under .rosetta/project-sessions.", parent=self.window)
        except queue.Empty:
            pass
        if self.window.winfo_exists():
            self._poll_job = self.window.after(80, self._poll)

    def _set_actions(self, enabled: bool) -> None:
        if not hasattr(self, "preview_button"):
            return
        state = "normal" if enabled else "disabled"
        for button in (self.refresh_button, self.preview_button, self.save_button):
            button.configure(state=state)
        if not enabled:
            self.deliver_button.configure(state="disabled")

    def refresh(self) -> None:
        if not self.session:
            return
        selected = self._selected_path()
        self.preview = None
        self.deliver_button.configure(state="disabled")
        self._populate_tree(select=selected)
        self.status_var.set("Agent-view files refreshed")

    def save_selected(self) -> None:
        if not self.session:
            return
        relative = self._selected_path()
        if not relative:
            return
        content = self.view_text.get("1.0", "end-1c")
        try:
            self.session.write_file(relative, content)
        except ProjectWorkflowError as exc:
            messagebox.showerror("Rosetta project", str(exc), parent=self.window)
            return
        self.preview = None
        self.deliver_button.configure(state="disabled")
        self.status_var.set(f"Saved familiar-view draft · {relative}")

    def open_view_folder(self) -> None:
        if not self.session:
            return
        folder = str(self.session.view_root)
        try:
            if os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
            elif sys_platform() == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except OSError as exc:
            messagebox.showerror("Rosetta project", f"Could not open the agent-view folder: {exc}", parent=self.window)

    def copy_instructions(self) -> None:
        if not self.session:
            return
        instructions = (
            f"Edit this {self.session.meta['pair']} project through its familiar-view source files only.\n"
            f"Familiar project folder: {self.session.view_root}\n"
            f"Entry file: {self.session.view_root / self.session.meta['viewEntrypoint']}\n"
            "Keep relative include paths and asset paths inside this project. Do not edit the target project. "
            "After editing, save all files. The user will refresh, preview the whole project, and click Deliver."
        )
        self.window.clipboard_clear()
        self.window.clipboard_append(instructions)
        self.status_var.set("Project instructions copied · give them and the task to your agent")

    def run_preview(self) -> None:
        if not self.session:
            return
        self.preview = None
        self.deliver_button.configure(state="disabled")
        self.status_var.set("Translating and validating the complete project…")
        self._run("preview", self.session.preview)

    def _show_preview(self) -> None:
        if not self.session or not self.preview:
            return
        window = tk.Toplevel(self.window)
        window.title("Project delivery preview")
        window.geometry("1040x700")
        window.configure(bg=BG)
        tk.Label(window, text="Project-wide delivery diff · target files remain unchanged until Deliver",
                 bg=BG, fg=INK, font=("Segoe UI", 11, "bold"), padx=14, pady=12).pack(anchor="w")
        pane = CodePane(window)
        pane.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        lines: list[str] = []
        target_root = Path(self.session.meta["targetRoot"])
        for item in self.preview["files"]:
            rel = item["path"]
            lines.append(f"=== {item['change'].upper()}: {rel} ===")
            if item["targetDrift"]:
                lines.append("WARNING: target file changed since project open; delivery will be refused.")
            candidate = self.session.preview_content(rel)
            target = target_root / Path(rel)
            try:
                before = target.read_text(encoding="utf-8-sig") if target.is_file() else ""
            except (OSError, UnicodeDecodeError):
                before = "<binary or unreadable target>"
            after = candidate["content"]
            if after is None or before == "<binary or unreadable target>":
                lines.append(f"Binary resource: {item['bytes']} bytes")
            else:
                lines.extend(difflib.unified_diff(before.splitlines(), after.splitlines(),
                                                  fromfile=f"target/{rel}", tofile=f"candidate/{rel}",
                                                  lineterm=""))
            lines.append("")
        pane.text.insert("1.0", "\n".join(lines))
        pane.text.configure(state="disabled")

    def confirm_delivery(self) -> None:
        if not self.session or not self.preview:
            return
        changed = [item["path"] for item in self.preview["files"] if item["change"] != "unchanged"]
        drift = [item["path"] for item in self.preview["files"] if item["targetDrift"]]
        if drift:
            messagebox.showerror("Rosetta project", "Target files changed after opening. Reopen the project before delivering.\n\n" + "\n".join(drift), parent=self.window)
            return
        if not messagebox.askyesno("Deliver project", f"Write {len(changed)} changed file(s) into the original project?\n\n{self.session.meta['targetRoot']}\n\nA recoverable backup will be saved first.", parent=self.window):
            return
        digest = self.preview["viewDigest"]
        self.status_var.set("Delivering project files…")
        self._run("commit", lambda: self.session.commit(digest))

    def close(self) -> None:
        if self._poll_job is not None:
            try:
                self.window.after_cancel(self._poll_job)
            except tk.TclError:
                pass
        self.window.destroy()


def sys_platform() -> str:
    import sys
    return sys.platform
