import json
from collections.abc import Iterator
from hashlib import sha256
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

CHUNK_SIZE = 64 * 1024
MAX_SIZE = 10 * 1024 * 1024
CID = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def chunks(data: bytes, step: int = CHUNK_SIZE) -> Iterator[bytes]:
    if step <= 0:
        raise ValueError("размер блока должен быть положительным")
    for start in range(0, len(data), step):
        yield data[start:start + step]


class Manifest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    chunks: list[CID] = Field(max_length=MAX_SIZE // CHUNK_SIZE)
    size: int = Field(ge=0, le=MAX_SIZE)

    def encode(self) -> bytes:
        text = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"))
        return text.encode("utf-8")

    @classmethod
    def parse(cls, raw: bytes, cid: str) -> "Manifest":
        if digest(raw) != cid:
            raise ValueError("хеш манифеста не совпал с cid")
        manifest = cls.model_validate_json(raw)
        count = (manifest.size + CHUNK_SIZE - 1) // CHUNK_SIZE
        if len(manifest.chunks) != count or manifest.encode() != raw:
            raise ValueError("ошибка в формате манифеста")
        return manifest


def split_file(data: bytes) -> tuple[Manifest, dict[str, bytes]]:
    order = []
    blocks = {}
    for chunk in chunks(data):
        cid = digest(chunk)
        order.append(cid)
        blocks[cid] = chunk
    return Manifest(chunks=order, size=len(data)), blocks


def assemble(manifest: Manifest, blocks: dict[str, bytes]) -> bytes:
    parts = []
    remaining = manifest.size
    for cid in manifest.chunks:
        block = blocks[cid]
        if len(block) != min(remaining, CHUNK_SIZE) or digest(block) != cid:
            raise ValueError("блок поврежден")
        parts.append(block)
        remaining -= len(block)
    if remaining:
        raise ValueError("размер файла не совпал с манифестом")
    return b"".join(parts)
