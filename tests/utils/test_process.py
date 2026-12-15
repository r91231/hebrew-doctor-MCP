"""Tests for utils/process.py: external programs run from a list of arguments, never through a shell."""

from __future__ import annotations

import subprocess
import sys
import time
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock

import anyio
import pytest
from pytest_mock import MockerFixture

from hebrew_doctor.models.errors import CommandError
from hebrew_doctor.utils.process import run_command


def run(args: object, timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    # args is an object: some tests pass a wrong type on purpose
    return anyio.run(partial(run_command, args, timeout=timeout))  # type: ignore[arg-type]


@pytest.mark.parametrize("args", ["git --version", b"git", [], ["git", 1]])
def test_anything_but_a_list_of_strings_is_refused(args: object) -> None:
    with pytest.raises(CommandError) as caught:
        run(args)
    assert caught.value.code == "invalid_command"


def test_a_missing_program(mocker: MockerFixture) -> None:
    which = mocker.patch("hebrew_doctor.utils.process.shutil.which", return_value=None)
    with pytest.raises(CommandError) as caught:
        run(["no-such-program"])
    assert caught.value.code == "command_not_found"
    assert "PATH" in caught.value.hint
    which.assert_called_once_with("no-such-program")


def test_the_program_is_started_without_a_shell(mocker: MockerFixture) -> None:
    mocker.patch("hebrew_doctor.utils.process.shutil.which", return_value="C:\\bin\\tool.exe")
    completed = mocker.MagicMock(returncode=0, stdout=b"ok", stderr=b"")
    run_process = mocker.patch("hebrew_doctor.utils.process.anyio.run_process", new=AsyncMock(return_value=completed))
    result = run(["tool", "a", "&& echo hacked"])
    run_process.assert_awaited_once()
    assert run_process.await_args is not None
    command = run_process.await_args.args[0]
    assert command == ["C:\\bin\\tool.exe", "a", "&& echo hacked"]  # a list: no shell can read '&&'
    assert "shell" not in run_process.await_args.kwargs
    assert result.stdout == "ok"


def test_a_failing_program(mocker: MockerFixture) -> None:
    mocker.patch("hebrew_doctor.utils.process.shutil.which", return_value="tool")
    completed = mocker.MagicMock(returncode=3, stdout=b"", stderr="שגיאה".encode())
    mocker.patch("hebrew_doctor.utils.process.anyio.run_process", new=AsyncMock(return_value=completed))
    with pytest.raises(CommandError, match="exit code 3: שגיאה") as caught:
        run(["tool"])
    assert caught.value.code == "command_failed"


def test_real_program_with_hebrew_output_and_shell_characters() -> None:
    code = "import sys; sys.stdout.buffer.write(('|'.join(sys.argv[1:]) + '|שלום').encode('utf-8'))"
    result = run([sys.executable, "-c", code, "a && echo hacked", "b | c"])
    assert result.stdout == "a && echo hacked|b | c|שלום"


def test_a_slow_program_is_stopped(tmp_path: Path) -> None:
    marker = tmp_path / "still-running.txt"
    code = f"import time; time.sleep(3); open(r'{marker}', 'w').write('x')"
    started = time.monotonic()
    with pytest.raises(CommandError) as caught:
        run([sys.executable, "-c", code], timeout=0.5)
    assert caught.value.code == "command_timeout"
    assert time.monotonic() - started < 2.5
    time.sleep(3)
    assert not marker.exists()  # the process was really stopped, not left running
