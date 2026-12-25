from pydantic import BaseModel, Field


class UploadResult(BaseModel):
    cid: str = Field(pattern=r"^[a-f0-9]{64}$", description="хеш манифеста")
    size: int = Field(ge=0, description="размер файла в байтах")
    replicas: int = Field(ge=0, description="сколько других нод подтвердили запись")
