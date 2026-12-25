import asyncio
import os

from psycopg.errors import CheckViolation
from psycopg_pool import AsyncConnectionPool

from ipfs_node.content import digest, split_file
from ipfs_node.storage import Storage


async def check_rollback():
    async with AsyncConnectionPool(os.environ["DATABASE_URL"], open=False) as pool:
        storage = Storage(pool)
        manifest, blocks = split_file(os.urandom(64))
        raw = manifest.encode()
        wrong_cid = digest(raw + b"!")
        assert not await storage.get_blocks(set(blocks))
        try:
            await storage.save(blocks, (wrong_cid, raw))
        except CheckViolation as error:
            assert error.diag.table_name == "manifests"
        else:
            raise AssertionError("incorrect manifest accepted")
        assert not await storage.get_blocks(set(blocks))
        assert await storage.get_manifest(wrong_cid) is None


if __name__ == "__main__":
    asyncio.run(check_rollback())
