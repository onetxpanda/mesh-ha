"""UTF-8 byte-safe message chunking for MeshCore LoRa direct messages."""

from __future__ import annotations


def chunk_message(text: str, max_bytes: int = 140, max_chunks: int = 5) -> list[str]:
    """Split a reply into UTF-8 byte-bounded chunks suitable for MeshCore DMs.

    If multiple chunks are needed, prefixes each with ``[i/N] `` while staying
    strictly within ``max_bytes``. If the output exceeds ``max_chunks``, the
    final chunk is truncated with an ellipsis.
    """
    cleaned = text.strip()
    if not cleaned:
        return []

    max_bytes = max(32, int(max_bytes))
    max_chunks = max(1, int(max_chunks))

    raw_bytes = cleaned.encode("utf-8")
    if len(raw_bytes) <= max_bytes:
        return [cleaned]

    if max_chunks == 1:
        return [_truncate_utf8(cleaned, max_bytes, suffix="...")]

    # Reserve space for "[10/10] " prefix (~8 bytes)
    prefix_budget = len(f"[{max_chunks}/{max_chunks}] ")
    body_budget = max(16, max_bytes - prefix_budget)

    pieces = _split_utf8(cleaned, body_budget, max_chunks)
    total = len(pieces)
    if total == 1:
        return [pieces[0]]

    result: list[str] = []
    for idx, piece in enumerate(pieces, start=1):
        prefix = f"[{idx}/{total}] "
        allowed = max_bytes - len(prefix.encode("utf-8"))
        fitted = _truncate_utf8(piece, allowed, suffix="...") if len(piece.encode("utf-8")) > allowed else piece
        result.append(f"{prefix}{fitted}")
    return result


def _truncate_utf8(text: str, max_bytes: int, suffix: str = "...") -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    suffix_bytes = suffix.encode("utf-8")
    limit = max(0, max_bytes - len(suffix_bytes))
    cut = encoded[:limit]
    while cut:
        try:
            return cut.decode("utf-8").rstrip() + suffix
        except UnicodeDecodeError:
            cut = cut[:-1]
    return suffix[:max_bytes]


def _split_utf8(text: str, chunk_bytes: int, max_chunks: int) -> list[str]:
    chunks: list[str] = []
    remaining = text

    while remaining and len(chunks) < max_chunks:
        rem_bytes = remaining.encode("utf-8")
        if len(rem_bytes) <= chunk_bytes:
            chunks.append(remaining.strip())
            remaining = ""
            break

        is_last = len(chunks) == max_chunks - 1
        if is_last:
            chunks.append(_truncate_utf8(remaining, chunk_bytes, suffix="..."))
            remaining = ""
            break

        # Find safe UTF-8 boundary <= chunk_bytes
        slice_bytes = rem_bytes[:chunk_bytes]
        while slice_bytes:
            try:
                candidate = slice_bytes.decode("utf-8")
                break
            except UnicodeDecodeError:
                slice_bytes = slice_bytes[:-1]
        else:
            break

        # Prefer splitting on newline or whitespace if not too far back
        split_at = len(candidate)
        for sep in ("\n", " "):
            pos = candidate.rfind(sep)
            if pos >= len(candidate) // 2:
                split_at = pos
                break

        piece = remaining[:split_at].strip()
        if not piece:
            piece = candidate.strip()
            split_at = len(candidate)

        chunks.append(piece)
        remaining = remaining[split_at:].lstrip()

    return [c for c in chunks if c]
