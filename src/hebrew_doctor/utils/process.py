"""The only way the server runs an external program: a list of arguments, never a shell.

    result = await run_command(["git", "--version"])

A value from the user (a path, a name) is always one item of the list, never pasted into
a command string, so characters like '&&', '|' or '"' reach the program as plain text.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Sequence
from typing import Final

import anyio

from ..config import get_settings
from ..models.errors import CommandError

_STDERR_LIMIT: Final = 500


async def run_command(
    args: Sequence[str], *, timeout: float | None = None, input: str | None = None
) -> subprocess.CompletedProcess[str]:
    """Run a program and wait for it, without a shell. Raises CommandError with a code and a hint."""
    if isinstance(args, str | bytes) or not args or not all(isinstance(a, str) for a in args):
        raise CommandError("A command must be a non-empty list of strings.", code="invalid_command")
    exe = shutil.which(args[0])  # the program's full path: never looked up by a shell
    if exe is None:
        raise CommandError(f"The program '{args[0]}' was not found.", code="command_not_found")
    limit = get_settings().command_timeout if timeout is None else timeout
    command = [exe, *args[1:]]
    try:
        with anyio.fail_after(limit):
            # anyio.run_process never uses a shell for a list; on cancel or timeout it
            # terminates the process, then kills it if it does not stop.
            result = await anyio.run_process(command, input=input.encode("utf-8") if input is not None else None, check=False)
    except TimeoutError:
        raise CommandError(f"'{args[0]}' did not finish within {limit:g} seconds and was stopped.", code="command_timeout") from None
    stdout = result.stdout.decode("utf-8", errors="replace")
    stderr = result.stderr.decode("utf-8", errors="replace")
    if result.returncode != 0:
        raise CommandError(
            f"'{args[0]}' failed with exit code {result.returncode}: {stderr.strip()[:_STDERR_LIMIT]}",
            code="command_failed",
        )
    return subprocess.CompletedProcess(command, result.returncode, stdout, stderr)
