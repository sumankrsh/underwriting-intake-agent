"""Record real CLI output into docs/demo.svg.

Run from the project root:  python scripts/make_demo.py

It runs the intake on the synthetic submission packs, shows an underwriter being
refused for lack of authority, a senior underwriter approving, and the audit log
check, then saves what the terminal showed.
"""

from __future__ import annotations

import io
import os
import shlex
import shutil
from pathlib import Path

from rich.console import Console
from typer.testing import CliRunner

from underwriting_intake import cli

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = [
    "uw-intake run examples/submissions --checklist examples/checklist.yaml",
    'uw-intake approve SUB-1002 --by "Dana Whitfield" --note "Loss closed, survey booked"',
    'uw-intake approve SUB-1002 --by "Marcus Oyelaran" --note "Loss closed, survey booked"',
    "uw-intake verify",
]


def run(console: Console, command: str) -> None:
    console.print(f"[bold green]$[/bold green] [bold]{command}[/bold]")
    result = CliRunner().invoke(cli.app, shlex.split(command)[1:])
    if result.exception and not isinstance(result.exception, SystemExit):
        raise result.exception
    console.print()


def main() -> None:
    console = Console(record=True, width=112, file=io.StringIO(), force_terminal=True, highlight=False)
    cli.console = console
    os.chdir(ROOT)
    queue = ROOT / ".uw-intake"
    shutil.rmtree(queue, ignore_errors=True)
    try:
        for command in COMMANDS:
            run(console, command)
    finally:
        shutil.rmtree(queue, ignore_errors=True)
    (ROOT / "docs").mkdir(exist_ok=True)
    console.save_svg(str(ROOT / "docs" / "demo.svg"), title="underwriting-intake-agent")
    print("wrote docs/demo.svg")


if __name__ == "__main__":
    main()
