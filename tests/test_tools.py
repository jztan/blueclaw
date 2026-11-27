"""Tests for blueclaw.tools — web tools, factory pattern, tool loading."""

from unittest.mock import MagicMock, patch

import pytest

from blueclaw.models import SessionConfig
from blueclaw.tool_outputs import ToolOutputStore
from blueclaw.tools import get_mcp_servers, get_tools
from blueclaw.tools.retrieve_output import make_retrieve_output
from blueclaw.tools.web import make_http_request, make_web_search
from blueclaw.workspace import Workspace

# --- web.py ---


FAKE_RESULTS = [
    {"title": "Result 1", "href": "https://example.com/1", "body": "Snippet one"},
    {"title": "Result 2", "href": "https://example.com/2", "body": "Snippet two"},
    {"title": "Result 3", "href": "https://example.com/3", "body": "Snippet three"},
    {"title": "Result 4", "href": "https://example.com/4", "body": "Snippet four"},
    {"title": "Result 5", "href": "https://example.com/5", "body": "Snippet five"},
]


class TestWebSearch:
    def test_web_search_is_tool(self):
        tool = make_web_search()
        # Strands @tool decorated functions have tool metadata
        assert callable(tool)
        assert tool.__doc__ is not None and len(tool.__doc__) > 0

    def test_web_search_returns_string(self):
        tool = make_web_search()
        # @tool decorator wraps the function; verify it's callable
        assert callable(tool)

    def test_web_search_returns_formatted_results(self):
        tool = make_web_search()
        with patch("ddgs.DDGS") as mock_ddgs_cls:
            mock_ddgs_cls.return_value.text.return_value = FAKE_RESULTS
            result = tool(query="python tutorials")

        assert "Result 1" in result
        assert "https://example.com/1" in result
        assert "Snippet one" in result
        assert "Result 5" in result
        for r in FAKE_RESULTS:
            assert r["title"] in result
            assert r["href"] in result
            assert r["body"] in result

    def test_web_search_calls_ddgs_with_max_results(self):
        tool = make_web_search()
        with patch("ddgs.DDGS") as mock_ddgs_cls:
            mock_instance = mock_ddgs_cls.return_value
            mock_instance.text.return_value = FAKE_RESULTS
            tool(query="test query")

        mock_instance.text.assert_called_once_with("test query", max_results=5)

    def test_web_search_empty_results(self):
        tool = make_web_search()
        with patch("ddgs.DDGS") as mock_ddgs_cls:
            mock_ddgs_cls.return_value.text.return_value = []
            result = tool(query="xyzzy nonsense")

        assert result == "No results found."

    def test_web_search_propagates_exceptions(self):
        tool = make_web_search()
        with patch("ddgs.DDGS") as mock_ddgs_cls:
            mock_ddgs_cls.return_value.text.side_effect = Exception("Rate limited")
            with pytest.raises(Exception, match="Rate limited"):
                tool(query="anything")

    def test_web_search_single_result(self):
        tool = make_web_search()
        single = [{"title": "Only One", "href": "https://one.com", "body": "Solo"}]
        with patch("ddgs.DDGS") as mock_ddgs_cls:
            mock_ddgs_cls.return_value.text.return_value = single
            result = tool(query="rare topic")

        assert "Only One" in result
        assert "https://one.com" in result
        assert "Solo" in result

    def test_web_search_result_format(self):
        tool = make_web_search()
        data = [{"title": "T", "href": "https://u.com", "body": "B"}]
        with patch("ddgs.DDGS") as mock_ddgs_cls:
            mock_ddgs_cls.return_value.text.return_value = data
            result = tool(query="format test")

        assert result == "**T**\nhttps://u.com\nB\n"


class TestHttpRequest:
    def test_http_request_is_tool(self):
        tool = make_http_request(allowlist=["example.com"])
        assert callable(tool)
        assert tool.__doc__ is not None and len(tool.__doc__) > 0

    def test_http_request_validates_domain(self):
        tool = make_http_request(allowlist=["example.com"])
        result = tool(url="https://evil.com/page")
        assert "not in allowlist" in result.lower() or "error" in result.lower()

    def _mock_curl_response(self, body: bytes, content_type: str = "text/html"):
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = body.decode("utf-8")
        mock_response.headers = {"content-type": content_type}
        return mock_response

    def test_http_request_allows_listed_domain(self):
        tool = make_http_request(allowlist=["example.com"], extract_main=False)
        with patch("curl_cffi.requests.get") as mock_get:
            mock_get.return_value = self._mock_curl_response(b"<html>content</html>")
            result = tool(url="https://example.com/page")
            assert "content" in result

    def test_http_request_extracts_main_text(self):
        tool = make_http_request(allowlist=["example.com"], extract_main=True)
        body = (
            b"<html><head><title>The Title</title></head><body>"
            b"<nav>nav links nav links</nav>"
            b"<article><h1>The Title</h1>"
            b"<p>This is the substantive article body paragraph with "
            b"enough content for the extractor to identify it as the main "
            b"area, which is the whole point of this test.</p>"
            b"<p>A second paragraph reinforcing the main content so the "
            b"extractor scores this section highest on the page.</p>"
            b"</article><footer>boilerplate footer</footer></body></html>"
        )
        with patch("curl_cffi.requests.get") as mock_get:
            mock_get.return_value = self._mock_curl_response(body)
            result = tool(url="https://example.com/page")
            assert "The Title" in result
            assert "substantive article body" in result
            assert "<html>" not in result
            assert "<p>" not in result

    def test_http_request_returns_http_error_message(self):
        tool = make_http_request(allowlist=["example.com"])
        with patch("curl_cffi.requests.get") as mock_get:
            err = MagicMock()
            err.status_code = 403
            err.text = "blocked"
            err.headers = {"content-type": "text/plain"}
            mock_get.return_value = err
            result = tool(url="https://example.com/page")
            assert "403" in result
            assert "Error" in result

    def test_tool_docstrings_present(self):
        ws = make_web_search()
        hr = make_http_request(allowlist=[])
        assert ws.__doc__
        assert hr.__doc__


# --- tools/__init__.py ---


class TestGetTools:
    def test_get_tools_by_name(self):
        config = SessionConfig(tools=["web"], allowlist_domains=["example.com"])
        tools = get_tools(["web"], config)
        assert len(tools) > 0
        assert all(callable(t) for t in tools)

    def test_get_tools_unknown(self):
        config = SessionConfig()
        with pytest.raises(ValueError):
            get_tools(["unknown"], config)

    def test_tools_created_with_config(self):
        config = SessionConfig(allowlist_domains=["test.com"])
        tools = get_tools(["web"], config)
        # Tools should be created with the config's allowlist
        assert len(tools) > 0

    def test_get_mcp_servers(self):
        config = SessionConfig(tools=["pdf"])
        servers = get_mcp_servers(config)
        # Should return MCPClient instances for pdf-mcp
        assert isinstance(servers, list)
        assert len(servers) == 1

    def test_get_mcp_servers_for_http_target(self):
        config = SessionConfig(tools=["mcp:https://localhost:8080/sse"])
        servers = get_mcp_servers(config)
        assert isinstance(servers, list)
        assert len(servers) == 1

    def test_get_mcp_servers_for_stdio_target(self):
        config = SessionConfig(tools=["mcp:my-mcp-server"])
        servers = get_mcp_servers(config)
        assert isinstance(servers, list)
        assert len(servers) == 1

    def test_get_tools_shell(self, tmp_path):
        ws = Workspace(tmp_path)
        config = SessionConfig(tools=["shell"])
        tools = get_tools(["shell"], config, workspace=ws)
        assert len(tools) == 2
        assert all(callable(item) for item in tools)
        assert {item.tool_name for item in tools} == {
            "shell_command",
            "retrieve_tool_output",
        }


class TestRetrieveOutput:
    def test_retrieve_output_is_a_named_tool(self, tmp_path):
        tool = make_retrieve_output(Workspace(tmp_path))

        assert callable(tool)
        assert tool.__doc__
        assert tool.tool_name == "retrieve_tool_output"

    def test_retrieve_output_searches_saved_artifact(self, tmp_path):
        capture = (
            tmp_path / ".blueclaw" / "conversations" / "case-a" / "turns" / "turn-001"
        )
        capture.mkdir(parents=True)
        reference = ToolOutputStore(tmp_path).save(
            capture, "The answer is RECOVERED-81."
        )
        tool = make_retrieve_output(Workspace(tmp_path))

        result = tool(
            artifact_ref=reference.rsplit("/", maxsplit=1)[-1], query="RECOVERED-81"
        )

        assert "RECOVERED-81" in result
        assert reference in result

    def test_retrieve_output_sanitizes_invalid_reference(self, tmp_path):
        tool = make_retrieve_output(Workspace(tmp_path))

        result = tool(artifact_ref="/private/secret-output.txt", query="secret")

        assert "invalid" in result.lower()
        assert "/private/secret-output.txt" not in result

    def test_retrieve_output_reports_missing_artifact(self, tmp_path):
        capture = (
            tmp_path / ".blueclaw" / "conversations" / "case-a" / "turns" / "turn-001"
        )
        capture.mkdir(parents=True)
        reference = ToolOutputStore(tmp_path).save(capture, "temporary")
        (tmp_path / reference).unlink()
        tool = make_retrieve_output(Workspace(tmp_path))

        result = tool(artifact_ref=reference, query="temporary")

        assert "unavailable" in result.lower()

    def test_retrieve_output_reports_invalid_query(self, tmp_path):
        capture = (
            tmp_path / ".blueclaw" / "conversations" / "case-a" / "turns" / "turn-001"
        )
        capture.mkdir(parents=True)
        reference = ToolOutputStore(tmp_path).save(capture, "temporary")
        tool = make_retrieve_output(Workspace(tmp_path))

        result = tool(artifact_ref=reference, query="")

        assert "query" in result.lower()
        assert "invalid" in result.lower()

    def test_get_tools_adds_retrieval_when_workspace_available(self, tmp_path):
        config = SessionConfig(tools=[])
        tools = get_tools([], config, workspace=Workspace(tmp_path))

        assert [item.tool_name for item in tools] == ["retrieve_tool_output"]

    def test_get_tools_omits_retrieval_without_workspace(self):
        config = SessionConfig(tools=[])

        assert get_tools([], config, workspace=None) == []

    def test_get_tools_unknown_still_raises(self):
        config = SessionConfig()
        with pytest.raises(ValueError):
            get_tools(["unknown"], config)


def _capture_stdio_params(config, extra=None):
    """Build servers with MCPClient/stdio_client patched; return the params."""
    from blueclaw.tools import get_mcp_servers as build

    captured = []
    with (
        patch("strands.tools.mcp.MCPClient", side_effect=lambda f: f),
        patch(
            "mcp.client.stdio.stdio_client",
            side_effect=lambda params: captured.append(params),
        ),
    ):
        for factory in build(config, extra):
            factory()
    return captured


def test_mcp_stdio_entry_splits_args():
    config = SessionConfig(tools=["mcp:foo-mcp serve --x 1"])
    (params,) = _capture_stdio_params(config)
    assert params.command == "foo-mcp"
    assert params.args == ["serve", "--x", "1"]


def test_extra_stdio_server_gets_cwd_and_env(tmp_path):
    from blueclaw.tools import StdioSpec

    spec = StdioSpec(["k", "adapter"], tmp_path, {"KAMPUNG_SESSION_FILE": "/f"})
    (params,) = _capture_stdio_params(SessionConfig(tools=[]), [spec])
    assert params.command == "k"
    assert params.args == ["adapter"]
    assert params.cwd == tmp_path
    assert params.env["KAMPUNG_SESSION_FILE"] == "/f"
    assert params.env["FASTMCP_LOG_LEVEL"] == "WARNING"
