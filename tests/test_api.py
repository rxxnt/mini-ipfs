from unittest.mock import AsyncMock

from ipfs_node.main import download_name
from ipfs_node.peers import Peers
from uploader.main import make_png


def test_peers_show_recent_contacts_only(monkeypatch):
    clock = 100
    monkeypatch.setattr("ipfs_node.peers.monotonic", lambda: clock)
    peers = Peers(AsyncMock(), "http://one", {"http://two"}, ttl=30)
    assert peers.recent() == set()
    peers.remember("http://one")
    peers.remember("http://three")
    assert peers.recent() == {"http://three"}
    clock += 31
    assert peers.recent() == set()
    assert peers.known() == {"http://two"}


def test_download_name_uses_png_extension_only_for_png():
    cid = "a" * 64
    assert download_name(cid, make_png()) == f"{cid}.png"
    assert download_name(cid, b"example") == cid
