import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from ipfs_node.content import CHUNK_SIZE, digest, split_file
from ipfs_node.node import Node
from ipfs_node.peers import Peers
from ipfs_node.storage import Storage


def test_only_missing_blocks_cross_the_network():
    first = b"A" * CHUNK_SIZE
    data = first + first + b"end"
    manifest, _ = split_file(data)
    raw = manifest.encode()
    cid = digest(raw)
    calls = []

    def respond(request):
        calls.append(str(request.url))
        if request.url.path == f"/manifests/{cid}":
            return httpx.Response(200, content=raw)
        return httpx.Response(200, content=b"end")

    async def run():
        storage = AsyncMock(spec=Storage)
        storage.get_manifest.return_value = None
        storage.get_blocks.return_value = {digest(first): first}
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            peers = Peers(client, "http://two", {"http://one"}, ttl=30)
            assert await Node(storage, peers).download(cid) == data
        storage.save.assert_awaited_once_with({digest(b"end"): b"end"}, (cid, raw))

    asyncio.run(run())
    assert calls == [
        f"http://one/manifests/{cid}?local=true",
        f"http://one/blocks/{digest(b'end')}?local=true",
    ]


def test_no_replication_loop_or_corrupt_cache():
    async def run():
        storage = AsyncMock(spec=Storage)
        storage.get_blocks.return_value = {}
        wrong = httpx.MockTransport(lambda request: httpx.Response(200, content=b"bad"))
        async with httpx.AsyncClient(transport=wrong) as client:
            peers = Peers(client, "http://two", {"http://one"}, ttl=30)
            node = Node(storage, peers)
            with pytest.raises(LookupError):
                await node.block(digest(b"abc"), local=True)
            with pytest.raises(LookupError):
                await node.block(digest(b"abc"), local=False)
        storage.save.assert_not_awaited()

    asyncio.run(run())
