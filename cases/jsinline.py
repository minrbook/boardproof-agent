"""Inline `// @include <relative-path>` directives when loading case JS scripts."""

from pathlib import Path
import re

CASES_DIR = Path(__file__).resolve().parent
_INCLUDE_RE = re.compile(r"^\s*//\s*@include\s+(\S+)\s*$")


def _ensure_within_root(target: Path, allowed_root: Path, raw_ref: str) -> None:
    try:
        target.relative_to(allowed_root)
    except ValueError as exc:
        raise ValueError(f"Include path escapes allowed root ({allowed_root}): {raw_ref}") from exc


def _expand(current: Path, allowed_root: Path, stack: tuple[Path, ...]) -> str:
    text = current.read_text(encoding="utf-8")
    out: list[str] = []
    for line_no, line in enumerate(text.splitlines(keepends=True), start=1):
        match = _INCLUDE_RE.match(line)
        if match is None:
            if "@include" in line:
                raise ValueError(f"Unresolved or malformed @include at {current}:{line_no}: {line.strip()}")
            out.append(line)
            continue

        rel_ref = match.group(1)
        rel_path = Path(rel_ref)
        if rel_path.is_absolute():
            raise ValueError(f"Include path must be relative: {rel_ref}")

        target = (current.parent / rel_path).resolve()
        _ensure_within_root(target, allowed_root, rel_ref)
        if not target.is_file():
            raise FileNotFoundError(f"Included script not found: {target}")
        if target in stack:
            cycle = " -> ".join(str(p) for p in (*stack, target))
            raise ValueError(f"Circular @include detected: {cycle}")

        included = _expand(target, allowed_root, (*stack, target))
        if line.endswith("\n") and not included.endswith("\n"):
            included += "\n"
        out.append(included)

    result = "".join(out)
    if "@include" in result:
        raise ValueError(f"Unresolved @include directive remaining after expanding {current}")
    return result


def load_script(path: Path, root: Path | None = None) -> str:
    """Read a UTF-8 JS script and recursively inline `// @include <relpath>` lines."""
    allowed_root = CASES_DIR if root is None else Path(root).resolve()
    resolved = Path(path).resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Script not found: {resolved}")
    return _expand(resolved, allowed_root, (resolved,))
