"""Fail if the current tracked files contain internal machine paths.

Git history is not scanned, so earlier commits remain unchanged.
"""
import os
from pathlib import Path
import subprocess
import sys


def main() -> int:
    patterns = [
        ("/" + "cursor/" + "stores").encode(),
        ("/" + "home/" + "box").encode(),
        ("/" + "workspace/").encode(),
    ]
    tracked = subprocess.check_output(["git", "ls-files", "-z"]).split(b"\0")
    failed = False
    for raw in tracked:
        if not raw:
            continue
        path = Path(os.fsdecode(raw))
        content = os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()
        for pattern in patterns:
            if pattern in content or pattern in raw:
                print(f"{os.fsdecode(raw)}: contains an internal path", file=sys.stderr)
                failed = True
    if failed:
        return 1
    print("No internal paths found in tracked files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
