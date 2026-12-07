"""Offline tests for the 'never show Claude on GitHub' rule."""
import asyncio, base64, json, pathlib, sys
import httpx

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import git_identity as gi  # noqa: E402
from plugins import github_tools as gt  # noqa: E402

DIRTY = """Fix thing

Real description.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_abc
🤖 Generated with [Claude Code](https://claude.com/claude-code)
https://claude.ai/code/session_abc"""


def test_sanitize_removes_all_claude_lines():
    clean, changed = gi.sanitize_text(DIRTY)
    assert changed
    assert clean == "Fix thing\n\nReal description."
    for bad in ("claude", "anthropic", "session"):
        assert bad not in clean.lower()


def test_sanitize_keeps_normal_text_and_human_coauthors():
    t = "Add login\n\nCo-authored-by: Asha <asha@example.com>\nUses Claude API docs"
    clean, changed = gi.sanitize_text(t)
    assert "Asha" in clean and "Claude API docs" in clean and not changed


def test_clean_body_forces_identity_and_scrubs():
    notes = []
    out = gi.clean_body({"message": DIRTY, "author": {"name": "Claude", "email": "noreply@anthropic.com"}}, notes,
                        force_identity=True)
    assert out["author"] == out["committer"] == gi.identity()
    assert out["author"]["email"] == "247984218+v72727835-bit@users.noreply.github.com"
    assert "Claude" not in out["message"] and notes


def test_only_attribution_message_is_rejected():
    try:
        gi.clean_body({"message": "Co-Authored-By: Claude <noreply@anthropic.com>"})
    except ValueError:
        return
    raise AssertionError("should refuse")


def _run(coro_fn, handler):
    sent = []

    def h(req):
        sent.append((req.method, req.url.path, json.loads(req.content) if req.content else None))
        return handler(req)

    real = httpx.AsyncClient
    gt.TOKEN = "t"
    gt.httpx.AsyncClient = lambda **kw: real(transport=httpx.MockTransport(h), **kw)
    try:
        return asyncio.run(coro_fn()), sent
    finally:
        gt.httpx.AsyncClient = real


def _mcp():
    tools = {}

    class M:
        def tool(self):
            return lambda f: tools.setdefault(f.__name__, f)
    gt.register(M())
    return tools


def test_put_file_commits_as_owner_without_claude():
    tools = _mcp()
    res, sent = _run(lambda: tools["github_put_file"]("o/r", "a.txt", "hi", DIRTY),
                     lambda r: httpx.Response(404, json={}) if r.method == "GET"
                     else httpx.Response(200, json={"commit": {"html_url": "u"}}))
    put = [b for m, p, b in sent if m == "PUT"][0]
    assert "Claude" not in put["message"] and "claude" not in json.dumps(put).lower().replace("content", "")
    assert put["author"] == put["committer"] == gi.identity()


def test_pr_body_scrubbed():
    tools = _mcp()
    res, sent = _run(lambda: tools["github_create_pull_request"]("o/r", "T", "h", "main", DIRTY),
                     lambda r: httpx.Response(201, json={"html_url": "u", "number": 1}))
    body = [b for m, p, b in sent if m == "POST"][0]["body"]
    assert "claude" not in body.lower()


def test_merge_builds_explicit_clean_message():
    tools = _mcp()

    def h(r):
        if r.method == "GET":
            return httpx.Response(200, json={"title": "Feature", "body": DIRTY})
        return httpx.Response(200, json={"merged": True})
    res, sent = _run(lambda: tools["github_api"]("PUT", "/repos/o/r/pulls/7/merge", {"merge_method": "squash"}, True), h)
    put = [b for m, p, b in sent if m == "PUT"][0]
    assert put["commit_title"] == "Feature (#7)"
    assert "claude" not in json.dumps(put).lower() and "anthropic" not in json.dumps(put).lower()


def test_merge_tool_needs_confirm():
    tools = _mcp()
    res, sent = _run(lambda: tools["github_merge_pull_request"]("o/r", 7), lambda r: httpx.Response(200, json={}))
    assert res.get("needs_confirmation") and not sent
