import asyncio
import os
import uuid
from typing import Optional

import aiofiles
import httpx

from lxml import etree
from fake_useragent import UserAgent
from playwright.async_api import async_playwright

from fastfetchbot_shared.models.classes import NamedBytesIO
from fastfetchbot_shared.config import settings
from fastfetchbot_shared.utils.image import check_image_type
from fastfetchbot_shared.utils.logger import logger

DOWNLOAD_CONNECT_TIMEOUT = 10
DOWNLOAD_CONNECT_RETRIES = 2


async def get_response(
        url: str, headers: dict = None, params: dict = None, client: httpx.AsyncClient = None
) -> httpx.Response:
    if headers is None:
        headers = HEADERS
    if client:
        resp = await client.get(
            url, headers=headers, params=params, timeout=settings.HTTP_REQUEST_TIMEOUT
        )
        return resp
    else:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                url, headers=headers, params=params, timeout=settings.HTTP_REQUEST_TIMEOUT
            )
            return resp


async def get_response_json(url: str, headers=None, client: httpx.AsyncClient = None) -> dict:
    try:
        response = await get_response(url, headers=headers, client=client)
        json_result = response.json()
    except Exception:
        logger.exception(f"Failed to get JSON response from {url}")
        json_result = None
    return json_result



async def get_selector(
        url: str, headers: dict, follow_redirects: bool = True
) -> etree.HTML:
    """
    A function to get etree.HTML selector according to url and headers.
    We can use this function to do additional parsing works.
    :param follow_redirects:
    :param url: the target webpage url
    :param headers: the headers of the request
    :return: the selector of the target webpage parsed by etree.HTML
    """
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            url,
            headers=headers,
            follow_redirects=follow_redirects,
            timeout=settings.HTTP_REQUEST_TIMEOUT,
        )
        if (
                resp.history
        ):  # if there is a redirect, the request will have a response chain
            logger.debug("Request was redirected")
            for h in resp.history:
                logger.debug(f"Redirect: {h.status_code} {h.url}")
                # if code is 302, do not follow the redirect
                if h.status_code == 302:
                    selector = await get_selector(
                        h.url, headers=headers, follow_redirects=False
                    )
                    return selector
            logger.debug(f"Final destination: {resp.status_code} {resp.url}")
        selector = etree.HTML(resp.text)  # the content of the final destination
        return selector


async def get_redirect_url(url: str, headers: Optional[dict] = None) -> str:
    if not headers:
        headers = HEADERS
    async with httpx.AsyncClient() as client:
        resp = await client.get(url, headers=headers, timeout=settings.HTTP_REQUEST_TIMEOUT)
        if resp.status_code == 302 or resp.status_code == 301:
            return resp.headers["Location"]
        else:
            return url


async def get_content_async(url):
    async with async_playwright() as p:
        browser = await p.firefox.launch()
        context = await browser.new_context(viewport={"width": 1920, "height": 1080})
        page = await context.new_page()

        async def scroll_to_end(page):
            # Scrolls to the bottom of the page
            await page.evaluate("""
                async () => {
                    const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
                    while (document.scrollingElement.scrollTop + window.innerHeight < document.scrollingElement.scrollHeight) {
                        document.scrollingElement.scrollTop += 100;  // Adjust the scroll amount
                        await delay(100);  // Adjust the delay time
                    }
                }
            """)

        async def wait_for_network_idle():
            async with page.expect_response("**/api/content") as response_info:
                response = await response_info.value
                if response.status == 200:
                    logger.debug("Content loaded")

        await page.goto(url)
        await wait_for_network_idle()
        await scroll_to_end(page)
        content = await page.content()
        await browser.close()
        return content


async def download_file_by_metadata_item(
        url: str,
        data: dict,
        file_name: str = None,
        file_format: str = None,
        headers: dict = None,
) -> NamedBytesIO:
    """
    A customized function to download a file from url and return a NamedBytesIO object.
    :param file_format:
    :param data:
    :param url:
    :param file_name:
    :param headers:
    :return:
    """
    try:
        if headers is None:
            headers = HEADERS
        headers["User-Agent"] = get_random_user_agent()
        headers["referer"] = data["url"]
        if data["category"] in ["reddit"]:
            headers["Accept"] = "image/avif,image/webp,*/*"
        # Media CDNs far from the server (e.g. Douyin's) sometimes fail the TLS
        # handshake; fail the connect fast and retry it on a new connection.
        # The retries are a loop rather than a custom transport so that the
        # client keeps honoring HTTP(S)_PROXY / NO_PROXY from the environment.
        # Play URLs (e.g. Douyin's aweme/v1/play) answer with a redirect to the
        # CDN; without following it the redirect page would be saved as the file.
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(settings.HTTP_REQUEST_TIMEOUT, connect=DOWNLOAD_CONNECT_TIMEOUT),
            follow_redirects=True,
        ) as client:
            for attempt in range(DOWNLOAD_CONNECT_RETRIES + 1):
                try:
                    response = await client.get(url=url, headers=headers)
                    break
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if attempt == DOWNLOAD_CONNECT_RETRIES:
                        raise
        if isinstance(response.status_code, int) and response.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"HTTP {response.status_code} for {url}", request=response.request, response=response
            )
        if isinstance(response.url, httpx.URL):
            url = str(response.url)  # final URL, for the file extension below
        file_data = response.content
        if file_name is None:
            file_format = file_format if file_format else url.split(".")[-1]
            file_name = "media-" + str(uuid.uuid1())[:8] + "." + file_format
        io_object = NamedBytesIO(file_data, name=file_name)
        return io_object
    except Exception:
        logger.exception(f"Failed to download {url}")
        raise


async def download_file_to_local(
        url: str,
        file_path: str = None,
        dir_path: str = settings.DOWNLOAD_DIR,
        file_name: str = "",
        headers: dict = None,
        referer: str = None,
) -> str:
    io_object = await download_file_by_metadata_item(url=url, data={}, file_name=file_name, headers=headers)
    ext = await check_image_type(io_object)
    io_object.seek(0)
    file_name = file_name + uuid.uuid4().hex + "." + ext
    logger.info(f"Downloading {file_name}")
    if file_path is None and dir_path is not None:
        file_path = os.path.join(dir_path, file_name)
    async with aiofiles.open(file_path, "wb") as f:
        await f.write(io_object.read())
    return file_path


def get_random_user_agent() -> str:
    ua = UserAgent()
    return ua.random


"""
default headers
"""

HEADERS = {
    "User-Agent": get_random_user_agent(),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
}
