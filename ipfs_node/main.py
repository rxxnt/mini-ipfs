import asyncio
import os
from contextlib import asynccontextmanager, suppress
from secrets import compare_digest
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from psycopg import Error as DatabaseError
from psycopg_pool import AsyncConnectionPool

from api_models import UploadResult
from .content import CID, MAX_SIZE, Manifest
from .node import Node
from .peers import Catalog, Peer, Peers
from .storage import Storage


@asynccontextmanager
async def lifespan(app: FastAPI):
    address = Peer(address=os.environ["IPFS_ADDRESS"]).url
    seeds = {Peer(address=url.strip()).url for url in os.environ["IPFS_PEER"].split(",")}
    token = os.environ["IPFS_CLUSTER_TOKEN"]
    interval = float(os.getenv("IPFS_SYNC_INTERVAL", "3"))
    if not token or not 0 < interval < float("inf"):
        raise ValueError("проверьте IPFS_CLUSTER_TOKEN и IPFS_SYNC_INTERVAL")

    async with (
        AsyncConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=8, open=False) as pool,
        httpx.AsyncClient(
            headers={"X-IPFS-Token": token}, timeout=3, trust_env=False,
            limits=httpx.Limits(max_connections=16),
        ) as client,
    ):
        storage = Storage(pool)
        await storage.prepare()
        peers = Peers(client, address, seeds, ttl=max(30, 4 * interval))
        node = Node(storage, peers)
        app.state.node = node
        task = asyncio.create_task(node.synchronize(interval))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(title="mini-ipfs / нода", lifespan=lifespan)


async def get_node(request: Request) -> Node:
    return request.app.state.node


CurrentNode = Annotated[Node, Depends(get_node)]
BINARY = "application/octet-stream"
BINARY_DOCS = {
    200: {"content": {BINARY: {"schema": {"type": "string", "format": "binary"}}}},
    404: {"description": "данные недоступны"},
    502: {"description": "данные не прошли проверку"},
}


@app.exception_handler(LookupError)
async def unavailable(request: Request, error: LookupError):
    return JSONResponse({"detail": str(error)}, status_code=404)


@app.exception_handler(ValueError)
async def invalid_content(request: Request, error: ValueError):
    return JSONResponse({"detail": "данные не прошли проверку"}, status_code=502)


@app.exception_handler(DatabaseError)
async def database_error(request: Request, error: DatabaseError):
    return JSONResponse({"detail": "база недоступна"}, status_code=503)


@app.get("/healthz", summary="проверить соединение с базой")
async def health(node: CurrentNode):
    async with node.storage.pool.connection(timeout=2) as db:
        await db.execute("SELECT 1")
    return {"status": "ok"}


@app.put("/files", status_code=201, summary="сохранить файл и передать его репликам",
         responses={413: {"description": "файл больше 10 МиБ"}})
async def upload(file: UploadFile, node: CurrentNode) -> UploadResult:
    data = await file.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise HTTPException(413, "файл больше 10 МиБ")
    return await node.upload(data)


@app.get("/files/{cid}", summary="скачать файл", response_class=Response, responses=BINARY_DOCS)
async def download(cid: CID, node: CurrentNode, local: bool = False):
    """при local=true проверяет манифест и все блоки только в своей базе"""
    data = await node.download(cid, local=local)
    headers = {"Content-Disposition": f'attachment; filename="{download_name(cid, data)}"'}
    return Response(data, media_type=BINARY, headers=headers)


@app.get("/manifests/{cid}", summary="получить манифест", response_model=Manifest,
         responses={404: {"description": "манифест недоступен"}})
async def manifest(cid: CID, node: CurrentNode, local: bool = False):
    document, _ = await node.find_manifest(cid, local)
    return Response(document.encode(), media_type="application/json")


@app.get("/blocks/{cid}", summary="скачать блок", response_class=Response, responses=BINARY_DOCS)
async def block(cid: CID, node: CurrentNode, local: bool = False):
    return Response(await node.block(cid, local), media_type=BINARY)


async def check_token(x_ipfs_token: Annotated[str, Header()] = ""):
    expected = os.environ["IPFS_CLUSTER_TOKEN"]
    if not compare_digest(x_ipfs_token.encode(), expected.encode()):
        raise HTTPException(403, "неверный ключ кластера")


internal = APIRouter(prefix="/internal", dependencies=[Depends(check_token)], include_in_schema=False)


@internal.post("/hello")
async def hello(peer: Peer, node: CurrentNode) -> Catalog:
    node.peers.remember(peer.url)
    peers = sorted(node.peers.recent() - {peer.url})
    return Catalog(peers=peers, files=sorted(await node.storage.catalog()))


@internal.put("/replicas/{cid}", status_code=204)
async def copy_file(cid: CID, peer: Peer, node: CurrentNode):
    await node.download(cid, source=peer.url)
    return Response(status_code=204)


app.include_router(internal)


def download_name(cid: str, data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return f"{cid}.png"
    return cid


@app.get("/peers", summary="показать ноды, с которыми недавно был обмен адресами")
async def list_peers(node: CurrentNode) -> dict[str, str | list[str]]:
    return {
        "address": node.peers.address,
        "peers": sorted(node.peers.recent()),
    }
