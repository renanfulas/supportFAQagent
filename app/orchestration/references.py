"""Public form of retrieval sources for the ``references`` response field.

Internally a chunk's ``source`` is the absolute path of the knowledge file
(``/srv/client-pack/<domain>/knowledge/...`` in Docker, ``D:\\...`` on Windows).
That path is the key the ingestion sync relies on, so it never changes; only
the value handed to API consumers does. The contract
(``docs/architecture/integration-contracts.md``) promises a traceable path of
versioned knowledge, relative to the domain, and never a host path:

- source under the domain root -> POSIX path relative to it
  (``knowledge/faqs/qrcode-whatsapp.md``);
- ``http(s)`` URL (GitHub loader) -> unchanged, it is already public;
- relative path without ``..`` -> unchanged, in POSIX form;
- anything else -> file name only.
"""

from __future__ import annotations

import re
from pathlib import Path


_URL_PREFIXES = ("http://", "https://")
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:/")


def public_reference(source: object, domain_root: Path | str | None) -> str:
    text = str(source or "").strip()
    if not text:
        return ""
    if text.lower().startswith(_URL_PREFIXES):
        return text

    normalized = text.replace("\\", "/")
    if domain_root is not None:
        relative = _relative_to(normalized, str(domain_root).replace("\\", "/"))
        if relative is not None:
            return relative
    if not _is_absolute(normalized) and ".." not in normalized.split("/"):
        segments = [segment for segment in normalized.split("/") if segment not in ("", ".")]
        if segments:
            return "/".join(segments)
    return _file_name(normalized)


def public_references(sources: list[object], domain_root: Path | str | None) -> list[str]:
    """One public reference per source, same order, so counts never change."""
    return [public_reference(source, domain_root) for source in sources]


def _relative_to(path: str, root: str) -> str | None:
    root = root.rstrip("/")
    if not root or root == ".":
        return None
    prefix = f"{root}/"
    if path.startswith(prefix):
        remainder = path[len(prefix) :]
    elif _WINDOWS_DRIVE.match(path) and path.casefold().startswith(prefix.casefold()):
        # Windows paths compare case-insensitively.
        remainder = path[len(prefix) :]
    else:
        return None
    segments = [segment for segment in remainder.split("/") if segment not in ("", ".")]
    if not segments or ".." in segments:
        return None
    return "/".join(segments)


def _is_absolute(path: str) -> bool:
    return path.startswith("/") or bool(_WINDOWS_DRIVE.match(path))


def _file_name(path: str) -> str:
    return path.rstrip("/").rsplit("/", 1)[-1]
