import os
from io import BytesIO
from random import choice

import httpx
from fastapi import FastAPI, HTTPException
from PIL import Image, ImageDraw
from pydantic import ValidationError

from api_models import UploadResult

app = FastAPI(title="mini-ipfs / загрузчик")
NODE = os.getenv("IPFS_NODE_URL", "http://ipfs-node-1:8000").rstrip("/")


def make_png() -> bytes:
    colors = ["#184036", "#ECAF42", "#E46B4B", "#F8EDD7"]
    image = Image.new("RGB", (480, 320))
    draw = ImageDraw.Draw(image)
    for y in range(0, 320, 40):
        for x in range(0, 480, 40):
            draw.rectangle((x, y, x + 39, y + 39), fill=choice(colors))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@app.get("/healthz", summary="проверить загрузчик")
def health():
    return {"status": "ok"}


@app.post("/uploads", status_code=201, summary="создать картинку и загрузить ее на ноду",
          responses={502: {"description": "нода не приняла файл"}})
async def upload() -> UploadResult:
    files = {"file": ("tiles.png", make_png(), "image/png")}
    try:
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            response = await client.put(NODE + "/files", files=files)
            response.raise_for_status()
            return UploadResult.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as error:
        raise HTTPException(502, "не удалось загрузить картинку") from error
