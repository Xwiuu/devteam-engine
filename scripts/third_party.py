#!/usr/bin/env python3
"""Prints the licence texts of what is linked into dte-tui: they ask to travel with the binary. Cargo knows the crates; the Rust
standard library, musl and LLVM's libunwind come with the toolchain."""
import html, json, re, subprocess, sys
from pathlib import Path

RUST = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "rust")
TARGET = "x86_64-unknown-linux-musl"
meta = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", TARGET],
                                 cwd=RUST, capture_output=True, text=True, check=True).stdout)
tree = subprocess.run(["cargo", "tree", "--locked", "-p", "dte-tui", "-e", "normal", "--target", TARGET, "--prefix", "none", "-f", "{p}"],
                      cwd=RUST, capture_output=True, text=True, check=True).stdout
linked = {tuple(line.split()[:2]) for line in tree.splitlines() if line.strip()}
print("dte-tui is linked with these packages, each under its own licence.")
missing = []
for p in sorted(meta["packages"], key=lambda p: (p["name"], p["version"])):
    if p["source"] is None or (p["name"], f"v{p['version']}") not in linked:
        continue
    here = Path(p["manifest_path"]).parent
    texts = sorted(f for f in here.iterdir() if f.is_file() and f.name.upper().startswith(("LICENSE", "LICENCE", "COPYING", "NOTICE", "UNLICENSE")))
    print(f"\n{'=' * 100}\n{p['name']} {p['version']}  {p['license']}  {p.get('repository') or ''}")
    if not texts:
        missing.append(p["name"])
        print(f"(the package ships no licence file; authors: {', '.join(p['authors']) or 'not stated'})")
    for f in texts:
        print(f"\n--- {f.name}\n{f.read_text(errors='replace').strip()}")
sysroot = Path(subprocess.run(["rustc", "--print", "sysroot"], cwd=RUST, capture_output=True, text=True, check=True).stdout.strip())
page = (sysroot / "share/doc/rust/COPYRIGHT-library.html").read_text()        # of the very toolchain that builds; absent: stop
notes = Path(__file__).resolve().parent / "notices"
for name, text in (("Rust standard library", re.sub(r"\n\s*\n+", "\n\n", html.unescape(re.sub(r"<style.*?</style>|<[^>]+>", "", page, flags=re.S)))),
                   ("musl 1.2.5  MIT  https://musl.libc.org", (notes / "musl.txt").read_text()),
                   ("LLVM libunwind  Apache-2.0 WITH LLVM-exception  https://llvm.org", (notes / "llvm-libunwind.txt").read_text())):
    print(f"\n{'=' * 100}\n{name}\n\n{text.strip()}")
if missing:
    print("no licence file in: " + ", ".join(missing), file=sys.stderr)
