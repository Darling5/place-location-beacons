"""Build the isolated, import-free Rust geometry module with stable rustc."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUTPUT = HERE.parent / "scripts" / "scope_kernel.wasm"


def main():
    compiler = shutil.which(os.environ.get("RUSTC") or "rustc")
    if not compiler:
        raise SystemExit(
            "Missing rustc. Install the wasm32-unknown-unknown target or set RUSTC."
        )
    with tempfile.TemporaryDirectory(dir=OUTPUT.parent) as tmp:
        wasm = Path(tmp) / OUTPUT.name
        subprocess.run(
            [
                str(Path(compiler).absolute()),
                "--edition=2021",
                "--crate-type=cdylib",
                "--target=wasm32-unknown-unknown",
                "-C",
                "panic=abort",
                "-C",
                "opt-level=3",
                "-C",
                "strip=symbols",
                "-C",
                "link-arg=--max-memory=4194304",
                "-o",
                str(wasm),
                str(HERE / "scope.rs"),
            ],
            check=True,
        )
        wasm.replace(OUTPUT)
    print(f"Generated {OUTPUT.name} ({OUTPUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
