# Hebrew Doctor MCP: improvement plan

Part 1: split src into layers (models / logic / utils / tools / entry point). Parts 2–14: responses, validation, errors, security, configuration, timeouts, tests, packaging, documentation, types and async.

## Context
All the code now sits flat in `src/hebrew_doctor/`. `server.py` (about 490 lines) mixes the server setup with 11 tools, and the data classes are scattered among the logic files. The goal is clear layers, each depending only on the layers below it:

entry point (`main.py`) → `tools/` → `logic/` → `models/`

The earlier partial move (`core/hebrew.py`, `infrastructure/safety.py`) is dropped. Those two files go into `logic/`, and the `core/` and `infrastructure/` folders are deleted.

## Target structure
```
src/hebrew_doctor/
  __init__.py          __version__ (unchanged)
  main.py              ENTRY POINT: imports tools (registers them), main() -> server.run()
  server.py            server = MCPServer(...), INSTRUCTIONS, READ_ONLY (no tools here)
  models/              plain data classes and errors, no logic, no I/O
    __init__.py
    errors.py          SafetyError, JournalError, ClipboardError, ExtractError
    results.py         Diagnosis (encoding), LayoutResult, ReverseResult
    filenames.py       Suggestion, Rename, RenamePlan, ZipEntry, ZipListing, ExtractPlan
  logic/               the repair logic (moved as-is, only imports change)
    __init__.py
    hebrew.py encoding.py layout.py reverse.py filenames.py
    journal.py safety.py clipboard.py
  tools/               MCP tools: thin wrappers, no repair logic
    __init__.py        imports every tool module so all tools get registered
    common.py          friendly, MAX_ITEMS, _limit, _text_files, _input_text, _folder,
                       _renames_preview, _apply, PathArg, DryRunArg, FRIENDLY_ERRORS
    scan.py            scan_folder
    encoding.py        fix_encoding
    text.py            fix_layout, fix_reversed
    filenames.py       fix_filenames, restore_names_from_zip, extract_zip_hebrew, rename_path
    history.py         list_operations, undo
```
Notes:
- `Operation` stays in `logic/journal.py`: it has behavior (`apply_content_change`), so it is not a plain model. `_Match` stays private in `logic/filenames.py`.
- Each error class moves to `models/errors.py`, and its old module re-imports it (`from ..models.errors import SafetyError`), so `logic.safety.SafetyError` and the rest keep working.
- The logic modules import their data classes from `models` (for example `from ..models.filenames import Rename, RenamePlan`).

## Clear separation: tool definitions / business logic / utilities
The structure above, refined so that every file has one role and it is clear where each piece of code belongs:

| layer | role | allowed in it | not allowed in it |
|---|---|---|---|
| `tools/` | **tool definitions**: what Claude sees | the `@server.tool` decorator, signature, description, building the input model, one call into `logic`, building `ToolResponse` | loops over files, disk access, decisions about Hebrew, journal |
| `logic/` | **business logic**: how Hebrew is fixed | detection, conversion, planning renames, matching to a ZIP, journal and undo, the allowed-folders policy | MCP, `ToolResponse`, pydantic input models, knowing about clipboards or processes |
| `utils/` | **general utilities**: not specific to Hebrew or MCP | paths, atomic writing, retries, deadline, threads, processes, clipboard, truncating output | importing from `logic/` or `tools/` |
| `models/` | **data**: shared by all | dataclasses, TypedDict, pydantic, errors | logic or I/O |

**Allowed direction of imports:**
- `main` → `tools`
- `tools` → `logic`, `utils`, `models`
- `logic` → `utils`, `models`
- `utils` → `models` (only `models.errors`)
- `models` → nothing

**The final structure:**
```
src/hebrew_doctor/
  main.py, server.py, config.py
  tools/                    TOOL DEFINITIONS (one file per group of tools)
    _framework.py           respond, ok, fail, error mapping (Parts 2, 4)
    _presenters.py          turning a logic result into data (preview of renames, changes)
    scan.py encoding.py text.py filenames.py history.py
  logic/                    BUSINESS LOGIC
    hebrew.py               letters, final forms, Hebrew ratio
    encoding.py             detecting the encoding and converting (+ plan/apply_encoding_fixes)
    layout.py reverse.py    keyboard layout, reversed text
    scan.py                 scanning a folder for all the problem types (moves out of the tool)
    filenames.py            suggesting names, plan_renames, apply_renames
    zip_names.py            read_zip_names, matching to a ZIP, find_source_zip, extracting
                            (split out of filenames.py, about 550 lines → two files of about 270)
    journal.py              Operation, commit, list, undo
    safety.py               resolve_allowed (allowed-folders policy)
  utils/                    GENERAL UTILITIES
    paths.py                is_within, unique_path, windows_safe, iter_files(folder, recursive, extensions)
    fs.py                   atomic_write, safe_rename (moves out of journal.py)
    retry.py                with_retry(action, delays) (out of journal._with_retry)
    deadline.py             Deadline, checkpoint (Part 7)
    concurrency.py          to_thread, exclusive_write (Part 14)
    process.py              run_command (Part 5)
    clipboard.py            read/write (pyperclip adapter)
    output.py               clip_text, enforce_size (Part 8)
  models/
    errors.py response.py inputs.py outputs.py results.py filenames.py
```

**What moves where (from today's code):**
- `server._text_files` → `utils/paths.iter_files`
- `server._apply` → `logic/filenames.apply_renames_with_journal`
- the scan loops of `scan_folder` and `fix_encoding` → `logic/scan.py` and `logic/encoding.py`
- `server._renames_preview` → `tools/_presenters.py`
- `filenames.is_within` (imported from safety) → `utils/paths.py`
- `filenames.windows_safe`, `unique_path` → `utils/paths.py` (they are general Windows rules, not Hebrew ones)
- from `journal.py`: retry → `utils/retry.py`, atomic writing → `utils/fs.py`. Journal logic stays.
- `clipboard.py` → `utils/clipboard.py` (an adapter for an external library, not business logic)
- Names in the other parts are updated to this table: `tools/common.py` → `tools/_framework.py`, `logic/deadline.py` → `utils/deadline.py`, `logic/process.py` → `utils/process.py`, `tools/concurrency.py` → `utils/concurrency.py`, `tools/output.py` → `utils/output.py`.

**What a tool looks like after the separation** (about 10 lines, no logic):
```python
@server.tool(annotations=READ_ONLY)
@respond
async def scan_folder(path: str, recursive: bool = True) -> ToolResponse[ScanFolderData]:
    """Check a folder for Hebrew problems without changing anything. ..."""
    args = ScanFolderInput(path=path, recursive=recursive)
    folder = await to_thread(resolve_allowed, args.path, kind="folder")
    report = await to_thread(scan.scan_folder, folder, args.recursive)
    return ok(present_scan(report), message=f"{report.problem_count} problems found.")
```

**Enforcement, `tests/test_layers.py`:** goes over the imports of every file with `ast` and fails if:
- the direction of imports is broken (for example `logic` imports from `tools`, or `utils` from `logic`)
- `tools/` imports `os`, `shutil`, `zipfile`, `pyperclip`, `subprocess` or `open` directly
- `logic/` imports `mcp` or `pydantic` input/response models
- a `tools/*.py` file contains a `for` / `while` loop over files (a sign that logic leaked into the tool)

## Steps
1. Use `git mv` to move the files to their new places (table above), including the two partial-move files from `core/` and `infrastructure/`. Remove the empty folders and the stale `__pycache__`.
2. Create `models/`, and cut the dataclasses and errors out of the logic files.
3. Create `utils/`, and move the general helpers into it (table above).
4. Split `filenames.py` into `logic/filenames.py` and `logic/zip_names.py`. Move the loops out of `server.py` into `logic/scan.py` and `logic/encoding.py`.
5. Split `server.py`:
   - the server object and INSTRUCTIONS stay in `server.py`
   - `_framework.py` and `_presenters.py` go to `tools/`
   - every tool goes to its `tools/*.py`
   - `tools/__init__.py`: `from . import scan, encoding, text, filenames, history`
   - `main.py`: `from .server import server`, `from . import tools  # registers the tools`, then `def main(): server.run()`
6. `pyproject.toml`: `hebrew-doctor = "hebrew_doctor.main:main"`.
7. Tests:
   - arrange them by layer: `tests/logic/`, `tests/utils/`, `tests/tools/` (unit with mocks, Part 9), `tests/integration/` (through `call()`)
   - update the imports (`hebrew_doctor.logic.X`, `hebrew_doctor.utils.X`), including `scripts/make_playground.py`
8. README.md: the code tree and the layer table above.

## Part 2: one structured response for every tool
Today each tool returns its own dict shape. Errors are raised as `ToolError`, so the client gets only bare error text. From now on every tool returns the same envelope, for errors too.

**`models/response.py`** (pydantic, so MCP publishes one output schema for every tool):
```python
Status = Literal["success", "preview", "no_changes", "partial", "error"]

class ErrorInfo(BaseModel):
    code: str          # a fixed code from the table in Part 4
    message: str       # what went wrong, written for the user
    hint: str          # what to do now to recover (always filled in)
    details: list[dict[str, str]] | None = None   # only for invalid_input: {field, message}

class ToolResponse(BaseModel):
    success: bool
    status: Status
    message: str                     # one short sentence: what happened
    data: dict[str, Any] | None = None
    error: ErrorInfo | None = None
```
Example:
`{"success": true, "status": "preview", "message": "3 files would be converted to UTF-8.", "data": {"to_fix": {...}, "left_alone": {...}}, "error": null}`

**Status rules (the same in every tool):**
- `preview`: dry_run=true and something would change
- `no_changes`: nothing to fix (dry run or real)
- `success`: everything was changed; `data.op_id` is set
- `partial`: some items changed and some failed (`success: true`; failures in `data.failed`)
- `error`: `success: false`, `data: null`, `error` set

**In `tools/common.py`:**
- `ok(data, message, status="success")` and `fail(code, message)` build the `ToolResponse`.
- `friendly` becomes `respond`. It returns `fail(...)` instead of raising `ToolError`. The mapping from exception to `code` and `hint` is detailed in Part 4.
- Internal `raise ToolError(...)` (wrong-input checks in `_input_text`, `_folder`, `rename_path`, `fix_reversed`) becomes `raise ValueError(...)`, so those come out as `invalid_input`.
- `_apply` returns `ok(...)` with `success` or `partial` according to `failed`.
- Every tool is annotated `-> ToolResponse` and builds its answer with `ok(...)`. The existing fields (`to_fix`, `renames`, `op_id`, ...) move under `data` unchanged, and `dry_run` is dropped because `status` now says it.
- `INSTRUCTIONS` in `server.py`: one line explaining the format (check `success`, read `status`, the fields are in `data`).

**Tests (`tests/test_server.py`):**
- `call()` returns the whole envelope; add `data = call_ok(...)`, which asserts `success` and returns `data`.
- The 4 `pytest.raises(ToolError, ...)` checks become `res["success"] is False` plus the `error.code` and the message text.
- New test: every tool's answer (success, preview and error) has exactly the keys `success, status, message, data, error`.

## Part 3: input validation with pydantic
Today the inputs are checked by hand inside the tools (`raise ToolError(...)`), and some are not checked at all (`direction` accepts any string, and `limit` can be negative). From now on every tool validates its input through a pydantic model, and a validation error returns as an `error` envelope (Part 2).

**Why validate inside the tool, and not only through the signature:** if MCPServer rejects an argument before the function runs, the client gets a protocol error, not our envelope. So the tool's signature stays flat, with simple types (str/bool/int) and descriptions, so Claude sees the same arguments as now. The first line of each tool builds the input model, and a `ValidationError` is caught by `respond`.

**`models/inputs.py`**: shared types:
```python
AbsolutePath = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1),
                         AfterValidator(must_be_absolute)]        # also strips surrounding '"'
FileName     = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
                         AfterValidator(no_folders_no_dots)]      # no / or \, not '.' or '..'
OpId         = Annotated[str, StringConstraints(pattern=r"^\d{8}-\d{6}-[0-9a-f]{4}$")]   # as in journal.start_operation
Direction    = Literal["auto", "to_hebrew", "to_english"]
```
One model per tool (`model_config = ConfigDict(extra="forbid")`):
- `ScanFolderInput(path, recursive)`, `FixEncodingInput`, `FixFilenamesInput(path, recursive, dry_run)`
- `FixLayoutInput(text, use_clipboard, direction: Direction, write_clipboard)`, with a `model_validator`: exactly one of text / use_clipboard (replaces the check in `_input_text`)
- `FixReversedInput(text, path, use_clipboard, force, write_clipboard, dry_run)`, with a `model_validator`: exactly one of text / path / use_clipboard
- `RestoreNamesInput(folder, zip_path: AbsolutePath | None, dry_run)`, `ExtractZipInput(zip_path, dest, dry_run)`
- `RenamePathInput(path, new_name: FileName, dry_run)` (replaces the manual '/' check)
- `ListOperationsInput(limit: int = Field(20, ge=1, le=200))`, `UndoInput(op_id: OpId)`

**What does NOT move to pydantic:** the "is the path inside the allowed folders" check stays in `logic/safety.resolve_allowed`. It is a security check, it depends on the environment and the disk (resolve, symlinks), and it stays in one place.

**In `tools/common.py`:** `respond` catches `pydantic.ValidationError` and returns `fail("invalid_input", ...)` with a short message per field (`"direction: must be one of auto, to_hebrew, to_english"`), and the error details go to `error.details: list[{field, message}]` (a new optional field in `ErrorInfo`).

**Tests:**
- `tests/test_inputs.py` (new) tests the models directly: relative path, empty path, new_name with `..` or `/`, wrong direction, limit=0, bad op_id, text together with path, nothing given.
- In `test_server.py`, one test per type of error through `call()` checks that `error.code == "invalid_input"` and `details` names the field.

## Part 4: structured errors with code, message and hint
Every error that a tool returns is an `ErrorInfo` with `code`, `message` and `hint`. The `hint` is an action Claude can take right away to recover (which tool to call, what to ask the user).

**`models/errors.py`**: one base class carries the code and the hint:
```python
class HebrewDoctorError(Exception):
    code = "internal_error"
    hint = "Unexpected error. Try again; if it repeats, tell the user which tool and input failed."
    def __init__(self, message: str, *, code: str | None = None, hint: str | None = None): ...
```
`SafetyError`, `JournalError`, `ClipboardError` and `ExtractError` inherit from it, each with its own default `code` and `hint`. A raise site that knows more passes a specific `code` or `hint`, for example `SafetyError(msg, code="outside_allowed", hint=f"Use a path inside: {allowed}")`.

**Code table:**

| code | when | hint |
|---|---|---|
| `invalid_input` | pydantic failed (Part 3) | Fix the fields listed in details and call again. |
| `not_configured` | HEBREW_DOCTOR_ALLOWED_DIRS is empty | Ask the user to set HEBREW_DOCTOR_ALLOWED_DIRS in the MCP config and restart Claude. |
| `outside_allowed` | the path is outside the allowed folders | Use a path inside: {allowed folders}. Or ask the user to add the folder to HEBREW_DOCTOR_ALLOWED_DIRS. |
| `not_found` | the path does not exist | Check the spelling; call scan_folder on the parent folder to see what is there. |
| `not_a_folder` / `not_a_file` | wrong kind of path | Give a folder path / a file path. |
| `needs_encoding_fix` | fix_reversed on a non-UTF-8 file | Run fix_encoding on this file first, then call fix_reversed again. |
| `file_locked` | PermissionError / a file locked by another program | Ask the user to close the file (Excel, Word) and call again. |
| `file_error` | any other OSError | Check that the file exists and is not read-only, then call again. |
| `bad_zip` | BadZipFile | The ZIP is damaged or is not a ZIP. Ask the user for another copy. |
| `extract_failed` | the destination is not empty / the ZIP is too large | Choose a new or empty destination folder. |
| `clipboard_error` | the clipboard is not accessible | Pass the text in the `text` argument instead of use_clipboard. |
| `op_not_found` | undo with an unknown op_id | Call list_operations to get valid op_id values. |
| `already_undone` | undo twice | Nothing to do: this change was already undone. |
| `internal_error` | any other exception | Generic hint; the exception details are not exposed to the client (only written to stderr). |

**Changes in the logic:** replace the generic raises with the right code, without changing the messages:
- `safety.resolve_allowed`: `not_configured` / `outside_allowed` / `not_found`.
- `journal.undo`: `op_not_found` / `already_undone`.
- In the tools: `not_a_folder` (`_folder`), `not_a_file` and `needs_encoding_fix` (`fix_reversed`).

**`respond`** builds the `ErrorInfo` like this:
- `HebrewDoctorError` uses `exc.code` / `exc.hint`.
- `ValidationError` gives `invalid_input` plus `details`.
- `PermissionError` gives `file_locked`, any other `OSError` gives `file_error`, and `BadZipFile` gives `bad_zip`.
- Anything else gives `internal_error`.

**Tests:** for each code, one test through `call()` that triggers it and checks `code`, that `message` is not empty, and that `hint` is not empty and as expected (for example `outside_allowed` names the allowed folders; `op_not_found` mentions list_operations).

## Part 5: system commands only as a list of arguments, with shell=False
**Current state (checked):** there are no system calls in `src/`, `scripts/` or `tests/`: no `subprocess`, `os.system`, `os.popen`, `shell=` or `os.startfile`. The only external access is the clipboard through `pyperclip`. On Windows it works through ctypes without a process, and on Linux/macOS it runs `xclip`/`pbcopy` itself, as a list without a shell. So nothing is broken today. The point is a rule that keeps the code this way.

**`logic/process.py`** (new): the only way to run a command:
```python
def run_command(args: Sequence[str], *, timeout: float = 30, input: str | None = None) -> CompletedProcess[str]:
    """Runs a program with a list of arguments. Never through a shell."""
    if isinstance(args, str) or not args or not all(isinstance(a, str) for a in args):
        raise CommandError("args must be a non-empty list of strings", code="invalid_command")
    exe = shutil.which(args[0])            # full path to the program, not a lookup by the shell
    if exe is None:
        raise CommandError(f"'{args[0]}' was not found", code="command_not_found",
                           hint="Check that the program is installed and on PATH.")
    try:
        return subprocess.run([exe, *args[1:]], shell=False, check=True, capture_output=True,
                              text=True, encoding="utf-8", timeout=timeout, input=input)
    except subprocess.TimeoutExpired: raise CommandError(..., code="command_timeout", hint="Try again; the program did not answer in time.")
    except subprocess.CalledProcessError as e: raise CommandError(..., code="command_failed", hint=...)  # with e.stderr cut short
```
- `CommandError(HebrewDoctorError)` goes in `models/errors.py`. Its codes (`invalid_command`, `command_not_found`, `command_timeout`, `command_failed`) are added to the table in Part 4.
- A user-supplied path or value is only ever passed as a separate list item, never concatenated into a command string.

**A test that enforces the rule:** `tests/test_no_shell.py` goes over every `.py` file in `src/` with `ast` and fails if it finds:
- `shell=True`
- `os.system`, `os.popen` or `os.exec*`
- a call to `subprocess.*` outside `logic/process.py`
- `subprocess.run` with an argument that is a string or an f-string

**Tests for `run_command`:** string instead of a list → `invalid_command`; a program that does not exist → `command_not_found`; `[sys.executable, "-c", "print('שלום')"]` returns Hebrew correctly; an argument with `&& echo hacked` is passed to the program as plain text and does not run.

## Part 6: configuration in a .env file
**Current state:** the configuration is read from `os.environ` in two places: `HEBREW_DOCTOR_ALLOWED_DIRS` in `safety.py`, and `HEBREW_DOCTOR_DATA_DIR` in `journal.py`. The values sit in `.mcp.json` (local, in .gitignore), and the limits (`MAX_ITEMS`, `MAX_SIZE`, `MAX_EXTRACT`) are hard-coded constants. There are no real secrets (passwords or keys) today, but the folder paths are personal and should not reach git.

**Found along the way:** in `.mcp.json`, `--directory` points to `D:\יד\פרקטיקוד\HebrewDoctorMCP`, which is missing the `projects` folder. That is probably why the `hebrew-doctor` server fails to connect. Fix: move the paths to `.env`, and in `.mcp.json` correct `--directory` to the real path and keep `env` empty.

**Dependency:** `uv add pydantic-settings`.

**`src/hebrew_doctor/config.py`** (new): one place for all the settings:
```python
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"   # the project root, not cwd

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HEBREW_DOCTOR_", env_file=ENV_FILE,
                                      env_file_encoding="utf-8", extra="ignore")
    allowed_dirs: Annotated[list[Path], NoDecode] = []    # in .env: separated by ';'
    data_dir: Path | None = None                          # empty: %LOCALAPPDATA%\hebrew-doctor as now
    max_items: int = Field(50, ge=1, le=500)
    max_file_size_mb: int = Field(50, ge=1)
    max_extract_gb: int = Field(2, ge=1)
    command_timeout: float = Field(30, gt=0)              # for run_command (Part 5)

    @field_validator("allowed_dirs", mode="before")       # "a;b" -> [Path, Path], strip quotes, expanduser().resolve()
    ...

@lru_cache
def get_settings() -> Settings: return Settings()
```
- Precedence (pydantic-settings): a real environment variable (for example from `.mcp.json` or Claude Desktop) wins over `.env`, which wins over the defaults. So the existing configurations keep working unchanged.
- A future secret (an API key, for example) goes in a `SecretStr` field. It is never printed, never written to the journal and never returned in a response or an error (`repr` shows `**********`).
- An invalid value in `.env` (for example `MAX_ITEMS=abc`) stops the server at startup with a clear message that names the field, instead of failing in the middle of a tool.

**Who reads from it:**
- `logic/safety.allowed_dirs()` returns `get_settings().allowed_dirs`. The `not_configured` message and hint (Part 4) mention the `.env` file.
- `logic/journal.data_dir()` uses `get_settings().data_dir`.
- `MAX_ITEMS`, `MAX_SIZE`, `MAX_EXTRACT` and the `run_command` timeout read from the settings instead of the constants.
- `main.py` calls `get_settings()` once at startup, so an error appears right away.

**Files:**
- `.env.example` (in git): every variable with an explanation and an example value, and no real values.
- `.env` (local): the real values. Add `.env` to `.gitignore`, and keep `!.env.example`.
- README: a short "Configuration" section: copy `.env.example` to `.env` and fill it in.

**Tests:**
- `conftest.py`: the autouse fixture sets `config.ENV_FILE` to a path that does not exist (so tests never read the developer's real `.env`), keeps the `monkeypatch.setenv` lines it has now, and calls `get_settings.cache_clear()` before and after each test.
- `tests/test_config.py`:
  - reading from a temporary `.env` file with Hebrew paths and `;`
  - an environment variable wins over `.env`
  - an invalid value gives `ValidationError`
  - a `SecretStr` does not appear in `repr` or in an error response

## Part 7: timeout protection for long operations
**The problem:** some tools can run for a long time on a large folder or ZIP:
- `scan_folder`, `fix_encoding`, `fix_filenames` (a pass over the whole tree)
- `restore_names_from_zip` (CRC on every file, and `find_source_zip` over up to 200 ZIPs)
- `extract_zip_hebrew` (up to 2 GB)

Today there is no time limit at all, and a sync tool also blocks the server so it cannot answer anything else.

**Approach: a cooperative stop, not a kill.** Python cannot safely kill a thread, and stopping in the middle of writing a file would leave a broken file. So every long loop passes "checkpoints" between items. When the time is up, the operation stops cleanly at the next checkpoint, keeps what it finished, records it in the journal, and reports.

**`logic/deadline.py`** (new):
```python
class Deadline:            # start time + seconds; remaining(); expired
_current: ContextVar[Deadline | None]
_shutdown = threading.Event()          # set when the server shuts down

def checkpoint(stage: str = "") -> None:
    """Call between items in every long loop. No-op when there is no deadline."""
    d = _current.get()
    if _shutdown.is_set() or (d and d.expired):
        raise OperationTimeout(stage)   # HebrewDoctorError, code="timeout" or "shutting_down"
```
A ContextVar means the logic functions keep their signatures, with no `deadline` parameter threaded through every function.

**Where the checkpoints go:** between items only, never in the middle of a write.
- `tools`: the loops in scan_folder and fix_encoding.
- `logic/filenames`: `_walk`, `plan_renames`, `apply_renames` (between renames), `_match_dir`, `_crc32` (between 1 MB chunks, read-only), `find_source_zip` (between ZIPs).
- `extract_zip`: between files. If the time runs out in the middle of a file, the partial file is deleted, and only whole files remain.
- `logic/encoding`: no change. Every file is limited by `max_file_size_mb`, so the check between files is enough.
- **`undo` is exempt from the deadline:** a half-done undo is worse than a slow one, and every step in it is short.

**In `tools/common.py`:**
- `respond` sets a `Deadline` according to the tool:
  - `tool_timeout`, 120s by default
  - `extract_timeout`, 600s, for extract_zip_hebrew and restore_names_from_zip
  - both come from `.env` (Part 6): `HEBREW_DOCTOR_TOOL_TIMEOUT`, `HEBREW_DOCTOR_EXTRACT_TIMEOUT`
- The tool runs in a worker thread (`anyio.to_thread.run_sync`), so the server stays responsive while it works. The thread gets a copy of the context, and so the deadline.
- **Hard backstop:** if the thread has not returned within timeout + 30s (a single step is stuck, for example a disk that does not answer), `respond` returns a `timeout` error right away with the hint "The operation is still stopping; call list_operations in a minute." The thread will stop itself at the next checkpoint.

**Error report on a timeout** (in the Part 2 format; `data` holds the progress, the one case where `data` is set on an error):
```json
{"success": false, "status": "error",
 "message": "Stopped after 120 seconds: 37 of 120 files were converted.",
 "data": {"op_id": "20261215-101500-a1b2", "done": 37, "total": 120, "stopped_at": "D:\\...\\file38.csv", "partial_results": {...}},
 "error": {"code": "timeout", "message": "...",
           "hint": "The 37 files are saved (undo with op_id). Call again on the same folder to continue: files already fixed are skipped. Or work on a smaller folder / recursive=false."}}
```
- **Changing tools:** the existing `try/finally journal.commit(op)` already records exactly what was done, so `op_id` is valid and `undo` works. Each tool catches `OperationTimeout`, adds its progress (`done`, `total`, `stopped_at`) to the exception, and re-raises it to `respond`.
- **Read-only tools** (scan_folder): return what they found so far under `partial_results`, with the hint "Scan a smaller folder or set recursive=false."
- **Continuing is safe:** a second call on the same folder skips what was already fixed (fix_encoding checks every file again, and plan_renames skips names that are already fine).

**Graceful server shutdown:** `main.py` catches `KeyboardInterrupt` / `SIGTERM` / stdin closing, and sets `_shutdown`. Running tools stop at the next checkpoint with `code="shutting_down"`, the journal is committed, and then the process exits.

**Codes added to the table in Part 4:** `timeout` and `shutting_down`.

**Tests (`tests/test_timeout.py`):**
- fix_encoding on 20 files with timeout=0 (or a `checkpoint` that stops after 5) returns `code="timeout"`, `done=5`, and an `op_id` whose undo restores exactly those 5. A second call fixes the remaining 15.
- extract_zip stopped in the middle leaves no partial file.
- scan_folder returns `partial_results`.
- undo is not stopped even when the time is up.
- `_shutdown.set()` gives `shutting_down`.
- While a long tool runs, `list_operations` answers (the server is not blocked).

## Part 8: protection against oversized outputs
**Current state:** `_limit` cuts only lists (to `MAX_ITEMS=50`) and adds a free-text `note`. Nothing limits the size of strings or of the response as a whole:
- `fix_layout` / `fix_reversed` return the whole `text`. A copied PDF can be hundreds of KB.
- `before`/`after` lines in fix_reversed and the encoding `sample_*` can each be a very long line.
- `stderr` from `run_command` (Part 5) and long paths add up.

**Three layers of limits** (all in `.env`, Part 6):

| setting | default | what it limits |
|---|---|---|
| `HEBREW_DOCTOR_MAX_ITEMS` | 50 | items in each list (as now) |
| `HEBREW_DOCTOR_MAX_FIELD_CHARS` | 1000 | every single string (example lines, paths, error messages) |
| `HEBREW_DOCTOR_MAX_TEXT_CHARS` | 20000 | the main `text` field in fix_layout / fix_reversed |
| `HEBREW_DOCTOR_MAX_OUTPUT_BYTES` | 65536 | the whole response, as JSON in UTF-8 (Hebrew is 2 bytes per letter) |

**A truncation flag in the envelope** (added to `ToolResponse` from Part 2):
```python
class Truncation(BaseModel):
    fields: list[str]        # where it was cut, for example "data.changes.items[3].before", "data.text"
    original_bytes: int      # the size before cutting
    returned_bytes: int

class ToolResponse(BaseModel):
    ...
    truncated: bool = False             # always present: true if anything was cut
    truncation: Truncation | None = None
```
- `_limit` returns a fixed shape `{"total", "items", "truncated"}`, which replaces the free-text `note`.
- A cut string ends with a clear marker: `"…[cut 48213 chars]"`, so Claude never mistakes it for the full content.

**`tools/output.py`** (new): `enforce_size(response) -> ToolResponse`, called by `respond` on every response, success or error, as the last step:
1. Walk `data` and `error` recursively: cut every string over `max_field_chars`, except `data.text`, which is cut at `max_text_chars`, and record the path.
2. Measure `len(response.model_dump_json().encode("utf-8"))`. While it is over `max_output_bytes`, halve the largest list (and update its `truncated`). Never cut `success`, `status`, `op_id`, `error.code` or `error.hint`.
3. If it is still too big (one huge string), shorten that string to fit.
4. Fill in `truncated` / `truncation`, and add to `message`: `" (output was cut: …)"`.

**Hint for a cut text:**
- If `write_clipboard=true`: "The full text was put on the clipboard; only its start is shown here."
- Otherwise: "The text is too long to return. Call again with write_clipboard=true, or save it to a file and use path=."

**Important:** cutting happens only in the response to the client. The actual work (the files that were fixed, the clipboard, the journal) is never affected, and `total` always shows the real count.

**Tests (`tests/test_output.py`):**
- A 100-item list gives `items` 50, `total` 100, and `truncated: true`.
- fix_layout on 50K chars of text: `text` is cut with the marker, `truncation.fields == ["data.text"]`, and with write_clipboard=true the clipboard (fake) holds the full text.
- A response built to be 200 KB comes out ≤ `max_output_bytes`, and `op_id` / `error.hint` are kept.
- A small response has `truncated: false` and `truncation: null`.
- Hebrew is measured in bytes, not characters.

## Part 9: tests with mocking
**Current state:** the tests replace things by hand with `monkeypatch.setattr` and lambdas (`pyperclip.paste`, `journal.os.rename`, `filenames._walk`, `RETRY_DELAYS`), and every `test_server.py` test goes through the real disk. There are no `Mock` objects, so they cannot check what was called and with which arguments.

**Dependency:** `uv add --dev pytest-mock` (the `mocker` fixture over `unittest.mock`, with automatic cleanup after each test).

**Principle: mock the boundaries, not the logic.**
- **Mocked** (external, slow, or hard to reproduce):
  - the clipboard (`pyperclip`)
  - `subprocess.run`
  - the clock (`time.monotonic` in Deadline)
  - locking and permission errors (`os.rename`, `Path.read_bytes` with `side_effect=PermissionError`)
  - the settings (`get_settings`)
  - the journal (in tool tests)
- **Not mocked:** the Hebrew logic itself (encoding/layout/reverse/filenames). It is pure, and its tests on real strings and files in `tmp_path` are what prove it works. Mocking it would only test the mocks.

**New shared fixtures in `conftest.py`:**
```python
@pytest.fixture
def fake_clipboard(mocker):            # replaces the store+lambda in test_clipboard and test_server
    store = {"text": ""}
    mocker.patch("pyperclip.paste", side_effect=lambda: store["text"])
    mocker.patch("pyperclip.copy", side_effect=lambda t: store.update(text=t))
    return store

@pytest.fixture
def settings(mocker):                  # Settings with the test values; a test changes only the field it needs
    s = Settings(allowed_dirs=[...workspace], data_dir=tmp_path/"data", _env_file=None)
    mocker.patch("hebrew_doctor.config.get_settings", return_value=s)
    return s

@pytest.fixture
def fake_clock(mocker):                # time that moves forward on demand, for the timeout tests
    clock = {"now": 0.0}
    mocker.patch("hebrew_doctor.logic.deadline.time.monotonic", side_effect=lambda: clock["now"])
    return clock
```

**Converting existing tests** (behavior unchanged, only the mechanism):
- `test_clipboard.py` / `test_server.py`: the manual store becomes `fake_clipboard`. A clipboard error uses `mocker.patch("pyperclip.paste", side_effect=pyperclip.PyperclipException("busy"))`, plus `assert_called_once()`.
- `test_journal.py`: `fat32_rename`/`blocked_twice`/`always_blocked` become `mocker.patch.object(journal.os, "rename", side_effect=[PermissionError, PermissionError, None])`. A new check: `rename.call_count == 3`. `RETRY_DELAYS` is mocked together with `time.sleep` (`mocker.patch("...journal.time.sleep")`) and the check `sleep.call_args_list` matches the delays, so there is no real waiting.
- `test_filenames.py`: `_walk` becomes `mocker.patch.object(filenames, "_walk", return_value=[...])`, and `MAX_EXTRACT` is set through `settings.max_extract_gb`.
- `test_encoding.py`: `MAX_SIZE` is set through `settings.max_file_size_mb`.

**New unit tests for the tools layer, `tests/test_tools_unit.py`** (no disk): the logic functions are mocked, and only the tools layer is checked:
- `mocker.patch("hebrew_doctor.tools.encoding.diagnose_file", return_value=Diagnosis(...))` plus a mock of `journal.start_operation`, checking that:
  - dry_run=true never calls `apply_content_change`
  - dry_run=false calls it once per file, and `journal.commit` is called even when an exception happens (`side_effect=OSError`)
  - the right `status` comes back (preview / no_changes / success / partial)
- error mapping (Part 4): for each exception type, `side_effect=` on the logic function gives the expected `code` and `hint`
- truncation (Part 8): `convert_layout` is mocked to return 100K chars, giving `truncated: true` without building real text
- timeout (Part 7): `fake_clock` moves forward after 5 calls to `checkpoint`, giving `code="timeout"` and `done=5`

**Tests for `run_command` (Part 5):** `mocker.patch("hebrew_doctor.logic.process.subprocess.run")`:
- `assert_called_once_with([exe, "a", "&& echo x"], shell=False, ...)` confirms a list with `shell=False` is passed
- `side_effect=TimeoutExpired` gives `command_timeout`, and `CalledProcessError` gives `command_failed`
- `shutil.which` is mocked to return `None`, giving `command_not_found`
- one real test with `sys.executable` remains, to confirm against the real system

**Integration tests that stay real:** most of `test_server.py` keeps working on `tmp_path` through `call()` (fix → undo → the content is back). That is the only proof the layers work together. Only the clipboard and the settings are mocked there.

## Part 10: run the tests with no manual setup
**The goal:** on a fresh clone of the project, a single command, `uv run pytest`, passes. That means no `.env`, no environment variables, no `pip install`, no allowed folders, no real clipboard and no network.

**Dependencies (`pyproject.toml`):**
- `[dependency-groups] dev = ["pytest>=8", "pytest-mock>=3.14"]`. `uv run` installs the dev group and the package itself (editable) automatically on the first run.
- `.python-version` with `3.13` (the version the project already runs on, according to `__pycache__`), so uv downloads the right Python by itself if it is missing.
- `[tool.pytest.ini_options]`: `testpaths = ["tests"]`, `pythonpath = ["src"]` (so plain `pytest` works inside the venv too), `addopts = "-q --strict-markers"`, `markers = ["windows_only: ..."]`.

**`conftest.py`: isolation that is automatic (autouse) in every test:**
1. **Clears environment variables:** removes every `HEBREW_DOCTOR_*` variable the developer may have in the shell (`monkeypatch.delenv(..., raising=False)`), so a local setting never affects the tests.
2. **No `.env`:** sets `config.ENV_FILE` to a path that does not exist, and `get_settings.cache_clear()` (Part 6).
3. **Settings:** the `settings` fixture from Part 9 becomes autouse. `allowed_dirs=[workspace]` and `data_dir=tmp_path/"data"`, both under `tmp_path`, which pytest creates and deletes by itself.
4. **Clipboard:** `fake_clipboard` becomes autouse. No test touches the real clipboard, and the tests pass on a machine without a GUI or `xclip`. A test that needs a clipboard error overrides it with `mocker.patch(..., side_effect=...)`.
5. **No real waiting:** `journal.time.sleep` is mocked (autouse), and the timeouts use `fake_clock`.
6. **Test data:** CSV, ZIP and old-encoding files are built in code inside the test (as `make_zip` does now), and never depend on `playground/` (which is in .gitignore and does not exist in a fresh clone).

**Platform-specific tests:** tests that depend on Windows (reserved names `CON`/`NUL`, `LOCALAPPDATA`, FAT32 behavior) get `@pytest.mark.windows_only` and an automatic `skipif(sys.platform != "win32")` in conftest, instead of failing on Linux/macOS.

**README: a "Running the tests" section:**
```
uv run pytest
```
That is all. A note that no `.env` or environment variable is needed, and that the tests never touch the developer's real files, clipboard or journal.

**Checking that this really works with no setup:**
- A test in `tests/test_isolation.py` confirms that during a test `get_settings().allowed_dirs` is under `tmp_path`, `pyperclip.copy` is a mock, and no `HEBREW_DOCTOR_*` variable comes from outside.
- A manual check at the end of the work:
  1. `git clone` the project into a temporary folder
  2. open a shell with no `HEBREW_DOCTOR_*` variables and no `.env`
  3. run `uv run pytest`
  4. everything passes, with nothing installed beforehand except uv

## Part 11: .gitignore, dependencies, metadata and proper installation
**Current state:**
- `.gitignore` exists but is missing `.env`, `.idea/` (it shows as untracked now), `.vscode/`, and the coverage, mypy and ruff caches.
- `pyproject.toml` has no authors, license, keywords, classifiers or links.
- The version is written twice (`pyproject` and `__init__.py`).
- `mcp[cli]` pulls in an extra the server does not need.
- Dependencies we use directly (pydantic, anyio) are not declared.
- There is no `LICENSE` and no `py.typed`.

**`.gitignore`** (full replacement, in sections with comments):
```gitignore
# Python
__pycache__/
*.py[cod]
*.egg-info/
*.egg
build/
dist/
# virtual environments
.venv/
venv/
env/
ENV/
node_modules/
# caches
.cache/
.pytest_cache/
.mypy_cache/
.ruff_cache/
.hypothesis/
.tox/
.nox/
.coverage
.coverage.*
htmlcov/
*.log
# environment variables and secrets
.env
.env.*
!.env.example
*.pem
*.key
*.p12
*.pfx
secrets.*
credentials*.json
*.secret
# local configuration files that may hold secrets or personal paths
.mcp.json
claude_desktop_config.json
*.local.json
*.local.toml
settings.local.*
# editors and OS
.idea/
.vscode/
*.swp
.DS_Store
Thumbs.db
# local work files, not part of the project
playground/
.playground-journal/
.backup/
.claude/
.github/modernize/
```
- `uv.lock`, `.python-version` and `.env.example` **are** tracked in git: they are what makes the installation reproducible.

**`pyproject.toml`:**
```toml
[project]
name = "hebrew-doctor"
dynamic = ["version"]                       # one source: __version__ in __init__.py
description = "MCP server that fixes common Hebrew text problems: legacy encodings, wrong keyboard layout, reversed text and broken file names"
readme = "README.md"
requires-python = ">=3.11"
license = "MIT"
license-files = ["LICENSE"]
authors = [{ name = "r91231" }]             # the git user name; no email
keywords = ["mcp", "hebrew", "encoding", "cp1255", "rtl", "claude"]
classifiers = [
  "Development Status :: 4 - Beta",
  "Programming Language :: Python :: 3 :: Only",
  "Programming Language :: Python :: 3.11", "... 3.12", "... 3.13",
  "Operating System :: Microsoft :: Windows",
  "Operating System :: OS Independent",
  "Natural Language :: Hebrew",
  "Topic :: Text Processing :: General",
  "Typing :: Typed",
]
dependencies = [
  "mcp>=2.3,<3",                 # without [cli]: the server does not need it
  "pydantic>=2.7,<3",            # input models and responses (Parts 2–3)
  "pydantic-settings>=2.7,<3",   # .env (Part 6)
  "anyio>=4,<5",                 # worker thread and timeouts (Part 7)
  "charset-normalizer>=3.3,<4",
  "pyperclip>=1.8,<2",
]

[project.urls]
Homepage = "..."                 # only if there is a remote; otherwise this section is left out

[project.scripts]
hebrew-doctor = "hebrew_doctor.main:main"

[dependency-groups]
dev = ["pytest>=8", "pytest-mock>=3.14"]

[build-system]
requires = ["hatchling>=1.26"]
build-backend = "hatchling.build"

[tool.hatch.version]
path = "src/hebrew_doctor/__init__.py"

[tool.hatch.build.targets.wheel]
packages = ["src/hebrew_doctor"]

[tool.hatch.build.targets.sdist]
include = ["src/", "tests/", "README.md", "LICENSE", ".env.example", "pyproject.toml"]
```
- Upper bounds (`<3`) on every dependency, so a future major version does not break the installation.
- `uv lock` after the change, so `uv.lock` matches.

**New files:**
- `LICENSE` (MIT, with the author's name, `r91231`): **to be confirmed by the user** before publishing.
- `src/hebrew_doctor/py.typed` (empty), to mark that the package ships types.

**README, an "Installation" section:**
- For a user: `uvx --from <path or git> hebrew-doctor`, or `uv tool install .`
- For a developer: `uv sync`, then `uv run pytest`
- An example `claude_desktop_config.json` that points to `hebrew-doctor`, with the folders in `.env`

**Checking that the installation really works** (`tests/test_packaging.py`, plus a manual check):
- `uv build` produces a wheel and an sdist without warnings.
- The wheel contains `hebrew_doctor/{models,logic,tools}/…`, `py.typed` and `entry_points.txt`. It does **not** contain `tests/`, `playground/`, `.env` or `.backup/` (checked with `zipfile` on the wheel).
- In a new, empty venv: `uv venv <tmp>`, then `uv pip install dist/*.whl`, then `python -c "import hebrew_doctor.main"`, then the `hebrew-doctor` script exists in `Scripts/`.
- `importlib.metadata.version("hebrew-doctor") == hebrew_doctor.__version__`.
- `git status` after the work does not show `.env`, `.idea/` or `__pycache__`.

## Part 12: README.md: description, setup and tool documentation
**Current state:** the README is already good and in Hebrew. It has the problem table, safety, installation, connecting to Claude Desktop/Code, environment variables, a table of tools, limits and examples. What is missing or will go out of date after Parts 1–11:
- **The tools are documented in one line each:** no parameters, types, defaults or allowed values, and no example of a response.
- **Not documented:** the response format (Part 2), the error codes and hints (Part 4), timeouts (Part 7) and truncation (Part 8).
- **Setup** is done through `env` in the JSON, not through `.env` (Part 6). There is no "Quick start" and no "Troubleshooting".
- **The code tree** (line 144) shows the old flat structure.

**The README stays in Hebrew**, in the existing style. Code, parameter names and JSON stay in English. New structure:

1. **Hebrew Doctor + one-sentence description**, then the problem table (as now) and `scan_folder` as the starting point.
2. **Quick start**: 4 steps: `git clone` → `uv sync` → `copy .env.example .env` and fill in `HEBREW_DOCTOR_ALLOWED_DIRS` → add to `claude_desktop_config.json` → restart.
3. **Safety**, as now, plus: commands only with `shell=False` (Part 5), and a cut response is marked (Part 8).
4. **Requirements**, as now.
5. **Installation and setup:**
   - Installation: `uv sync` for development, `uv tool install .` for use only.
   - **The `.env` file:** a table of every setting from `Settings` (name, required, default, explanation):
     - the allowed folders and the data folder
     - the size limits: `MAX_ITEMS`, `MAX_FIELD_CHARS`, `MAX_TEXT_CHARS`, `MAX_OUTPUT_BYTES`, `MAX_FILE_SIZE_MB`, `MAX_EXTRACT_GB`
     - the timeouts: `TOOL_TIMEOUT`, `EXTRACT_TIMEOUT`, `COMMAND_TIMEOUT`
   - Precedence: an environment variable, then `.env`, then the default. `.env` is never committed to git.
6. **Connecting to Claude Desktop / Claude Code**, as now, but `env` is optional because the values come from `.env`. Note that `--directory` must be the real project path (the bug found in Part 6).
7. **Response format:** the `ToolResponse` envelope with a full JSON example of success, of preview and of an error. A table of `status` values (preview / no_changes / success / partial / error), and the `truncated` field.
8. **Tool documentation**, one section per tool (11 sections), each with:
   - what it fixes and when to use it (and when not, for example "for `akuo` use fix_layout, not fix_reversed")
   - **a parameter table:** name, type, default, allowed values, from the pydantic models in Part 3 (for example `direction`: `auto` | `to_hebrew` | `to_english`, and `limit`: 1–200)
   - whether it changes files, and whether there is `dry_run`
   - the `data` fields in the response
   - a short JSON example of a request and a response
   - errors typical for that tool (for example `needs_encoding_fix` in fix_reversed, `op_not_found` in undo)
9. **Error codes:** the full table from Part 4 (code, when, hint), plus `timeout`/`shutting_down` and the `command_*` codes.
10. **Limits:** as now, but the numbers come from the settings and say how to change them, plus timeouts and truncation.
11. **Examples of requests:** as now.
12. **Troubleshooting:**
    - the server does not appear in Claude (the `--directory` path, the full path to `uv.exe`, a full restart)
    - `not_configured` (`.env` is missing)
    - `outside_allowed`
    - `file_locked` (Excel is open)
    - `timeout` on a large folder
    - where the journal and the backups are kept
13. **Development:**
    - the layer diagram (entry point → tools → logic → models) with the new code tree
    - adding a new tool in 4 steps: an input model, a function in `tools/`, a `ToolResponse`, a test
    - running the tests with no setup (Part 10)
    - building a package (`uv build`)
    - trying things by hand with the playground and MCP Inspector (as now)

**Making sure the documentation does not go out of date: `tests/test_readme.py`:**
- every tool that `list_tools` returns has a `### <tool name>` section in the README, and the README has no section for a tool that does not exist
- every parameter in a tool's `inputSchema` appears in the parameter table of its section
- every `code` defined in `models/errors.py` appears in the error-code table
- every field in `Settings` appears in the `.env` table, and also in `.env.example`

## Part 13: type hints throughout the code
**Current state (checked):** most functions are already typed, but there are gaps:
- **Untyped functions:** `journal._with_retry(action)`, `server.friendly(func)` and its `wrapper(*args, **kwargs)`.
- **Return types that are too loose:** every tool returns `-> dict` with no shape, `_limit(items: list)` takes a bare `list`, and `journal.list_operations` / `undo` return `dict[str, Any]`.
- **Empty collections with no type:** about 20 places such as `done, failed = [], []`, `out = []`, `entries = []` (filenames, journal, layout, reverse, server, safety).
- **Free-form dicts with no definition:** `lost_names` (`{"path", "reason", "contents"}`), journal entries, and `ZipEntry`/`Diagnosis` fields with `kind: str` where the values are actually a closed list.
- Nothing checks types automatically.

**Typing rules (applied to every file in `src/`):**
1. **Every function** has types for all its parameters and its return type, including private helpers, `-> None`, and nested functions.
2. **Decorators** with `ParamSpec`/`TypeVar`, so the tool's signature is kept for MCP and for mypy:
   ```python
   P = ParamSpec("P")
   def respond(func: Callable[P, ToolResponse]) -> Callable[P, ToolResponse]: ...
   T = TypeVar("T")
   def _with_retry(action: Callable[[], T]) -> T: ...
   ```
3. **Important variables:** every empty collection gets a type (`done: list[tuple[str, str]] = []`, `seen: set[str] = set()`), and module constants are `Final` (`MAX_ZIPS_TO_SEARCH: Final = 200`, `TEXT_EXTENSIONS: Final[frozenset[str]]`).
4. **Closed values become `Literal`** (in `models/`):
   - `DiagnosisKind = Literal["ok", "legacy_cp1255", "mojibake_cp1255", "mojibake_utf8", "csv_missing_bom", "legacy_other", "unsupported", "too_large"]`
   - `Confidence`, `Direction`, `Status`, `ErrorCode` (all the codes from Part 4)
5. **No more free-form dicts:** the internal structures get a `TypedDict` or a dataclass in `models/`:
   - `LostName(TypedDict)`: path, reason, contents
   - `RenamePreview`, `Change(TypedDict)`: before, after, line
   - `JournalEntry` / `OperationSummary` (what list_operations returns) / `UndoResult`
   - `Page(TypedDict, Generic[T])`: total, items, truncated, so `_limit(items: Sequence[T]) -> Page[T]`
6. **A precise `data` for every tool:** `ToolResponse` (Part 2) becomes generic, `ToolResponse[DataT]`, with a pydantic model per tool in `models/outputs.py` (`ScanFolderData`, `FixEncodingData`, `FixLayoutData`, …). For example `def scan_folder(...) -> ToolResponse[ScanFolderData]`. A side benefit: the `outputSchema` that MCP publishes shows each tool's exact fields.
7. `Any` is allowed only at a real boundary (JSON read from the journal before validation), with a comment. No `# type: ignore` without a code and a reason.
8. `pathlib.Path` for every internal path. `str` only at the boundary (the tool's input and output).

**Automatic type checking:**
- `dev` dependencies: add `mypy>=1.11`.
- `pyproject.toml`:
  ```toml
  [tool.mypy]
  python_version = "3.11"
  files = ["src", "tests"]
  strict = true
  plugins = ["pydantic.mypy"]
  warn_unreachable = true

  [[tool.mypy.overrides]]
  module = ["pyperclip"]            # a library without types
  ignore_missing_imports = true

  [[tool.mypy.overrides]]
  module = ["tests.*"]              # tests: types on functions and fixtures, but no strict on mocks
  disallow_any_explicit = false
  disallow_untyped_decorators = false
  ```
- **Tests are typed too:**
  - fixtures and helpers have types (`def call(name: str, **arguments: Any) -> dict[str, Any]`, `def make_zip() -> Callable[[Path, dict[str, bytes], str], Path]`)
  - every test function is `-> None`
  - mocks are typed `MockerFixture` / `MagicMock`
- **`tests/test_typing.py`** runs `mypy.api.run([])` and fails if there are errors. That way `uv run pytest` checks the types too, with no separate command (consistent with Part 10).
- `py.typed` (Part 11) signals to whoever installs the package that the types are reliable.

## Part 14: async / await properly, without blocking the event loop
**Current state:** all 11 tools are sync `def` functions that read and write the disk, open ZIPs, compute CRC and touch the clipboard, all directly on the event loop. While a tool runs (seconds to minutes on a large folder), the server answers nothing: not other requests, not `ping`, and not a client's cancellation.

**Principle: the event loop only waits. Blocking work goes to threads.**
- **`tools/` (async):** every tool is `async def`. The only things done directly in it are cheap work (building the input model, building the response). Every call into `logic/` that touches the disk, a ZIP, the clipboard or the journal goes through `await to_thread(...)`.
- **`logic/` (stays sync):** the logic is CPU work plus file I/O. On Windows, file I/O has no real async (libraries like `aiofiles` use threads underneath anyway), so rewriting it in async would only add complexity. It stays sync, simple, and tested directly.
- **`models/`:** pure, with no I/O.

**`tools/concurrency.py`** (new):
```python
_limiter = anyio.CapacityLimiter(4)            # at most 4 worker threads at once (HEBREW_DOCTOR_MAX_WORKERS in .env)
_write_lock = anyio.Lock()                     # one changing operation at a time

async def to_thread(func: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Runs blocking code in a thread. The context (the Deadline from Part 7) is passed along."""
    return await anyio.to_thread.run_sync(functools.partial(func, *args, **kwargs), limiter=_limiter)

@asynccontextmanager
async def exclusive_write() -> AsyncIterator[None]:
    async with _write_lock: yield
```
- **Read-only tools** (scan_folder, list_operations, dry_run=true) run in parallel to each other.
- **Changing tools** (dry_run=false, undo) wait for `exclusive_write()`, so two operations never change the same file at once and the journal is not written from two places. Inside `logic/journal.py` there is also a `threading.Lock` around append/read of `journal.jsonl`, as a second guard.

**Example: fix_encoding after the change:**
```python
@server.tool()
@respond
async def fix_encoding(path: str, recursive: bool = True, dry_run: bool = True) -> ToolResponse[FixEncodingData]:
    args = FixEncodingInput(path=path, recursive=recursive, dry_run=dry_run)
    target = await to_thread(resolve_allowed, args.path)
    plan = await to_thread(plan_encoding_fixes, target, args.recursive)      # the scan loop moves to logic
    if args.dry_run or not plan.to_fix:
        return ok(FixEncodingData.preview(plan), ...)
    async with exclusive_write():
        result = await to_thread(apply_encoding_fixes, plan)                 # journal + checkpoints inside
    return ok(...)
```
- The loops that are now inside the tools (scan_folder, fix_encoding) move to sync functions in `logic/` (`scan(folder)`, `plan_encoding_fixes`, `apply_encoding_fixes`), so a whole loop runs in **one** thread rather than one thread per file. As a side benefit, the tools layer gets even thinner (Part 1).
- `respond` (Part 2) becomes async and handles both a coroutine and the errors; its types are `Callable[P, Awaitable[ToolResponse[T]]]` (Part 13).

**Commands (update to Part 5):** `run_command` becomes `async` with `anyio.run_process([exe, *args])`. That is a real async process, with no thread and no shell, with `check=True` and `with anyio.fail_after(timeout)`. On a timeout the process gets `terminate()`, then 2 seconds later `kill()`, so no orphan processes are left.

**Cancellation and timeouts (connected to Part 7):**
- **When the client cancels a request:** anyio raises cancellation in the tool's `await`. `respond` catches it (`except anyio.get_cancelled_exc_class()`), calls `deadline.cancel()` so the thread stops at the next checkpoint, and then waits for it **inside `CancelScope(shield=True)`** with a limit of a few seconds. That way the journal is always committed, and the operation has a valid `op_id` even after a cancellation.
- **The hard backstop** from Part 7 is implemented with `anyio.move_on_after(timeout + 30)` around the await.

**Things that are forbidden in `async` code (checked by a test, `tests/test_async_rules.py`, with `ast`):**
- calling `open(...)`, `Path.read_*`/`write_*`, `os.*`, `shutil.*`, `zipfile.*`, `pyperclip.*`, `subprocess.*` or `time.sleep` directly inside an `async def` in `tools/`
- calling a function from `logic/` inside an `async def` without `to_thread`, except for a short list of pure functions (`convert_layout`, `fix_reversed` on text, which is only computation)
- `asyncio.run` / `anyio.run` inside `src/`, except in `main.py`

**Tests:**
- The `anyio` pytest plugin comes with anyio, so no new dependency is needed (consistent with Part 10). Async tests use `@pytest.mark.anyio`, and an async mock uses `AsyncMock`.
- **The event loop is not blocked:** a mock of `plan_encoding_fixes` that sleeps 2 seconds (in its thread) runs alongside `list_operations`, which must answer in under 0.2 seconds.
- **The write lock:** two `fix_encoding dry_run=false` calls at the same time run one after the other (checked through the call order of the mocks).
- **Read-only tools in parallel:** 4 `scan_folder` calls at the same time all start before the first one finishes.
- **Cancellation:** cancelling `fix_encoding` in the middle leaves a journal with a valid `op_id`, and `undo` restores exactly what was changed.
- **async `run_command`:** a timeout kills the process (checked that it does not keep running), and the arguments are passed as a list.
- **asyncio debug:** the server tests run with `PYTHONASYNCIODEBUG=1` and `slow_callback_duration=0.1`, and fail if a "Executing … took" warning shows up in the log.

## Verification
- `uv run pytest`: all tests pass, and `test_server.py` sees all 11 tools.
- `uv run hebrew-doctor` starts.
- In `list_tools`, every tool has the same `outputSchema` (ToolResponse).
- No `raise ToolError` is left in `tools/`, because all input checks go through `models/inputs.py`.
- Grep: no `from ..tools` or `from ..server` inside `logic/` or `models/`, and no `from ..logic` inside `models/`.
- Every tool is `async def`, no blocking call runs on the event loop (`test_async_rules.py`, and no "took" warnings in debug mode), and the server answers `list_operations` while a long tool runs.
- `uv run mypy` passes in strict with no errors. No function in `src/` is missing a parameter or return type, and no tool returns a bare `dict`.
- `tests/test_readme.py` passes: every tool, parameter, error code and setting is documented in the README.
- In a fresh clone in a temporary folder, with no `.env` and no environment variables: `uv run pytest` passes on the first try.
- No manual `monkeypatch.setattr(..., lambda ...)` left in `tests/`; everything goes through `mocker`. The tests do not touch the real clipboard and do not wait in real time (the run takes a few seconds).
- No tool response is larger than `max_output_bytes`, and the `truncated` key is always present.
- No `os.environ` left in `src/` outside `config.py`; `git status` does not show `.env`.
- Reconnect the `hebrew-doctor` MCP server in Claude Code (it currently fails to connect) and call `scan_folder` on `playground/`.
