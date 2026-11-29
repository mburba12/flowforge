"""Build the Krov Document Control Windows installer (x64, no Docker needed).

usage (from the repository root, after `npm run build` in web/ with NEXT_PUBLIC_EDITION=doc-control):
    python apps/doc-control/windows/build_windows.py <build dir> <version> [--clean] [--runtimes-only]

<build dir> must hold samples/ (the example QMS: qms-import-manifest.csv and documents/), dl/ (python-3.12.*-embed-amd64.zip, node-v22.*-win-x64.zip,
postgresql-16.*-windows-x64-binaries.zip), wheels/ (win_amd64 wheels of the API's
dependencies) and innosetup/ISCC.exe; docs/ (optional) is copied into the installation.
The installer is written to <build dir>/out.

The runtimes (python, pgsql, node) are kept in <build dir>/stage between builds; --clean
rebuilds them. Everything that comes from this repository is staged afresh every time.
--runtimes-only stages the runtimes and stops.
"""

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".mypy_cache", ".pytest_cache")
PACKAGES = [
    "fastapi", "uvicorn[standard]", "sqlalchemy[asyncio]", "asyncpg", "greenlet", "alembic",
    "pydantic-settings", "email-validator", "pyjwt", "pwdlib[argon2]", "python-multipart", "httpx",
    "cryptography", "openpyxl",
]


def log(msg: str) -> None:
    print(msg, flush=True)


class Build:
    def __init__(self, build: Path) -> None:
        self.build = build
        self.dl = build / "dl"
        self.stage = build / "stage"

    def download(self, pattern: str) -> Path:
        found = sorted(self.dl.glob(pattern))
        if not found:
            raise SystemExit(f"missing download: {pattern}")
        return found[-1]

    def runtime(self, name: str, make) -> None:
        """Stage one runtime folder unless a complete copy is already there."""
        folder = self.stage / name
        if (folder / ".complete").exists():
            log(f"{name}: reused")
            return
        shutil.rmtree(folder, ignore_errors=True)
        log(f"{name}: staging")
        make(folder)
        (folder / ".complete").write_text("ok", encoding="ascii")

    # runtimes -------------------------------------------------------------------------

    def python(self, folder: Path) -> None:
        with zipfile.ZipFile(self.download("python-3.12*-embed-amd64.zip")) as z:
            z.extractall(folder)
        pth = next(folder.glob("python3*._pth"))
        pth.write_text(f"{pth.stem}.zip\n.\nLib\\site-packages\n..\\app\\src\n..\\launcher\nimport site\n",
                       encoding="ascii")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "--no-index", "--find-links", str(self.build / "wheels"),
             "--target", str(folder / "Lib" / "site-packages"), "--platform", "win_amd64",
             "--python-version", "3.12", "--implementation", "cp", "--only-binary=:all:", *PACKAGES],
            check=True,
        )

    def pgsql(self, folder: Path) -> None:
        # server binaries only: no pgAdmin, StackBuilder, docs, headers or debug symbols
        with zipfile.ZipFile(self.download("postgresql-16*-windows-x64-binaries.zip")) as z:
            keep = [n for n in z.namelist() if n.startswith("pgsql/") and n.split("/")[1] in {"bin", "lib", "share"}]
            z.extractall(self.stage, members=keep)
            for name in z.namelist():
                if name.count("/") == 1 and name.split("/")[1].lower().startswith(("license", "copyright")):
                    (folder / "LICENSE.txt").write_bytes(z.read(name))
        for pattern in ("*.lib", "*.pdb"):
            for f in (folder / "lib").glob(pattern):
                f.unlink()
        for f in (folder / "bin").glob("*.pdb"):
            f.unlink()
        # PostgreSQL needs the Visual C++ runtime; the same DLLs ship with Python
        for dll in (self.stage / "python").glob("vcruntime140*.dll"):
            if not (folder / "bin" / dll.name).exists():
                shutil.copy2(dll, folder / "bin" / dll.name)

    def node(self, folder: Path) -> None:
        folder.mkdir(parents=True)
        with zipfile.ZipFile(self.download("node-v22*-win-x64.zip")) as z:
            for name in z.namelist():
                if name.count("/") == 1 and Path(name).name in {"node.exe", "LICENSE"}:
                    (folder / Path(name).name).write_bytes(z.read(name))

    # from this repository ---------------------------------------------------------------

    def ours(self) -> None:
        stage = self.stage
        for name in ("app", "web", "launcher", "docs", "samples", "licenses", "README-FIRST.txt"):
            path = stage / name
            if path.is_dir():
                shutil.rmtree(path)
            elif path.exists():
                path.unlink()

        log("app")
        shutil.copytree(REPO / "src", stage / "app" / "src", ignore=IGNORE)
        shutil.copytree(REPO / "migrations", stage / "app" / "migrations", ignore=IGNORE)
        shutil.copy2(REPO / "alembic.ini", stage / "app" / "alembic.ini")

        log("web")
        web = REPO / "web"
        standalone = web / ".next" / "standalone"
        if not standalone.exists():
            raise SystemExit("web/.next/standalone missing: run `npm run build` in web/ with NEXT_PUBLIC_EDITION=doc-control")
        shutil.copytree(standalone, stage / "web", ignore=shutil.ignore_patterns(".env*"))
        servers = [p for p in (stage / "web").rglob("server.js") if "node_modules" not in p.parts]
        server = min(servers, key=lambda p: len(p.parts))
        shutil.copytree(web / ".next" / "static", server.parent / ".next" / "static")
        shutil.copytree(web / "public", server.parent / "public")

        log("launcher")
        (stage / "launcher").mkdir()
        shutil.copy2(HERE / "launcher.py", stage / "launcher" / "launcher.py")
        shutil.copy2(HERE / "evaluation.py", stage / "launcher" / "evaluation.py")
        samples = self.build / "samples"
        if not (samples / "qms-import-manifest.csv").exists():
            raise SystemExit(f"example documents missing: {samples} needs qms-import-manifest.csv and documents/")
        shutil.copytree(samples, stage / "samples")
        shutil.copy2(HERE.parent / "validation" / "run_validation.py", stage / "launcher" / "run_validation.py")
        subprocess.run([sys.executable, str(HERE / "make_icon.py"), str(stage / "launcher" / "krov-doccontrol.ico")],
                       check=True)
        (stage / "docs").mkdir()
        for extra in (self.build / "docs").glob("*"):
            shutil.copy2(extra, stage / "docs" / extra.name)
        shutil.copy2(HERE / "README-FIRST.txt", stage / "README-FIRST.txt")

        licenses = stage / "licenses"
        licenses.mkdir()
        shutil.copy2(stage / "python" / "LICENSE.txt", licenses / "Python-LICENSE.txt")
        shutil.copy2(stage / "node" / "LICENSE", licenses / "Node.js-LICENSE.txt")
        pg = stage / "pgsql" / "LICENSE.txt"
        if pg.exists():
            shutil.copy2(pg, licenses / "PostgreSQL-LICENSE.txt")
        else:
            (licenses / "PostgreSQL-LICENSE.txt").write_text(
                "PostgreSQL is released under the PostgreSQL License: https://www.postgresql.org/about/licence/\n",
                encoding="utf-8")

    def installer(self, version: str) -> None:
        size = sum(f.stat().st_size for f in self.stage.rglob("*") if f.is_file())
        log(f"staged {size / 1e6:.0f} MB")
        out = self.build / "out"
        out.mkdir(exist_ok=True)
        subprocess.run([str(self.build / "innosetup" / "ISCC.exe"), "/Q", f"/DStage={self.stage}",
                        f"/DAppVersion={version}", f"/DOutputDir={out}", str(HERE / "installer.iss")], check=True)
        for exe in out.glob("*.exe"):
            log(f"{exe}  {exe.stat().st_size / 1e6:.0f} MB")


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    b = Build(Path(args[0]).resolve())
    if "--clean" in sys.argv:
        shutil.rmtree(b.stage, ignore_errors=True)
    b.stage.mkdir(parents=True, exist_ok=True)
    b.runtime("python", b.python)
    b.runtime("pgsql", b.pgsql)
    b.runtime("node", b.node)
    if "--runtimes-only" in sys.argv:
        return
    b.ours()
    b.installer(args[1])


if __name__ == "__main__":
    main()
