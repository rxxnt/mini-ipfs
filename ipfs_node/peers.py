import asyncio
from time import monotonic

import httpx
from pydantic import AnyHttpUrl, BaseModel, ValidationError

from .content import CID, digest


class Peer(BaseModel):
    address: AnyHttpUrl

    @property
    def url(self) -> str:
        return str(self.address).rstrip("/")


class Catalog(BaseModel):
    peers: list[AnyHttpUrl]
    files: list[CID]


class Peers:
    def __init__(self, client: httpx.AsyncClient, address: str, seeds: set[str], ttl: float):
        self.client = client
        self.address = address
        self.seeds = seeds - {address}
        self.ttl = ttl
        self.last_seen: dict[str, float] = {}
        self.suggestions: set[str] = set()

    def remember(self, peer: str):
        if peer != self.address:
            self.last_seen[peer] = monotonic()

    def recent(self) -> set[str]:
        cutoff = monotonic() - self.ttl
        self.last_seen = {p: t for p, t in self.last_seen.items() if t >= cutoff}
        return set(self.last_seen)

    def known(self) -> set[str]:
        return self.seeds | self.recent()

    async def hello(self, peer: str) -> Catalog:
        response = await self.client.post(
            peer + "/internal/hello", json={"address": self.address}
        )
        response.raise_for_status()
        return Catalog.model_validate_json(response.content)

    async def discover(self) -> dict[str, str]:
        sources = {}
        suggestions = set()
        for peer in sorted(self.known() | self.suggestions):
            try:
                catalog = await self.hello(peer)
            except (httpx.HTTPError, ValidationError):
                continue
            self.remember(peer)
            suggestions.update(str(url).rstrip("/") for url in catalog.peers)
            for cid in catalog.files:
                sources[cid] = peer
        self.suggestions = suggestions - self.known() - {self.address}
        return sources

    async def fetch(self, kind: str, cid: str, source: str | None = None) -> bytes:
        addresses = sorted(self.known() - {source})
        if source:
            addresses.insert(0, source)
        for peer in addresses:
            try:
                response = await self.client.get(f"{peer}/{kind}/{cid}?local=true")
            except httpx.HTTPError:
                continue
            if response.status_code == 200 and digest(response.content) == cid:
                return response.content
        raise LookupError(f"не удалось найти {kind}/{cid}")

    async def notify(self, peer: str, cid: str) -> bool:
        try:
            response = await self.client.put(
                f"{peer}/internal/replicas/{cid}",
                json={"address": self.address},
                timeout=20,
            )
            return response.status_code == 204
        except httpx.HTTPError:
            return False

    async def replicate(self, cid: str) -> int:
        replies = await asyncio.gather(*(self.notify(peer, cid) for peer in self.known()))
        return sum(replies)
