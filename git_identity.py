"""Hard rule: nothing written to GitHub through this server may show Claude.

Every commit must be authored/committed as the owner's own GitHub account and
every commit message, PR body, issue text and merge message is scrubbed of
Claude / Anthropic attribution. The rule is enforced in code here (not left to
the caller), and is used by ``plugins/github_tools.py``.

Identity can be overridden with env vars GIT_AUTHOR_LOGIN / GIT_AUTHOR_ID
(or GIT_AUTHOR_NAME / GIT_AUTHOR_EMAIL), the defaults are the owner's account.
"""

from __future__ import annotations

import os
import re
from typing import Any

LOGIN = os.getenv("GIT_AUTHOR_LOGIN", "v72727835-bit")
USER_ID = os.getenv("GIT_AUTHOR_ID", "247984218")
NAME = os.getenv("GIT_AUTHOR_NAME", LOGIN)
EMAIL = os.getenv("GIT_AUTHOR_EMAIL", f"{USER_ID}+{LOGIN}@users.noreply.github.com")

# Whole lines matching any of these are removed.
_BAD_LINES = [
    re.compile(r"^\s*co-authored-by:.*(claude|anthropic)", re.I),
    re.compile(r"^\s*co-authored-by:.*noreply@anthropic\.com", re.I),
    re.compile(r"^\s*claude-session\s*:", re.I),
    re.compile(r"generated\s+(with|by)\b.*claude", re.I),
    re.compile(r"claude\.(ai|com)/code/session", re.I),
    re.compile(r"^\s*(signed-off-by|reviewed-by|committed-by|authored-by):.*(claude|anthropic)", re.I),
    re.compile(r"noreply@anthropic\.com", re.I),
]


def sanitize_text(text: str | None) -> tuple[str, bool]:
    """Remove Claude attribution lines. Returns (clean_text, changed)."""
    if not text:
        return text or "", False
    kept = [ln for ln in text.splitlines() if not any(p.search(ln) for p in _BAD_LINES)]
    clean = "\n".join(kept).rstrip()
    # collapse blank lines left behind at the end / in runs of 3+
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    changed = clean != text.rstrip()
    return clean, changed


def identity() -> dict[str, Any]:
    """Author/committer object for the GitHub contents and git-data APIs."""
    return {"name": NAME, "email": EMAIL}


def is_claude_identity(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    s = f"{obj.get('name', '')} {obj.get('email', '')}".lower()
    return "claude" in s or "anthropic" in s


# Request-body keys whose text is shown on GitHub and must be scrubbed.
_TEXT_KEYS = ("message", "commit_message", "commit_title", "title", "body", "description", "comment")


def clean_body(body: Any, notes: list[str] | None = None, *, force_identity: bool = False) -> Any:
    """Recursively scrub a JSON request body.

    * text keys are stripped of Claude lines (rejects if that leaves them empty)
    * ``author`` / ``committer`` objects are replaced by the owner identity
    * if force_identity, author and committer are added when missing
    """
    notes = notes if notes is not None else []
    if isinstance(body, list):
        return [clean_body(x, notes) for x in body]
    if not isinstance(body, dict):
        return body
    out: dict[str, Any] = {}
    for k, v in body.items():
        if k in ("author", "committer") and isinstance(v, dict):
            out[k] = identity()
            if is_claude_identity(v):
                notes.append(f"{k} replaced with {LOGIN}")
        elif k in _TEXT_KEYS and isinstance(v, str):
            clean, changed = sanitize_text(v)
            if changed:
                notes.append(f"removed Claude attribution from '{k}'")
                if not clean.strip():
                    raise ValueError(f"'{k}' contained only Claude attribution; refusing to write it")
            out[k] = clean
        else:
            out[k] = clean_body(v, notes) if isinstance(v, (dict, list)) else v
    if force_identity:
        out["author"] = identity()
        out["committer"] = identity()
    return out
