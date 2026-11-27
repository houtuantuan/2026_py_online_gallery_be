from http.client import HTTPException as UpstreamHTTPError, HTTPSConnection
from ipaddress import ip_address
from os import getenv
import socket
import ssl
from time import monotonic
from urllib.parse import urljoin, urlsplit, urlunsplit

import certifi
from fastapi import HTTPException

MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
REDIRECTS = {301, 302, 303, 307, 308}


def fetch_image(url: str) -> tuple[bytes, str]:
    return _request_image(url, check_only=False)


def image_available(url: str) -> bool | None:
    """Return None if the host did not give a definitive answer."""
    try:
        _request_image(url, check_only=True)
    except HTTPException as error:
        if error.status_code in (404, 410, 415):
            return False
        return None
    return True


def _request_image(url: str, *, check_only: bool) -> tuple[bytes, str]:
    allowed_hosts = {
        host.strip().lower()
        for host in getenv("IMAGE_HOSTS", "images.metmuseum.org").split(",")
        if host.strip()
    }
    deadline = monotonic() + 10
    context = ssl.create_default_context(cafile=certifi.where())
    for _ in range(4):
        try:
            target = urlsplit(url)
            host = target.hostname
            valid = (
                target.scheme == "https" and host in allowed_hosts
                and target.username is None and target.port in (None, 443)
                and not any(ord(char) <= 32 or ord(char) == 127 for char in url)
            )
        except ValueError:
            valid = False
        if not valid:
            raise HTTPException(400, "Image URL must use an allowed HTTPS host")

        connection = HTTPSConnection(host, context=context)
        try:
            addresses = [
                ip_address(entry[4][0])
                for entry in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            ]
            if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
                raise HTTPException(400, "Image host must resolve to public addresses")

            # Connect to a checked IP while verifying TLS against the original hostname.
            address = str(addresses[0])
            with socket.create_connection((address, 443), timeout=remaining(deadline)) as raw:
                raw.settimeout(remaining(deadline))
                with context.wrap_socket(raw, server_hostname=host) as secure:
                    connection.sock = secure
                    path = urlunsplit(("", "", target.path or "/", target.query, ""))
                    method = "HEAD" if check_only else "GET"
                    connection.request(method, path, headers={"Accept": "image/*"})
                    secure.settimeout(remaining(deadline))
                    response = connection.getresponse()
                    if response.status in REDIRECTS and response.getheader("Location"):
                        url = urljoin(url, response.getheader("Location"))
                        continue

                    image_type = response.headers.get_content_type()
                    if check_only:
                        if response.status in (404, 410):
                            raise HTTPException(response.status, "Image no longer available")
                        if response.status == 200:
                            if image_type not in IMAGE_TYPES or response.getheader("Content-Length") == "0":
                                raise HTTPException(415, "Upstream did not return an image")
                            return b"", image_type
                    if response.status != 200 or image_type not in IMAGE_TYPES:
                        raise HTTPException(502, "Upstream did not return a supported image")

                    image = bytearray()
                    while True:
                        remaining(deadline)
                        chunk = response.read1(65536)
                        if not chunk:
                            break
                        image.extend(chunk)
                        if len(image) > MAX_IMAGE_BYTES:
                            raise HTTPException(502, "Upstream image is too large")
                    if not image:
                        raise HTTPException(502, "Upstream image is empty")
                    return bytes(image), image_type
        except TimeoutError:
            raise HTTPException(504, "Image host timed out") from None
        except (OSError, UpstreamHTTPError):
            raise HTTPException(502, "Could not fetch upstream image") from None
        finally:
            connection.close()
    raise HTTPException(502, "Too many image redirects")


def remaining(deadline: float) -> float:
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds
