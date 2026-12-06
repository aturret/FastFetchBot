import httpx
"""Tests for exception handling in packages/shared/fastfetchbot_shared/utils/network.py"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from fastfetchbot_shared.models.classes import NamedBytesIO


class TestDownloadFileByMetadataItem:
    @pytest.mark.asyncio
    async def test_success_returns_named_bytes_io(self):
        from fastfetchbot_shared.utils.network import download_file_by_metadata_item

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.content = b"fake image data"

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", return_value=mock_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            result = await download_file_by_metadata_item(
                url="https://example.com/image.jpg",
                data={"url": "https://example.com", "category": "twitter"},
            )

        assert isinstance(result, NamedBytesIO)
        assert result.name.endswith(".jpg")

    @pytest.mark.asyncio
    async def test_connect_timeout_is_retried(self):
        """A flaky TLS handshake is retried on a fresh connection, with a short connect timeout."""
        import httpcore
        from fastfetchbot_shared.utils import network

        attempts = []

        async def flaky_connect(self, host, port, **kwargs):
            attempts.append(host)
            if len(attempts) == 1:
                raise httpcore.ConnectTimeout("handshake timed out")
            return httpcore.AsyncMockStream(
                [b"HTTP/1.1 200 OK\r\n", b"Content-Length: 3\r\n\r\n", b"img"]
            )

        captured = {}
        real_client = httpx.AsyncClient

        def make_client(**kwargs):
            captured.update(kwargs)
            return real_client(**kwargs)

        with patch("httpcore._backends.auto.AutoBackend.connect_tcp", flaky_connect), \
             patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", side_effect=make_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            result = await network.download_file_by_metadata_item(
                url="https://cdn.example.com/a.jpeg",
                data={"url": "https://example.com", "category": "douyin"},
            )

        assert result.getvalue() == b"img"
        assert len(attempts) == 2
        assert captured["timeout"].connect == network.DOWNLOAD_CONNECT_TIMEOUT
        assert "transport" not in captured  # a custom transport would disable env proxies

    @pytest.mark.asyncio
    async def test_connect_errors_give_up_after_retries(self):
        from fastfetchbot_shared.utils import network

        attempts = []

        def handler(request):
            attempts.append(1)
            raise httpx.ConnectError("refused", request=request)

        real_client = httpx.AsyncClient

        def make_client(**kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)

        with patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", side_effect=make_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            with pytest.raises(httpx.ConnectError):
                await network.download_file_by_metadata_item(
                    url="https://cdn.example.com/a.jpeg",
                    data={"url": "https://example.com", "category": "douyin"},
                )
        assert len(attempts) == network.DOWNLOAD_CONNECT_RETRIES + 1

    @pytest.mark.asyncio
    async def test_env_proxy_and_no_proxy_are_honored(self, monkeypatch):
        from fastfetchbot_shared.utils import network

        monkeypatch.setenv("HTTPS_PROXY", "http://proxy.local:8080")
        monkeypatch.setenv("NO_PROXY", "direct.example.com")
        clients = []
        real_client = httpx.AsyncClient

        def make_client(**kwargs):
            client = real_client(**kwargs)
            clients.append(client)
            client.get = AsyncMock(return_value=httpx.Response(
                200, content=b"img", request=httpx.Request("GET", "https://cdn.example.com/a.jpeg")))
            return client

        with patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", side_effect=make_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            await network.download_file_by_metadata_item(
                url="https://cdn.example.com/a.jpeg",
                data={"url": "https://example.com", "category": "douyin"},
            )

        client = clients[0]
        proxied = client._transport_for_url(httpx.URL("https://cdn.example.com/a.jpeg"))
        direct = client._transport_for_url(httpx.URL("https://direct.example.com/a.jpeg"))
        assert proxied is not client._transport  # routed through the env proxy
        assert direct is client._transport  # NO_PROXY host connects directly

    @pytest.mark.asyncio
    async def test_network_error_raises(self):
        from fastfetchbot_shared.utils.network import download_file_by_metadata_item

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=ConnectionError("connection refused"))
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", return_value=mock_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            with pytest.raises(ConnectionError, match="connection refused"):
                await download_file_by_metadata_item(
                    url="https://example.com/image.jpg",
                    data={"url": "https://example.com", "category": "twitter"},
                )

    @pytest.mark.asyncio
    async def test_follows_redirect_to_the_real_file(self):
        """A play URL that 302s to the CDN must yield the video, not the redirect page."""
        from fastfetchbot_shared.utils import network

        def handler(request):
            if request.url.host == "aweme.snssdk.com":
                return httpx.Response(302, headers={"Location": "https://cdn.example.com/v/abc"},
                                      content=b"<html>redirect</html>")
            return httpx.Response(200, content=b"\x00" * 2048, headers={"Content-Type": "video/mp4"})

        real_client = httpx.AsyncClient

        def make_client(**kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_client(**kwargs)

        with patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", side_effect=make_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            result = await network.download_file_by_metadata_item(
                url="https://aweme.snssdk.com/aweme/v1/play/?video_id=v1",
                data={"url": "https://www.douyin.com/video/1", "category": "douyin"},
                file_format="mp4",
            )

        assert result.size == 2048
        assert result.name.endswith(".mp4")

    @pytest.mark.asyncio
    async def test_http_error_status_raises(self):
        from fastfetchbot_shared.utils import network

        real_client = httpx.AsyncClient

        def make_client(**kwargs):
            kwargs["transport"] = httpx.MockTransport(lambda r: httpx.Response(403, content=b"denied"))
            return real_client(**kwargs)

        with patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", side_effect=make_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            with pytest.raises(httpx.HTTPStatusError):
                await network.download_file_by_metadata_item(
                    url="https://cdn.example.com/a.jpeg",
                    data={"url": "https://example.com", "category": "douyin"},
                )

    @pytest.mark.asyncio
    async def test_redirect_follows_location(self):
        from fastfetchbot_shared.utils.network import download_file_by_metadata_item

        mock_response = MagicMock()
        mock_response.status_code = 302
        mock_response.headers = {"Location": "https://cdn.example.com/real.jpg"}
        mock_response.content = b"redirected content"

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("fastfetchbot_shared.utils.network.httpx.AsyncClient", return_value=mock_client), \
             patch("fastfetchbot_shared.utils.network.get_random_user_agent", return_value="TestAgent"):
            result = await download_file_by_metadata_item(
                url="https://example.com/image.jpg",
                data={"url": "https://example.com", "category": "twitter"},
            )

        assert isinstance(result, NamedBytesIO)


class TestGetResponseJson:
    @pytest.mark.asyncio
    async def test_exception_returns_none_and_logs(self):
        from fastfetchbot_shared.utils.network import get_response_json

        with patch(
            "fastfetchbot_shared.utils.network.get_response",
            new_callable=AsyncMock,
            side_effect=ConnectionError("timeout"),
        ):
            result = await get_response_json("https://example.com/api")

        assert result is None

    @pytest.mark.asyncio
    async def test_json_decode_error_returns_none(self):
        from fastfetchbot_shared.utils.network import get_response_json

        mock_response = MagicMock()
        mock_response.json.side_effect = ValueError("invalid json")

        with patch(
            "fastfetchbot_shared.utils.network.get_response",
            new_callable=AsyncMock,
            return_value=mock_response,
        ):
            result = await get_response_json("https://example.com/api")

        assert result is None
