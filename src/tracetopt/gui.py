"""Optional desktop GUI for TraceToPT, built with tkinter.

tkinter ships with Python on Windows and macOS and is an optional system
package on Linux. Importing this module never requires it; only the window
classes do. The CLI does not import this module, and the frozen CLI executable
stays console-only.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import queue
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .exporters import available_exporters

try:  # pragma: no cover - depends on the Python build
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    TK_AVAILABLE = True
except ImportError:  # pragma: no cover
    tk = None  # type: ignore[assignment]
    filedialog = messagebox = ttk = None  # type: ignore[assignment]
    TK_AVAILABLE = False

DEFAULT_OUT_DIR = "tracetopt_output"
DEFAULT_EXPORTERS = ("json-bundle", "ios-bundle", "manifest")
REPORT_FILES = (
    ("report", "topology_report.md"),
    ("pt", "pt_script_commands.txt"),
)


def _resource(*parts: str) -> Path | None:
    """Find a file next to the source tree or inside a frozen bundle."""

    roots: list[Path] = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        roots.append(Path(bundle))
    roots.append(Path(__file__).resolve().parents[2])
    for root in roots:
        candidate = root.joinpath(*parts)
        if candidate.exists():
            return candidate
    return None


def sample_topology_path() -> Path | None:
    return _resource("examples", "sample_topology.json")


def viewer_path() -> Path | None:
    return _resource("web", "topology_viewer.html")


def parse_targets(text: str) -> list[str]:
    return [part for part in text.replace(",", " ").split() if part]


def read_report(out_dir: str | Path, filename: str) -> str:
    """Return a report file, or a short note when it has not been written."""

    path = Path(out_dir) / filename
    if not path.is_file():
        return f"{filename} has not been written to {out_dir} yet.\nRun an export first, then refresh."
    return path.read_text(encoding="utf-8", errors="replace")


@dataclass
class RunOptions:
    """Everything the GUI needs to build CLI commands."""

    topology: str | None = None
    validation: str | None = None
    out_dir: str = DEFAULT_OUT_DIR
    exporters: list[str] = field(default_factory=lambda: list(DEFAULT_EXPORTERS))
    refine: bool = False
    strict: bool = False
    offline: bool = True
    discover: bool = False
    targets: list[str] = field(default_factory=list)

    def validate(self) -> list[str]:
        errors: list[str] = []
        if not self.out_dir.strip():
            errors.append("Choose an output folder.")
        if not self.discover:
            if not self.topology:
                errors.append("Choose a topology.json file first.")
            elif not Path(self.topology).is_file():
                errors.append(f"Topology file not found: {self.topology}")
        if not self.exporters:
            errors.append("Select at least one exporter.")
        unknown = [name for name in self.exporters if name not in available_exporters()]
        if unknown:
            errors.append("Unknown exporter(s): " + ", ".join(unknown))
        if self.validation and not Path(self.validation).is_file():
            errors.append(f"Validation file not found: {self.validation}")
        return errors

    def export_argv(self) -> list[str]:
        argv = [
            "export",
            "--topology",
            self.topology or "",
            "--out-dir",
            self.out_dir,
            "--exporters",
            ",".join(self.exporters),
        ]
        if self.validation:
            argv.extend(["--validation", self.validation])
        if self.strict:
            argv.append("--strict")
        return argv

    def refine_argv(self) -> list[str]:
        return [
            "refine",
            "--topology",
            self.topology or "",
            "--out-dir",
            self.out_dir,
            "--no-llm",
        ]

    def discovery_argv(self) -> list[str]:
        argv = [
            "all",
            "--out-dir",
            self.out_dir,
            "--exporters",
            ",".join(self.exporters),
        ]
        if self.offline:
            argv.append("--offline")
        if self.refine:
            argv.append("--refine")
        if self.strict:
            argv.append("--strict")
        if self.targets:
            argv.extend(["--targets", *self.targets])
        return argv

    def commands(self) -> list[list[str]]:
        if self.discover:
            return [self.discovery_argv()]
        commands = [self.export_argv()]
        if self.refine:
            commands.append(self.refine_argv())
        return commands


def execute_options(
    options: RunOptions,
    on_output: Callable[[str], None] | None = None,
) -> tuple[int, str]:
    """Run the selected commands in this process and return (exit code, log)."""

    from .cli import main as cli_main

    errors = options.validate()
    if errors:
        message = "\n".join(f"Error: {error}" for error in errors)
        if on_output:
            on_output(message)
        return 2, message

    chunks: list[str] = []
    code = 0
    for argv in options.commands():
        buffer = io.StringIO()
        chunks.append("$ tracetopt " + " ".join(argv))
        try:
            # Windowed builds have no stdout, so capture everything.
            with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
                code = int(cli_main(argv))
        except SystemExit as exc:
            if isinstance(exc.code, int):
                code = exc.code
            else:
                code = 1
                buffer.write(f"{exc.code or 'command exited'}\n")
        except Exception as exc:  # noqa: BLE001 - keep the window alive
            code = 1
            buffer.write(f"{type(exc).__name__}: {exc}\n")
        text = buffer.getvalue().rstrip()
        if text:
            chunks.append(text)
        if on_output:
            on_output(chunks[-1])
        if code:
            break
    return code, "\n".join(chunks)


def open_path(path: Path) -> None:
    """Open a file or folder with the platform's default handler."""

    if hasattr(os, "startfile"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)], check=False)
    else:
        subprocess.run(["xdg-open", str(path)], check=False)


class GuiWindow:
    """Main window. Widget state is kept in simple tkinter variables."""

    def __init__(self, root: Any) -> None:
        self.root = root
        root.title("TraceToPT")
        root.geometry("1020x740")
        root.minsize(820, 560)

        self.topology_var = tk.StringVar()
        self.validation_var = tk.StringVar()
        self.out_dir_var = tk.StringVar(value=str(Path.cwd() / DEFAULT_OUT_DIR))
        self.discover_var = tk.BooleanVar(value=False)
        self.refine_var = tk.BooleanVar(value=False)
        self.strict_var = tk.BooleanVar(value=False)
        self.offline_var = tk.BooleanVar(value=True)
        self.targets_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready")
        self.exporter_vars: dict[str, Any] = {}
        self._queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        self._build()

    def _build(self) -> None:
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)

        ttk.Label(
            outer,
            text="TraceToPT: read-only discovery and Packet Tracer export",
            font=("Segoe UI", 13, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            outer,
            text="Run only on networks you own or are authorized to test.",
            foreground="#6c6a62",
        ).pack(anchor="w", pady=(0, 10))

        inputs = ttk.LabelFrame(outer, text="Input", padding=8)
        inputs.pack(fill="x", pady=(0, 8))
        inputs.columnconfigure(1, weight=1)

        ttk.Button(inputs, text="Use sample", command=self.use_sample).grid(row=0, column=0, padx=(0, 6))
        ttk.Entry(inputs, textvariable=self.topology_var).grid(row=0, column=1, sticky="ew")
        ttk.Button(inputs, text="Browse", command=self.browse_topology).grid(row=0, column=2, padx=(6, 0))

        ttk.Button(inputs, text="Validation", command=self.browse_validation).grid(
            row=1, column=0, padx=(0, 6), pady=(6, 0)
        )
        ttk.Entry(inputs, textvariable=self.validation_var).grid(
            row=1, column=1, sticky="ew", pady=(6, 0)
        )
        ttk.Button(inputs, text="Browse", command=self.browse_validation).grid(
            row=1, column=2, padx=(6, 0), pady=(6, 0)
        )

        ttk.Button(inputs, text="Output", command=self.browse_out_dir).grid(
            row=2, column=0, padx=(0, 6), pady=(6, 0)
        )
        ttk.Entry(inputs, textvariable=self.out_dir_var).grid(row=2, column=1, sticky="ew", pady=(6, 0))
        ttk.Button(inputs, text="Browse", command=self.browse_out_dir).grid(
            row=2, column=2, padx=(6, 0), pady=(6, 0)
        )

        options = ttk.LabelFrame(outer, text="Options", padding=8)
        options.pack(fill="x", pady=(0, 8))
        mode = ttk.Frame(options)
        mode.pack(fill="x")
        ttk.Radiobutton(mode, text="Export from topology", value=False, variable=self.discover_var).pack(side="left")
        ttk.Radiobutton(mode, text="Discover and export (live)", value=True, variable=self.discover_var).pack(
            side="left", padx=(12, 0)
        )
        toggles = ttk.Frame(options)
        toggles.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(toggles, text="Refine proposals", variable=self.refine_var).pack(side="left")
        ttk.Checkbutton(toggles, text="Strict exit codes", variable=self.strict_var).pack(side="left", padx=(12, 0))
        ttk.Checkbutton(toggles, text="Offline probes (skip ICMP)", variable=self.offline_var).pack(
            side="left", padx=(12, 0)
        )
        ttk.Label(toggles, text="Targets").pack(side="left", padx=(12, 0))
        ttk.Entry(toggles, textvariable=self.targets_var, width=26).pack(side="left")

        exporters = ttk.Frame(options)
        exporters.pack(fill="x", pady=(6, 0))
        ttk.Label(exporters, text="Exporters").pack(side="left")
        for name in available_exporters():
            variable = tk.BooleanVar(value=name in DEFAULT_EXPORTERS)
            self.exporter_vars[name] = variable
            ttk.Checkbutton(exporters, text=name, variable=variable).pack(side="left", padx=(10, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=(0, 8))
        self.run_button = ttk.Button(actions, text="Run", command=self.on_run)
        self.run_button.pack(side="left")
        ttk.Button(actions, text="Open output folder", command=self.open_output_folder).pack(
            side="left", padx=(8, 0)
        )
        ttk.Button(actions, text="Open visualizer", command=self.open_viewer).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Refresh reports", command=self.refresh_reports).pack(side="left", padx=(8, 0))
        ttk.Label(actions, textvariable=self.status_var).pack(side="right")

        notebook = ttk.Notebook(outer)
        notebook.pack(fill="both", expand=True)
        self.report_text = self._text_tab(notebook, "topology_report.md")
        self.pt_text = self._text_tab(notebook, "pt_script_commands.txt")
        self.log_text = self._text_tab(notebook, "Run log")

    def _text_tab(self, notebook: Any, title: str) -> Any:
        frame = ttk.Frame(notebook)
        notebook.add(frame, text=title)
        scroll = ttk.Scrollbar(frame)
        scroll.pack(side="right", fill="y")
        text = tk.Text(frame, wrap="none", yscrollcommand=scroll.set, font="TkFixedFont", height=14)
        text.pack(fill="both", expand=True)
        scroll.configure(command=text.yview)
        text.configure(state="disabled")
        return text

    def _replace_text(self, widget: Any, content: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", content)
        widget.configure(state="disabled")

    def _append_log(self, content: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", content + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def select_topology(self, path: str | Path) -> None:
        self.topology_var.set(str(path))

    def use_sample(self) -> None:
        sample = sample_topology_path()
        if sample is None:
            messagebox.showerror("TraceToPT", "The sample topology is not available.")
            return
        self.select_topology(sample)
        self.status_var.set("Loaded the sample topology path")

    def browse_topology(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Choose topology.json", filetypes=[("JSON", "*.json"), ("All files", "*.*")]
        )
        if chosen:
            self.select_topology(chosen)

    def browse_validation(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Choose validation.json", filetypes=[("JSON", "*.json"), ("All files", "*.*")]
        )
        if chosen:
            self.validation_var.set(chosen)

    def browse_out_dir(self) -> None:
        chosen = filedialog.askdirectory(title="Choose output folder")
        if chosen:
            self.out_dir_var.set(chosen)

    def collect_options(self) -> RunOptions:
        return RunOptions(
            topology=self.topology_var.get().strip() or None,
            validation=self.validation_var.get().strip() or None,
            out_dir=self.out_dir_var.get().strip(),
            exporters=[name for name, var in self.exporter_vars.items() if var.get()],
            refine=self.refine_var.get(),
            strict=self.strict_var.get(),
            offline=self.offline_var.get(),
            discover=self.discover_var.get(),
            targets=parse_targets(self.targets_var.get()),
        )

    def on_run(self) -> None:
        options = self.collect_options()
        errors = options.validate()
        if errors:
            messagebox.showerror("TraceToPT", "\n".join(errors))
            return
        if options.discover and not messagebox.askyesno(
            "Authorized networks only",
            "Discovery sends probes on the local network.\n"
            "Run it only on networks you own or are authorized to test.\n\nContinue?",
        ):
            return
        self.run_button.configure(state="disabled")
        self._append_log("Running: " + " ; ".join(" ".join(cmd) for cmd in options.commands()))
        self._queue = queue.Queue()
        threading.Thread(target=self._worker, args=(options,), daemon=True).start()
        self.root.after(100, self._poll_queue)

    def _worker(self, options: RunOptions) -> None:
        code, _log = execute_options(
            options, on_output=lambda text: self._queue.put(("log", text))
        )
        self._queue.put(("done", code))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                else:
                    self._append_log(f"Finished with exit code {payload}.")
                    self.status_var.set(f"Finished with exit code {payload}")
                    self.run_button.configure(state="normal")
                    self.refresh_reports()
                    return
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def refresh_reports(self) -> None:
        out_dir = self.out_dir_var.get().strip() or DEFAULT_OUT_DIR
        self._replace_text(self.report_text, read_report(out_dir, "topology_report.md"))
        self._replace_text(self.pt_text, read_report(out_dir, "pt_script_commands.txt"))
        self.status_var.set(f"Reports read from {out_dir}")

    def open_output_folder(self) -> None:
        out_dir = Path(self.out_dir_var.get().strip() or DEFAULT_OUT_DIR)
        out_dir.mkdir(parents=True, exist_ok=True)
        open_path(out_dir)

    def open_viewer(self) -> None:
        viewer = viewer_path()
        if viewer is None:
            messagebox.showerror("TraceToPT", "The topology visualizer file was not found.")
            return
        webbrowser.open(viewer.as_uri())
        self.status_var.set("Opened the visualizer in the browser")

    def self_check(self) -> tuple[bool, str]:
        problems: list[str] = []
        registered = set(available_exporters())
        if set(self.exporter_vars) != registered:
            problems.append(
                f"exporter checkboxes {sorted(self.exporter_vars)} do not match {sorted(registered)}"
            )
        if sample_topology_path() is None:
            problems.append("sample topology is missing")
        if viewer_path() is None:
            problems.append("topology visualizer is missing")
        if self.collect_options().export_argv()[:1] != ["export"]:
            problems.append("export command was not built")
        return (not problems, "; ".join(problems) or "GUI self-check passed")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tracetopt-gui", description="Desktop GUI for TraceToPT."
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="create the window, run internal checks, and exit",
    )
    parser.add_argument("--topology", help="preload a topology.json")
    args = parser.parse_args(argv)

    if not TK_AVAILABLE:
        if sys.stderr:
            print("tkinter is not available in this Python build.", file=sys.stderr)
        return 2
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        if sys.stderr:
            print(f"Cannot open a window: {exc}", file=sys.stderr)
        return 2

    window = GuiWindow(root)
    if args.topology:
        window.select_topology(args.topology)
    if args.self_check:
        ok, details = window.self_check()
        root.destroy()
        if sys.stdout:
            print(details)
        return 0 if ok else 1
    root.mainloop()
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
