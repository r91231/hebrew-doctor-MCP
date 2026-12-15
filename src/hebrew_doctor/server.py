"""The MCP server object and what Claude reads about it. The tools themselves are in tools/."""

from __future__ import annotations

from typing import Final

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__

INSTRUCTIONS: Final = """\
Hebrew Doctor repairs common Hebrew problems on the user's computer:
- gibberish in files ('ùìåí', '×©×œ×•×')          -> fix_encoding
- text typed with the wrong keyboard ('akuo')      -> fix_layout
- reversed Hebrew copied from a PDF ('םולש')       -> fix_reversed
- broken file names after unzipping ('Öîàì.txt')  -> fix_filenames
- names whose letters became '?' or '_'            -> restore_names_from_zip, or rename_path
When it is not clear what is wrong in a folder, start with scan_folder.

Tools that change files take dry_run, which is true by default. Always call them with
dry_run=true first, show the user the preview, and call again with dry_run=false only
after the user agrees. Every real change gets an op_id; undo(op_id) reverses it.
Paths must be absolute and inside the folders the user allowed.

Every answer has the same shape: success, status (preview / no_changes / success /
partial / error), message, data, error, truncated. Check success first. On an error,
follow error.hint. When truncated is true, some lists or texts were cut to fit.
"""

server = MCPServer("hebrew-doctor", instructions=INSTRUCTIONS, version=__version__)

READ_ONLY: Final = ToolAnnotations(read_only_hint=True)
