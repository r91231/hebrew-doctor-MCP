"""Turn results of the logic into the 'data' of an answer. No logic, no I/O."""

from __future__ import annotations

from ..models.filenames import Rename
from ..models.outputs import EncodingPreview, LineChange, RenameDone, RenamePreview, ScanFolderData, WordChange
from ..models.response import Page
from ..models.results import Diagnosis
from ..models.scan import ScanReport
from ._framework import page

FIX_WITH: dict[str, str] = {
    "encoding_problems": "fix_encoding",
    "reversed_text": "fix_reversed with path",
    "broken_names": "fix_filenames",
    "lost_names": "restore_names_from_zip (needs the original ZIP) or rename_path",
}


def renames_preview(renames: list[Rename]) -> Page[RenamePreview]:
    return page([{"path": str(r.old), "new_name": r.new_name, "reason": r.reason} for r in renames])


def renames_done(done: list[tuple[str, str]]) -> Page[RenameDone]:
    return page([{"old_path": a, "new_path": b} for a, b in done])


def encoding_preview(path: str, d: Diagnosis) -> EncodingPreview:
    return {"path": path, "problem": d.kind, "confidence": d.confidence, "before": d.sample_before,
            "after": d.sample_after, "note": d.note}


def word_changes(changes: list[tuple[str, str]]) -> Page[WordChange]:
    return page([{"before": b, "after": a} for b, a in changes])


def line_changes(changes: list[tuple[int, str, str]]) -> Page[LineChange]:
    return page([{"line": n, "before": b, "after": a} for n, b, a in changes])


def present_scan(report: ScanReport) -> ScanFolderData:
    return ScanFolderData(
        folder=str(report.folder),
        encoding_problems=page(report.encoding_problems),
        reversed_text=page(report.reversed_files),
        broken_names=renames_preview(report.names.renames),
        lost_names=page(report.names.unrecoverable),
        skipped_large_files=page(report.skipped_large),
        fix_with=FIX_WITH,
    )
