"""Check a folder for every kind of Hebrew problem at once, without changing anything."""

from __future__ import annotations

from pathlib import Path

from ..models.errors import OperationTimeout
from ..models.scan import ScanReport
from ..utils.deadline import checkpoint
from .encoding import diagnose_file, text_files
from .filenames import plan_renames
from .reverse import fix_reversed


def scan_folder(folder: Path, recursive: bool = True) -> ScanReport:
    """Encoding problems, reversed Hebrew lines, gibberish names and lost names under a folder.

    On a timeout, the OperationTimeout carries what was found so far.
    """
    report = ScanReport(folder=folder)
    try:
        for f in text_files(folder, recursive):
            checkpoint(str(f))
            d = diagnose_file(f)
            if d.needs_fix:
                report.encoding_problems.append(
                    {"path": str(f), "problem": d.kind, "confidence": d.confidence,
                     "before": d.sample_before, "after": d.sample_after}
                )
                continue
            if d.kind == "too_large":
                report.skipped_large.append(str(f))
                continue
            try:
                text = f.read_bytes().decode("utf-8-sig")
            except (UnicodeDecodeError, OSError):
                continue
            result = fix_reversed(text)
            if result.changed:
                _, before, after = result.changes[0]
                report.reversed_files.append(
                    {"path": str(f), "reversed_lines": len(result.changes), "example_before": before,
                     "example_after": after}
                )
        report.names = plan_renames(folder, recursive)
    except OperationTimeout as exc:
        exc.progress = {
            "stopped_at": exc.stage,
            "partial_results": {
                "encoding_problems": len(report.encoding_problems),
                "reversed_text": len(report.reversed_files),
                "broken_names": len(report.names.renames),
                "lost_names": len(report.names.unrecoverable),
                "examples": [p["path"] for p in report.encoding_problems[:10]]
                + [p["path"] for p in report.reversed_files[:10]],
            },
        }
        raise
    return report
