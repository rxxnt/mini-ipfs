import asyncio
import logging

from psycopg import Error as DatabaseError

from api_models import UploadResult
from .content import Manifest, assemble, digest, split_file
from .peers import Peers
from .storage import Storage

log = logging.getLogger(__name__)


class Node:
    def __init__(self, storage: Storage, peers: Peers):
        self.storage = storage
        self.peers = peers

    async def upload(self, data: bytes) -> UploadResult:
        manifest, blocks = split_file(data)
        raw = manifest.encode()
        cid = digest(raw)
        await self.storage.save(blocks, (cid, raw))
        copies = await self.peers.replicate(cid)
        return UploadResult(cid=cid, size=len(data), replicas=copies)

    async def block(self, cid: str, local: bool) -> bytes:
        stored = await self.storage.get_blocks({cid})
        if cid in stored:
            if digest(stored[cid]) != cid:
                raise ValueError("хеш блока не совпал с cid")
            return stored[cid]
        if local:
            raise LookupError("в локальной базе нет такого блока")
        data = await self.peers.fetch("blocks", cid)
        await self.storage.save({cid: data})
        return data

    async def find_manifest(
        self, cid: str, local: bool = False, source: str | None = None
    ) -> tuple[Manifest, bool]:
        raw = await self.storage.get_manifest(cid)
        if raw is not None:
            return Manifest.parse(raw, cid), False
        if local:
            raise LookupError("в локальной базе нет такого манифеста")
        raw = await self.peers.fetch("manifests", cid, source)
        return Manifest.parse(raw, cid), True

    async def download(self, cid: str, source: str | None = None, *, local: bool = False) -> bytes:
        manifest, is_new = await self.find_manifest(cid, local, source)
        wanted = set(manifest.chunks)
        stored = await self.storage.get_blocks(wanted)
        missing = wanted - stored.keys()
        if local and missing:
            raise LookupError("в локальной базе не хватает блоков")

        fetched = {}
        for key in missing:
            fetched[key] = await self.peers.fetch("blocks", key, source)

        data = assemble(manifest, stored | fetched)
        if is_new or fetched:
            await self.storage.save(fetched, (cid, manifest.encode()))
        return data

    async def sync_once(self):
        sources = await self.peers.discover()
        local = await self.storage.catalog()
        for cid in sources.keys() - local:
            try:
                await self.download(cid, sources[cid])
            except (LookupError, ValueError) as error:
                log.warning("не удалось скопировать %s: %s", cid, error)

    async def synchronize(self, interval: float):
        while True:
            try:
                await self.sync_once()
            except DatabaseError:
                log.exception("не удалось прочитать или сохранить данные")
            await asyncio.sleep(interval)
