"""Plain-text and machine-readable output. No third-party dependencies."""

from __future__ import annotations

import csv
import io
import json

from .model import ERROR, INFO, WARNING


def render_table(headers, rows, max_width: int = 0) -> str:
    """Fixed-width table. rows is a list of sequences of str."""
    rows = [[("" if c is None else str(c)) for c in row] for row in rows]
    if not rows:
        return "(nothing to show)"

    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            if i < len(widths):
                widths[i] = max(widths[i], len(cell))

    if max_width:
        widths = [min(w, max_width) for w in widths]

    def line(cells):
        out = []
        for i, cell in enumerate(cells):
            width = widths[i] if i < len(widths) else len(cell)
            if len(cell) > width:
                cell = cell[: width - 1] + "…"
            out.append(cell.ljust(width))
        return "  ".join(out).rstrip()

    parts = [line(headers), line(["-" * w for w in widths])]
    parts.extend(line(row) for row in rows)
    return "\n".join(parts)


def joined_table(rows, show_mode: bool = False) -> str:
    headers = ["Physical", "vJoy", "Elite key", "Function"]
    body = []
    for row in rows:
        cells = [row["physical"], row["vjoy"], row["elite_key"], row["function"]]
        if show_mode:
            cells.insert(0, row["mode"])
        body.append(cells)
    if show_mode:
        headers.insert(0, "Mode")
    return render_table(headers, body)


def chain_lines(rows) -> str:
    """The arrow form from the brief, one chain per line."""
    out = []
    for row in rows:
        out.append(
            f"{row['physical']:<32} ->  {row['vjoy']:<14} ->  {row['function']}"
        )
    return "\n".join(out) if out else "(nothing to show)"


def rows_to_csv(rows) -> str:
    buffer = io.StringIO()
    fields = ["mode", "device", "physical", "input_type", "vjoy", "elite_key",
              "function", "bound"]
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: row.get(k, "") for k in fields})
    return buffer.getvalue()


def rows_to_json(rows) -> str:
    return json.dumps(rows, indent=2)


def format_issues(issues, show_info: bool = True) -> str:
    if not issues:
        return "No issues found."
    lines = []
    for issue in issues:
        if issue.severity == INFO and not show_info:
            continue
        lines.append(str(issue))
    if not lines:
        return "No errors or warnings."
    return "\n".join(lines)


def issue_summary(issues) -> str:
    counts = {ERROR: 0, WARNING: 0, INFO: 0}
    for issue in issues:
        counts[issue.severity] = counts.get(issue.severity, 0) + 1
    return (
        f"{counts[ERROR]} error(s), {counts[WARNING]} warning(s), "
        f"{counts[INFO]} note(s)"
    )
