"""Command line interface."""

from __future__ import annotations

import argparse
import os
import sys

from . import config as config_mod
from . import diff as diff_mod
from . import doctor as doctor_mod
from . import generate as generate_mod
from . import join as join_mod
from . import report
from . import search as search_mod
from .binds import BindsFormatError, default_bindings_dir, parse_binds
from .gremlin import GremlinFormatError, parse_profile
from .model import ERROR
from .validate import present_device_names, validate_all


# --------------------------------------------------------------------------
# File pickers
# --------------------------------------------------------------------------


def _pick_file(title: str, patterns) -> str:
    """Native file picker. Returns "" if tkinter is unavailable or cancelled."""
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError:
        return ""
    try:
        root = tkinter.Tk()
        root.withdraw()
        path = filedialog.askopenfilename(title=title, filetypes=patterns)
        root.destroy()
        return path or ""
    except Exception:
        return ""


def resolve_gremlin(path):
    if path:
        return path
    picked = _pick_file(
        "Select the Joystick Gremlin profile",
        [("Gremlin profile", "*.xml"), ("All files", "*.*")],
    )
    if not picked:
        raise SystemExit("No Gremlin profile given (use --gremlin).")
    return picked


def resolve_binds(path, required=True):
    if path:
        return path
    start = default_bindings_dir()
    picked = _pick_file(
        "Select the Elite Dangerous binds file"
        + (f"  ({start})" if start else ""),
        [("Elite binds", "*.binds"), ("All files", "*.*")],
    )
    if not picked and required:
        raise SystemExit("No binds file given (use --binds).")
    return picked or None


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------


def load_all(args, binds_required=True):
    gremlin_path = resolve_gremlin(getattr(args, "gremlin", None))
    binds_path = resolve_binds(getattr(args, "binds", None), binds_required)

    try:
        profile = parse_profile(gremlin_path)
    except (GremlinFormatError, OSError) as exc:
        raise SystemExit(f"error: {exc}")

    binds = None
    if binds_path:
        try:
            binds = parse_binds(binds_path)
        except (BindsFormatError, OSError) as exc:
            raise SystemExit(f"error: {exc}")

    cfg = config_mod.discover(getattr(args, "config", None), gremlin_path, binds_path)
    model = join_mod.build(profile, binds, cfg)
    return profile, binds, cfg, model


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------


def cmd_show(args) -> int:
    _, _, cfg, model = load_all(args)
    rows = join_mod.rows(model, include_unbound=not args.bound_only)
    multi_mode = len({r["mode"] for r in rows}) > 1

    if args.format == "chain":
        print(report.chain_lines(rows))
    elif args.format == "csv":
        sys.stdout.write(report.rows_to_csv(rows))
    elif args.format == "json":
        print(report.rows_to_json(rows))
    else:
        print(report.joined_table(rows, show_mode=multi_mode))

    if args.format in ("table", "chain"):
        print()
        print(
            f"{len(model.bound_chains())} complete chain(s), "
            f"{len(model.wasted)} mapped but unbound, "
            f"{len(model.dead)} dead bind(s)."
        )
    return 0


def cmd_orphans(args) -> int:
    _, _, cfg, model = load_all(args)

    print("Mapped in Gremlin, bound to nothing in Elite (wasted inputs)")
    print("-" * 62)
    if model.wasted:
        for chain in model.wasted:
            print(f"  {cfg.describe(chain.physical):<34} -> {chain.target.label()}")
    else:
        print("  (none)")

    if model.partial_hats:
        print()
        print("Hats with unbound directions")
        print("-" * 62)
        for mapping, unbound in model.partial_hats:
            print(
                f"  {cfg.describe(mapping.physical):<34} "
                f"-> {mapping.target.label()}: {', '.join(unbound)}"
            )

    print()
    print("Bound in Elite, populated by nothing in Gremlin (dead binds)")
    print("-" * 62)
    if model.dead:
        for binding in model.dead:
            print(f"  {binding.function:<34} <- {binding.key}")
        print()
        print("  These look correct in the controls menu and do nothing.")
    else:
        print("  (none)")
    return 0


def cmd_validate(args) -> int:
    profile, binds, cfg, model = load_all(args)
    present = present_device_names(profile, cfg)
    issues = validate_all(profile, binds, cfg, model, present)

    if args.bindings_dir is not False:
        directory = args.bindings_dir or default_bindings_dir()
        if directory:
            issues += doctor_mod.check_bindings_dir(directory)

    print(report.format_issues(issues, show_info=not args.quiet))
    print()
    print(report.issue_summary(issues))
    return 1 if any(i.severity == ERROR for i in issues) else 0


def cmd_diff(args) -> int:
    try:
        old = parse_profile(args.old)
        new = parse_profile(args.new)
    except (GremlinFormatError, OSError) as exc:
        raise SystemExit(f"error: {exc}")

    binds = None
    if args.binds:
        try:
            binds = parse_binds(args.binds)
        except (BindsFormatError, OSError) as exc:
            raise SystemExit(f"error: {exc}")

    cfg = config_mod.discover(args.config, args.new, args.old, args.binds)
    result = diff_mod.diff_profiles(old, new, binds, cfg)
    print(diff_mod.format_report(result, cfg))

    if binds is None:
        print()
        print("Pass --binds to see which Elite bindings these changes break.")
    return 1 if result.impacts else 0


def cmd_search(args) -> int:
    _, _, cfg, model = load_all(args)
    query = " ".join(args.query)
    chains = search_mod.search(model, query, limit=args.limit)
    print(search_mod.format_results(chains, cfg))
    return 0 if chains else 1


def cmd_doctor(args) -> int:
    directory = args.bindings_dir or default_bindings_dir()
    if not directory:
        raise SystemExit(
            "No bindings folder found. Pass --bindings-dir, or run on the "
            r"machine with %LOCALAPPDATA%\Frontier Developments\Elite Dangerous"
            r"\Options\Bindings"
        )
    issues = doctor_mod.check_bindings_dir(directory)
    print(f"Bindings folder: {directory}")
    print()
    print(report.format_issues(issues))
    print()
    print(report.issue_summary(issues))
    return 1 if any(i.severity == ERROR for i in issues) else 0


def cmd_export(args) -> int:
    _, _, cfg, model = load_all(args)
    spec = generate_mod.spec_from_model(model)
    if args.out:
        generate_mod.save(spec, args.out)
        print(f"Wrote {args.out} ({len(spec.entries)} inputs)")
    else:
        sys.stdout.write(generate_mod.dumps(spec))
    return 0


def cmd_generate(args) -> int:
    cfg = config_mod.discover(args.config, args.mapping, args.binds)
    try:
        spec = generate_mod.load(args.mapping)
    except (generate_mod.MappingError, OSError) as exc:
        raise SystemExit(f"error: {exc}")

    template = None
    if args.binds_out:
        binds_path = resolve_binds(args.binds, required=True)
        try:
            template = parse_binds(binds_path)
        except (BindsFormatError, OSError) as exc:
            raise SystemExit(f"error: {exc}")

    try:
        written = generate_mod.generate(
            spec,
            cfg,
            gremlin_out=args.gremlin_out,
            binds_out=args.binds_out,
            binds_template=template,
            force=args.force,
        )
    except generate_mod.MappingError as exc:
        raise SystemExit(f"error: {exc}")

    for key in ("gremlin", "binds"):
        if key in written:
            print(f"Wrote {written[key]}")
    warnings = [i for i in written["issues"] if i.severity != ERROR]
    if warnings:
        print()
        print(report.format_issues(warnings))
    return 0


def cmd_selftest(args) -> int:
    from .selftest import run

    return run(
        getattr(args, "gremlin", None),
        getattr(args, "binds", None),
        getattr(args, "config", None),
    )


def cmd_gui(args) -> int:
    from .gui import main as gui_main

    return gui_main(args.gremlin, args.binds, args.config)


# --------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------


def _add_common(parser, binds_required=True):
    parser.add_argument("--gremlin", "-g", help="Joystick Gremlin profile (.xml)")
    parser.add_argument("--binds", "-b", help="Elite Dangerous binds file (.binds)")
    parser.add_argument("--config", "-c", help="hosas.toml with roles and labels")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hosas",
        description=(
            "Join a Joystick Gremlin profile and an Elite Dangerous binds file "
            "into one view: physical control -> vJoy input -> game function."
        ),
    )
    subparsers = parser.add_subparsers(dest="command")

    show = subparsers.add_parser("show", help="the joined view (default)")
    _add_common(show)
    show.add_argument(
        "--format", "-f", choices=["table", "chain", "csv", "json"], default="table"
    )
    show.add_argument("--bound-only", action="store_true",
                      help="hide inputs that reach no game function")
    show.set_defaults(func=cmd_show)

    orphans = subparsers.add_parser(
        "orphans", help="wasted inputs and dead binds, both directions"
    )
    _add_common(orphans)
    orphans.set_defaults(func=cmd_orphans)

    validate = subparsers.add_parser("validate", help="run every check")
    _add_common(validate)
    validate.add_argument("--bindings-dir", default=None,
                          help="also check this Elite Bindings folder")
    validate.add_argument("--no-bindings-dir", dest="bindings_dir",
                          action="store_const", const=False,
                          help="skip the folder-level checks")
    validate.add_argument("--quiet", "-q", action="store_true",
                          help="errors and warnings only")
    validate.set_defaults(func=cmd_validate)

    diff = subparsers.add_parser(
        "diff", help="which Elite bindings a profile change just broke"
    )
    diff.add_argument("--old", required=True, help="previous Gremlin profile")
    diff.add_argument("--new", required=True, help="current Gremlin profile")
    diff.add_argument("--binds", "-b", help="binds file, to report broken bindings")
    diff.add_argument("--config", "-c")
    diff.set_defaults(func=cmd_diff)

    search = subparsers.add_parser(
        "search", help="look up a control or a function from either end"
    )
    _add_common(search)
    search.add_argument("query", nargs="+")
    search.add_argument("--limit", type=int, default=0)
    search.set_defaults(func=cmd_search)

    doctor = subparsers.add_parser(
        "doctor", help="check the Elite Bindings folder for preset collisions"
    )
    doctor.add_argument("--bindings-dir", default=None)
    doctor.set_defaults(func=cmd_doctor)

    export = subparsers.add_parser(
        "export", help="write the joined mapping out as an editable mapping.toml"
    )
    _add_common(export)
    export.add_argument("--out", "-o", help="output path (default: stdout)")
    export.set_defaults(func=cmd_export)

    generate = subparsers.add_parser(
        "generate", help="write both config files from an edited mapping.toml"
    )
    generate.add_argument("--mapping", "-m", required=True)
    generate.add_argument("--gremlin-out", help="Gremlin profile to write")
    generate.add_argument("--binds-out", help="binds file to write")
    generate.add_argument("--binds", "-b",
                          help="existing binds file to use as the template")
    generate.add_argument("--config", "-c")
    generate.add_argument("--force", action="store_true",
                          help="write even if validation found errors")
    generate.set_defaults(func=cmd_generate)

    selftest = subparsers.add_parser(
        "selftest", help="round-trip both formats and check nothing is lost"
    )
    _add_common(selftest)
    selftest.set_defaults(func=cmd_selftest)

    gui = subparsers.add_parser("gui", help="small window with file pickers")
    _add_common(gui)
    gui.set_defaults(func=cmd_gui)

    env = subparsers.add_parser(
        "env", help="report the Python and tkinter situation (for troubleshooting)"
    )
    env.set_defaults(func=cmd_env)

    return parser


def cmd_env(args) -> int:
    """Everything needed to work out why the window will not open."""
    import platform

    print("HOSAS environment check")
    print("-" * 46)
    print(f"  python      {sys.version.split()[0]}  ({sys.executable})")
    print(f"  platform    {platform.platform()}")
    print(f"  tool folder {os.path.dirname(os.path.dirname(os.path.abspath(__file__)))}")

    try:
        import tkinter

        print(f"  tkinter     yes (Tk {tkinter.TkVersion})")
        try:
            root = tkinter.Tk()
            root.withdraw()
            root.destroy()
            print("  window test opened and closed a window successfully")
            gui_ok = True
        except Exception as exc:
            print(f"  window test FAILED: {type(exc).__name__}: {exc}")
            gui_ok = False
    except Exception as exc:
        print(f"  tkinter     NO - {type(exc).__name__}: {exc}")
        print()
        print("  tkinter ships with the python.org installer but is missing from")
        print("  some builds (Microsoft Store Python, some conda envs). Reinstall")
        print("  Python from python.org with 'tcl/tk and IDLE' ticked, or use the")
        print("  command line: python hosas.py show")
        return 1

    bindings = default_bindings_dir()
    print(f"  ED bindings {bindings or 'not found'}")
    print()
    print("GUI should work." if gui_ok else "GUI will not open on this Python.")
    return 0 if gui_ok else 1


def have_tkinter() -> bool:
    try:
        import tkinter  # noqa: F401
    except Exception:
        return False
    return True


def main(argv=None) -> int:
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        # No arguments means someone double-clicked or just typed the name.
        # Open the window: printing a table and exiting looks like the tool
        # did nothing, because the console closes with it.
        if os.environ.get("HOSAS_CLI"):
            argv = ["show"]
        else:
            argv = ["gui"] if have_tkinter() else ["show"]
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
