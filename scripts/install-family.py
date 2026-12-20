#!/usr/bin/env python3
"""Install the Mailbox Runners family into a target repository.

Copies the runner family (act, git, and verification runners, the
shared core, and the platform adapter) into <repo>/scripts/, and
with --with-app also the app runner files for a repository with a
user interface, and
adds the mailbox folder to the repository .gitignore. The
installer refuses to overwrite any existing runner file: an
installed family is the owner's copy, adapted to the repository,
and an upgrade is a deliberate act, never a silent overwrite.

Usage:
  python3 scripts/install-family.py /path/to/your-repo

After installing, adapt the CONFIG block in
<repo>/scripts/ver-runner.py to your stack, then start the
activation runner by hand from the repository root:

  python3 scripts/act-runner.py

Git write verbs are disabled by default in the installed
git-runner.py. Enabling them is the owner's decision, made by
editing ENABLE_WRITE_VERBS in that file.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

FAMILY_FILES = (
    "act-runner.py",
    "git-runner.py",
    "ver-runner.py",
    "runner_core.py",
    "platform_adapter.py",
)
APP_FILES = (
    "app-runner.py",
    "click-battery.mjs",
    "click-inventory.example.json",
)
MAILBOX_GITIGNORE_LINE = "dev/agent-runner/"


def install(target: Path, source: Path,
            with_app: bool = False) -> list[Path]:
    """Copy the family into target/scripts. Returns copied paths.

    Raises ValueError, copying nothing, when the target is not a
    directory, a source file is missing, or any destination file
    already exists.
    """
    if not target.is_dir():
        raise ValueError(f"target repository not found: {target}")
    names = FAMILY_FILES + (APP_FILES if with_app else ())
    missing = [name for name in names
               if not (source / name).is_file()]
    if missing:
        raise ValueError(f"family source incomplete, missing: "
                         f"{missing} in {source}")
    scripts_dir = target / "scripts"
    existing = [name for name in names
                if (scripts_dir / name).exists()]
    if existing:
        raise ValueError(
            f"refusing to overwrite existing runner files in "
            f"{scripts_dir}: {existing}. Remove or rename them "
            f"first if you really mean to reinstall.")
    scripts_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for name in names:
        destination = scripts_dir / name
        shutil.copyfile(source / name, destination)
        copied.append(destination)
    gitignore = target / ".gitignore"
    lines = []
    if gitignore.exists():
        lines = gitignore.read_text(encoding="utf-8").splitlines()
    if MAILBOX_GITIGNORE_LINE not in lines:
        with gitignore.open("a", encoding="utf-8") as handle:
            if lines and lines[-1].strip():
                handle.write("\n")
            handle.write(MAILBOX_GITIGNORE_LINE + "\n")
    return copied


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Install the Mailbox Runners family into a "
                    "repository.")
    parser.add_argument("target", help="target repository root")
    parser.add_argument(
        "--with-app", action="store_true",
        help="also copy the app runner files (user interface "
             "repositories; see docs/app-runner.md)")
    parser.add_argument(
        "--source",
        default=str(Path(__file__).resolve().parent.parent
                    / "family"),
        help="family source folder, default ../family beside "
             "this script")
    args = parser.parse_args(argv)
    target = Path(args.target).expanduser().resolve()
    source = Path(args.source).expanduser().resolve()
    try:
        copied = install(target, source, with_app=args.with_app)
    except ValueError as exc:
        print(f"install refused: {exc}", file=sys.stderr)
        return 1
    for path in copied:
        print(f"installed {path}")
    print(f"mailbox folder {MAILBOX_GITIGNORE_LINE} is in "
          f"{target / '.gitignore'}")
    print()
    print("Next steps:")
    print(f"1. Adapt the CONFIG block in "
          f"{target / 'scripts' / 'ver-runner.py'} to your stack.")
    print(f"2. Start the activation runner from the repository "
          f"root: python3 scripts/act-runner.py")
    print("3. Smoke-test with a read-only git-status job in the "
          "git mailbox, then one verification verb. Git write "
          "verbs stay disabled until you enable them in "
          "git-runner.py.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
