"""Tool definitions: what Claude sees. Each tool validates its input, calls the logic once
(in a worker thread) and builds the answer. Importing this package registers every tool."""

from . import encoding, filenames, history, scan, text

__all__ = ["encoding", "filenames", "history", "scan", "text"]
