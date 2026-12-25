import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from ipfs_node.content import digest, split_file
from ipfs_node.node import Node
from ipfs_node.peers import Peers
from ipfs_node.storage import Storage


def test_candidate_must_answer_before_becoming_a_peer():
    calls = []

    def respond(request):
        calls.append(request.url.host)
        if request.url.host == "two":
            return httpx.Response(200, json={
                "peers": ["http://one", "http://three", "http://offline"],
                "files": [],
            })
        if request.url.host == "offline":
            raise httpx.ConnectError("offline")
        return httpx.Response(200, json={"peers": [], "files": ["a" * 64]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            peers = Peers(client, "http://one", {"http://two"}, ttl=30)
            assert await peers.discover() == {}
            assert peers.recent() == {"http://two"}
            assert await peers.discover() == {"a" * 64: "http://three"}
            assert peers.recent() == {"http://two", "http://three"}

    asyncio.run(run())
    assert "one" not in calls
    assert "offline" in calls


def test_local_download_never_repairs_missing_data():
    async def run():
        manifest, _ = split_file(b"missing")
        raw = manifest.encode()
        storage = AsyncMock(spec=Storage)
        storage.get_manifest.return_value = raw
        storage.get_blocks.return_value = {}
        peers = AsyncMock(spec=Peers)
        with pytest.raises(LookupError):
            await Node(storage, peers).download(digest(raw), local=True)
        peers.fetch.assert_not_awaited()
        storage.save.assert_not_awaited()

    asyncio.run(run())


def test_retry_missing_file_and_skip_known_file():
    async def run():
        manifest, blocks = split_file(b"recovered")
        raw = manifest.encode()
        cid = digest(raw)
        storage = AsyncMock(spec=Storage)
        storage.catalog.return_value = {"f" * 64}
        storage.get_manifest.return_value = None
        storage.get_blocks.return_value = {}
        peers = AsyncMock(spec=Peers)
        peers.discover.return_value = {cid: "http://two", "f" * 64: "http://two"}
        peers.fetch.side_effect = [raw, LookupError("offline"), raw, b"recovered"]
        node = Node(storage, peers)
        await node.sync_once()
        storage.save.assert_not_awaited()
        await node.sync_once()
        storage.save.assert_awaited_once_with(blocks, (cid, raw))
        assert storage.get_manifest.await_count == 2

    asyncio.run(run())
