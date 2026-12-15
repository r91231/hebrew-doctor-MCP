"""Argument types that several tools share: what Claude sees in the input schema."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

PathArg = Annotated[str, Field(description="Absolute path, for example D:\\Docs\\list.csv")]
DryRunArg = Annotated[
    bool, Field(description="true (default): only show what would change. false: really change, after the user agreed.")
]
WriteClipboardArg = Annotated[bool, Field(description="Put the fixed text on the clipboard (replaces it).")]
