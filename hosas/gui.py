"""A small tkinter window: a file picker for each config file, then tabs.

Deliberately thin. Everything it shows comes from the same functions the CLI
uses, so there is no second implementation of the join to keep in step.
"""

from __future__ import annotations

import os
import traceback

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # pragma: no cover
    tk = None

from . import config as config_mod
from . import diff as diff_mod
from . import doctor as doctor_mod
from . import join as join_mod
from . import report
from . import search as search_mod
from .binds import default_bindings_dir, parse_binds
from .gremlin import parse_profile
from .validate import present_device_names, validate_all

MONO = ("Consolas", 10)


class App:
    def __init__(self, root, gremlin_path=None, binds_path=None, config_path=None):
        self.root = root
        self.root.title("HOSAS mapping - Gremlin + Elite Dangerous")
        self.root.geometry("1180x720")

        self.gremlin_var = tk.StringVar(value=gremlin_path or "")
        self.binds_var = tk.StringVar(value=binds_path or "")
        self.config_path = config_path
        self.model = None
        self.cfg = config_mod.Config()

        self._build_pickers()
        self._build_tabs()

        if gremlin_path and binds_path:
            self.reload()

    # ------------------------------------------------------------- layout

    def _build_pickers(self):
        frame = ttk.Frame(self.root, padding=8)
        frame.pack(fill="x")

        ttk.Label(frame, text="Gremlin profile").grid(row=0, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.gremlin_var, width=90).grid(
            row=0, column=1, sticky="we", padx=6
        )
        ttk.Button(frame, text="Browse...", command=self.pick_gremlin).grid(
            row=0, column=2
        )

        ttk.Label(frame, text="Elite binds").grid(row=1, column=0, sticky="w", pady=4)
        ttk.Entry(frame, textvariable=self.binds_var, width=90).grid(
            row=1, column=1, sticky="we", padx=6, pady=4
        )
        ttk.Button(frame, text="Browse...", command=self.pick_binds).grid(
            row=1, column=2, pady=4
        )

        ttk.Button(frame, text="Load / refresh", command=self.reload).grid(
            row=2, column=1, sticky="w", padx=6, pady=(4, 0)
        )
        self.status = ttk.Label(frame, text="Pick both files, then Load.")
        self.status.grid(row=2, column=1, sticky="e", padx=6)
        frame.columnconfigure(1, weight=1)

    def _build_tabs(self):
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        self.tree = self._add_tree_tab()
        self.orphans_text = self._add_text_tab("Orphans")
        self.issues_text = self._add_text_tab("Validation")
        self._add_search_tab()
        self._add_diff_tab()

    def _add_tree_tab(self):
        frame = ttk.Frame(self.tabs)
        self.tabs.add(frame, text="Joined view")
        columns = ("physical", "vjoy", "key", "function")
        tree = ttk.Treeview(frame, columns=columns, show="headings")
        for column, heading, width in (
            ("physical", "Physical control", 320),
            ("vjoy", "vJoy input", 150),
            ("key", "Elite key", 150),
            ("function", "Game function", 380),
        ):
            tree.heading(column, text=heading)
            tree.column(column, width=width, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        tree.tag_configure("unbound", foreground="#999999")
        return tree

    def _add_text_tab(self, title):
        frame = ttk.Frame(self.tabs)
        self.tabs.add(frame, text=title)
        text = tk.Text(frame, wrap="none", font=MONO)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return text

    def _add_search_tab(self):
        frame = ttk.Frame(self.tabs, padding=6)
        self.tabs.add(frame, text="Search")

        bar = ttk.Frame(frame)
        bar.pack(fill="x")
        ttk.Label(
            bar,
            text="e.g. 'left trigger'  or  'what do I press to deploy hardpoints'",
        ).pack(side="left")
        self.query_var = tk.StringVar()
        entry = ttk.Entry(frame, textvariable=self.query_var)
        entry.pack(fill="x", pady=6)
        entry.bind("<Return>", lambda _event: self.run_search())
        ttk.Button(frame, text="Search", command=self.run_search).pack(anchor="w")

        self.search_text = tk.Text(frame, wrap="none", font=MONO)
        self.search_text.pack(fill="both", expand=True, pady=6)

    def _add_diff_tab(self):
        frame = ttk.Frame(self.tabs, padding=6)
        self.tabs.add(frame, text="Diff")

        ttk.Label(
            frame,
            text=(
                "Compare an older Gremlin profile with the one loaded above, to "
                "see which Elite bindings the renumbering just invalidated."
            ),
        ).pack(anchor="w")

        row = ttk.Frame(frame)
        row.pack(fill="x", pady=6)
        self.old_var = tk.StringVar()
        ttk.Label(row, text="Old profile").pack(side="left")
        ttk.Entry(row, textvariable=self.old_var).pack(
            side="left", fill="x", expand=True, padx=6
        )
        ttk.Button(row, text="Browse...", command=self.pick_old).pack(side="left")
        ttk.Button(row, text="Compare", command=self.run_diff).pack(
            side="left", padx=6
        )

        self.diff_text = tk.Text(frame, wrap="none", font=MONO)
        self.diff_text.pack(fill="both", expand=True)

    # ------------------------------------------------------------ actions

    def pick_gremlin(self):
        path = filedialog.askopenfilename(
            title="Select the Joystick Gremlin profile",
            filetypes=[("Gremlin profile", "*.xml"), ("All files", "*.*")],
        )
        if path:
            self.gremlin_var.set(path)

    def pick_binds(self):
        path = filedialog.askopenfilename(
            title="Select the Elite Dangerous binds file",
            initialdir=default_bindings_dir() or os.getcwd(),
            filetypes=[("Elite binds", "*.binds"), ("All files", "*.*")],
        )
        if path:
            self.binds_var.set(path)

    def pick_old(self):
        path = filedialog.askopenfilename(
            title="Select the previous Gremlin profile",
            filetypes=[("Gremlin profile", "*.xml"), ("All files", "*.*")],
        )
        if path:
            self.old_var.set(path)

    def reload(self):
        gremlin_path = self.gremlin_var.get().strip()
        binds_path = self.binds_var.get().strip()
        if not gremlin_path or not binds_path:
            messagebox.showinfo("HOSAS", "Pick both files first.")
            return
        try:
            profile = parse_profile(gremlin_path)
            elite = parse_binds(binds_path)
            self.cfg = config_mod.discover(self.config_path, gremlin_path, binds_path)
            self.model = join_mod.build(profile, elite, self.cfg)
        except Exception as exc:
            messagebox.showerror("HOSAS", f"{type(exc).__name__}: {exc}")
            return

        self._fill_tree()
        self._fill_orphans()
        self._fill_issues(profile, elite)
        self.status.config(
            text=(
                f"{len(self.model.bound_chains())} chains, "
                f"{len(self.model.wasted)} unbound, {len(self.model.dead)} dead"
            )
        )

    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for row in join_mod.rows(self.model):
            self.tree.insert(
                "",
                "end",
                values=(row["physical"], row["vjoy"], row["elite_key"],
                        row["function"]),
                tags=() if row["bound"] else ("unbound",),
            )

    def _set_text(self, widget, content):
        widget.delete("1.0", "end")
        widget.insert("1.0", content)

    def _fill_orphans(self):
        lines = ["Mapped in Gremlin, bound to nothing in Elite", "-" * 60]
        if self.model.wasted:
            for chain in self.model.wasted:
                lines.append(
                    f"  {self.cfg.describe(chain.physical):<36} "
                    f"-> {chain.target.label()}"
                )
        else:
            lines.append("  (none)")

        lines += ["", "Bound in Elite, populated by nothing in Gremlin", "-" * 60]
        if self.model.dead:
            for binding in self.model.dead:
                lines.append(f"  {binding.function:<36} <- {binding.key}")
            lines.append("")
            lines.append("  These look correct in the menu and do nothing.")
        else:
            lines.append("  (none)")

        if self.model.partial_hats:
            lines += ["", "Hats with unbound directions", "-" * 60]
            for mapping, unbound in self.model.partial_hats:
                lines.append(
                    f"  {self.cfg.describe(mapping.physical):<36} "
                    f"-> {mapping.target.label()}: {', '.join(unbound)}"
                )

        self._set_text(self.orphans_text, "\n".join(lines))

    def _fill_issues(self, profile, elite):
        present = present_device_names(profile, self.cfg)
        issues = validate_all(profile, elite, self.cfg, self.model, present)
        directory = default_bindings_dir()
        if directory:
            issues += doctor_mod.check_bindings_dir(directory)
        text = report.format_issues(issues) + "\n\n" + report.issue_summary(issues)
        self._set_text(self.issues_text, text)

    def run_search(self):
        if self.model is None:
            self._set_text(self.search_text, "Load both files first.")
            return
        chains = search_mod.search(self.model, self.query_var.get())
        self._set_text(self.search_text, search_mod.format_results(chains, self.cfg))

    def run_diff(self):
        old_path = self.old_var.get().strip()
        new_path = self.gremlin_var.get().strip()
        if not old_path or not new_path:
            self._set_text(self.diff_text, "Pick an old profile and load a new one.")
            return
        try:
            old = parse_profile(old_path)
            new = parse_profile(new_path)
            elite = self.model.binds if self.model else None
            result = diff_mod.diff_profiles(old, new, elite, self.cfg)
            self._set_text(self.diff_text, diff_mod.format_report(result, self.cfg))
        except Exception:
            self._set_text(self.diff_text, traceback.format_exc())


def main(gremlin_path=None, binds_path=None, config_path=None) -> int:
    if tk is None:  # pragma: no cover
        print("tkinter is not available on this Python, so the window cannot open.")
        print()
        print("  Run 'python hosas.py env' for details, or use the command line:")
        print("    python hosas.py show -g <profile.xml> -b <file.binds>")
        return 2

    try:
        root = tk.Tk()
    except Exception as exc:  # pragma: no cover - headless / no display
        print(f"Could not open a window: {type(exc).__name__}: {exc}")
        print("Run 'python hosas.py env' for details.")
        return 2

    try:
        App(root, gremlin_path, binds_path, config_path)
    except Exception:  # pragma: no cover
        # Without this the window dies before it is drawn and the console
        # closes with it, which looks like nothing happened at all.
        traceback.print_exc()
        try:
            messagebox.showerror("HOSAS", traceback.format_exc())
        except Exception:
            pass
        root.destroy()
        return 1

    root.mainloop()
    return 0
