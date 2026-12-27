"""A small TOML reader, used only when the standard library has none.

Python 3.11 ships tomllib and this module is never touched there. On 3.9/3.10
it keeps the tool dependency-free rather than making the user pip-install
something before they can look at their own joystick mapping.

It covers the subset the tool's own files use: comments, tables, arrays of
tables (including nested ones like [[axis.bind]]), strings, integers, floats,
booleans, arrays and inline tables. It is not a general TOML implementation
and does not pretend to be - it raises rather than guessing.
"""

from __future__ import annotations


class TomlError(ValueError):
    pass


def load(handle) -> dict:
    data = handle.read()
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return loads(data)


def loads(text: str) -> dict:
    root: dict = {}
    current = root
    # Declared table headers, so a duplicate [vjoy] is an error here exactly
    # as it is under the real tomllib, rather than silently merging.
    declared = set()
    for lineno, raw in enumerate(_logical_lines(text), start=1):
        line = raw.strip()
        if not line:
            continue
        try:
            if line.startswith("[["):
                if not line.endswith("]]"):
                    raise TomlError("unterminated [[table]] header")
                path = tuple(_split_path(line[2:-2]))
                if path in declared:
                    raise TomlError(
                        f"cannot redefine {'.'.join(path)} as an array of "
                        "tables; it is already a table"
                    )
                current = _append_array_table(root, list(path))
            elif line.startswith("["):
                if not line.endswith("]"):
                    raise TomlError("unterminated [table] header")
                path = tuple(_split_path(line[1:-1]))
                if path in declared or _is_array(root, path):
                    raise TomlError(f"cannot declare {'.'.join(path)} twice")
                declared.add(path)
                current = _table(root, list(path))
            else:
                raw_key, _, value = _split_pair(line, unquote_key=False)
                key_path = _split_path(raw_key)
                target = current
                for part in key_path[:-1]:  # dotted key: vjoy.device_id = 1
                    child = target.setdefault(part, {})
                    if not isinstance(child, dict):
                        raise TomlError(f"{part!r} is a value, not a table")
                    target = child
                leaf = key_path[-1]
                if leaf in target:
                    raise TomlError(f"cannot redefine key {leaf!r}")
                target[leaf] = _value(value)
        except TomlError as exc:
            raise TomlError(f"line {lineno}: {exc}\n  {raw.strip()}") from None
    return root


# --------------------------------------------------------------------------


def _logical_lines(text: str):
    """Yield lines with comments removed, joining unbalanced brackets."""
    buffer = ""
    depth = 0
    for raw in text.splitlines():
        stripped, delta = _strip_comment(raw)
        depth += delta
        buffer = f"{buffer} {stripped.strip()}".strip() if buffer else stripped
        if depth <= 0:
            depth = 0
            yield buffer
            buffer = ""
    if buffer:
        yield buffer


def _strip_comment(line: str):
    """Remove a trailing # comment, ignoring # inside quotes. Also returns the
    net change in [ / { nesting so multi-line arrays can be joined."""
    out = []
    quote = ""
    depth = 0
    index = 0
    while index < len(line):
        char = line[index]
        if quote:
            out.append(char)
            if char == "\\" and quote == '"' and index + 1 < len(line):
                out.append(line[index + 1])
                index += 2
                continue
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
            out.append(char)
        elif char == "#":
            break
        else:
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
            out.append(char)
        index += 1
    text = "".join(out)
    # A table header is balanced; only unbalanced value brackets should join.
    if text.strip().startswith("[") and depth == 0:
        return text, 0
    return text, depth


def _split_pair(line: str, unquote_key: bool = True):
    quote = ""
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "=":
            key = line[:index].strip()
            return (_unquote(key) if unquote_key else key), "=", line[index + 1:].strip()
    raise TomlError("expected key = value")


def _split_path(header: str):
    parts = []
    current = ""
    quote = ""
    for char in header:
        if quote:
            current += char
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
            current += char
        elif char == ".":
            parts.append(_unquote(current.strip()))
            current = ""
        else:
            current += char
    parts.append(_unquote(current.strip()))
    if not all(parts):
        raise TomlError(f"empty key in header {header!r}")
    return parts


def _unquote(key: str) -> str:
    if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
        return key[1:-1]
    return key


def _is_array(root: dict, path) -> bool:
    """True if this path already names an array of tables."""
    node = root
    for part in path[:-1]:
        node = node.get(part) if isinstance(node, dict) else None
        if isinstance(node, list) and node:
            node = node[-1]
        if not isinstance(node, dict):
            return False
    return isinstance(node.get(path[-1]), list) if isinstance(node, dict) else False


def _table(root: dict, path) -> dict:
    node = root
    for part in path:
        child = node.get(part)
        if child is None:
            child = {}
            node[part] = child
        elif isinstance(child, list):
            if not child:
                raise TomlError(f"table {part!r} array is empty")
            child = child[-1]
        if not isinstance(child, dict):
            raise TomlError(f"{part!r} is a value, not a table")
        node = child
    return node


def _append_array_table(root: dict, path) -> dict:
    parent = _table(root, path[:-1])
    array = parent.setdefault(path[-1], [])
    if not isinstance(array, list):
        raise TomlError(f"{path[-1]!r} is not an array of tables")
    entry: dict = {}
    array.append(entry)
    return entry


def _value(text: str):
    text = text.strip()
    if not text:
        raise TomlError("missing value")

    if text[0] == '"':
        return _basic_string(text)
    if text[0] == "'":
        end = text.find("'", 1)
        if end == -1:
            raise TomlError("unterminated literal string")
        return text[1:end]
    if text[0] == "[":
        return [_value(item) for item in _split_items(text[1:_matching(text, "[", "]")])]
    if text[0] == "{":
        out = {}
        for item in _split_items(text[1:_matching(text, "{", "}")]):
            key, _, value = _split_pair(item)
            if key in out:
                raise TomlError(f"duplicate inline table key {key!r}")
            out[key] = _value(value)
        return out
    if text in ("true", "false"):
        return text == "true"

    body = text.lstrip("+-")
    if body[:2].lower() in ("0x", "0o", "0b"):
        base = {"x": 16, "o": 8, "b": 2}[body[1].lower()]
        try:
            value = int(body[2:].replace("_", ""), base)
        except ValueError:
            raise TomlError(f"cannot parse value {text!r}") from None
        return -value if text.startswith("-") else value

    digits = body.replace("_", "")
    if digits and digits[0] == "0" and digits not in ("0",):
        if not digits.startswith("0."):
            raise TomlError(f"leading zeros are not allowed: {text!r}")

    try:
        return int(text.replace("_", ""))
    except ValueError:
        pass
    try:
        return float(text.replace("_", ""))
    except ValueError:
        pass
    raise TomlError(f"cannot parse value {text!r}")


def _matching(text: str, open_char: str, close_char: str) -> int:
    depth = 0
    quote = ""
    for index, char in enumerate(text):
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == open_char:
            depth += 1
        elif char == close_char:
            depth -= 1
            if depth == 0:
                return index
    raise TomlError(f"unbalanced {open_char}{close_char}")


def _split_items(body: str):
    items = []
    current = ""
    depth = 0
    quote = ""
    for char in body:
        if quote:
            current += char
            if char == quote:
                quote = ""
            continue
        if char in "\"'":
            quote = char
            current += char
            continue
        if char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        if char == "," and depth == 0:
            if current.strip():
                items.append(current.strip())
            current = ""
            continue
        current += char
    if current.strip():
        items.append(current.strip())
    return items


_ESCAPES = {
    "b": "\b",
    "t": "\t",
    "n": "\n",
    "f": "\f",
    "r": "\r",
    '"': '"',
    "\\": "\\",
}


def _basic_string(text: str) -> str:
    out = []
    index = 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 1
            if index >= len(text):
                raise TomlError("dangling escape")
            escape = text[index]
            if escape in _ESCAPES:
                out.append(_ESCAPES[escape])
            elif escape in ("u", "U"):
                width = 4 if escape == "u" else 8
                digits = text[index + 1: index + 1 + width]
                if len(digits) != width:
                    raise TomlError(f"truncated \\{escape} escape")
                try:
                    code = int(digits, 16)
                except ValueError:
                    raise TomlError(
                        f"invalid \\{escape} escape: {digits!r}"
                    ) from None
                if 0xD800 <= code <= 0xDFFF or code > 0x10FFFF:
                    raise TomlError(
                        f"\\{escape}{digits} is not a Unicode scalar value"
                    )
                out.append(chr(code))
                index += width
            else:
                # Silently dropping the backslash would corrupt the value.
                raise TomlError(f"invalid escape sequence \\{escape}")
            index += 1
            continue
        if char == '"':
            return "".join(out)
        out.append(char)
        index += 1
    raise TomlError("unterminated string")
