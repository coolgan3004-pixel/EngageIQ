"""Build deployment ZIPs for Azure App Service (forward-slash paths, unlike PowerShell 5 Compress-Archive).

    python scripts/make_zip.py api  <out.zip>   # app/, alembic/, alembic.ini, config/, requirements.txt
    python scripts/make_zip.py web  <out.zip>   # web/.next/standalone (+ static assets) after a standalone build
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"__pycache__", ".mypy_cache", ".pytest_cache"}


def _add_tree(zf: zipfile.ZipFile, folder: Path, arc_prefix: str) -> int:
    count = 0
    for path in sorted(folder.rglob("*")):
        if path.is_dir() or SKIP_DIRS.intersection(path.parts) or path.suffix == ".pyc":
            continue
        zf.write(path, f"{arc_prefix}{path.relative_to(folder).as_posix()}")
        count += 1
    return count


def api(out: Path) -> int:
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        count = sum(_add_tree(zf, ROOT / d, f"{d}/") for d in ("app", "alembic", "config"))
        for name in ("alembic.ini", "requirements.txt"):
            zf.write(ROOT / name, name)
            count += 1
    return count


def web(out: Path) -> int:
    standalone = ROOT / "web" / ".next" / "standalone"
    if not (standalone / "server.js").exists():
        raise SystemExit("web/.next/standalone/server.js missing - run the build with NEXT_OUTPUT=standalone first")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        count = _add_tree(zf, standalone, "")
        count += _add_tree(zf, ROOT / "web" / ".next" / "static", ".next/static/")
        public = ROOT / "web" / "public"
        if public.is_dir():
            count += _add_tree(zf, public, "public/")
        # App Service sets HOSTNAME to the container name; listen on all interfaces on Azure's PORT.
        zf.writestr("start.js", "process.env.HOSTNAME = '0.0.0.0';\nrequire('./server.js');\n")
        count += 1
    return count


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in {"api", "web"}:
        raise SystemExit(__doc__)
    target = Path(sys.argv[2]).resolve()
    files = api(target) if sys.argv[1] == "api" else web(target)
    print(f"{target} ({files} files, {target.stat().st_size / 1048576:.1f} MB)")
