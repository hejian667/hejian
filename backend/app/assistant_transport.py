"""HTTP transport for account-provided public model endpoints."""

import socket
from ipaddress import IPv6Address, ip_address, ip_network

import httpx

GLOBAL_IPV6_UNICAST = ip_network("2000::/3")


class PublicEndpointError(ValueError):
    pass


def _public_ip(address) -> bool:
    if isinstance(address, IPv6Address) and (
        address not in GLOBAL_IPV6_UNICAST or address.sixtofour is not None or address.teredo is not None
    ):
        return False
    return address.is_global and not (address.is_multicast or address.is_reserved)


def validate_public_endpoint(endpoint: str) -> httpx.URL:
    url = httpx.URL(endpoint)
    host = url.raw_host.decode("ascii").lower().rstrip(".")
    if url.scheme != "https" or not host or "%" in host or host == "localhost" or host.endswith(".localhost"):
        raise PublicEndpointError("请填写公网 HTTPS 模型地址")
    try:
        address = ip_address(host)
    except ValueError:
        return url
    if not _public_ip(address):
        raise PublicEndpointError("请填写公网 HTTPS 模型地址")
    return url


class PublicModelTransport(httpx.HTTPTransport):
    def __init__(self):
        super().__init__(trust_env=False, limits=httpx.Limits(max_keepalive_connections=0))

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = validate_public_endpoint(str(request.url))
        host = url.raw_host.decode("ascii").rstrip(".")
        try:
            records = socket.getaddrinfo(host, url.port or 443, type=socket.SOCK_STREAM)
        except OSError as error:
            raise httpx.ConnectError("无法解析模型服务域名", request=request) from error
        addresses = [ip_address(record[4][0]) for record in records]
        if not addresses or any(not _public_ip(address) for address in addresses):
            raise PublicEndpointError("模型服务地址须解析到公网 IP")

        # 使用已校验的 IP 建立连接，保留原域名的 HTTP Host、TLS SNI 与证书校验。
        address = next((item for item in addresses if item.version == 4), addresses[0])
        pinned = httpx.Request(
            request.method, url.copy_with(host=address.compressed), headers=request.headers,
            stream=request.stream, extensions={**request.extensions, "sni_hostname": host},
        )
        return super().handle_request(pinned)
