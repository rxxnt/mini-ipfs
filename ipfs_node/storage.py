from psycopg_pool import AsyncConnectionPool


class Storage:
    def __init__(self, pool: AsyncConnectionPool):
        self.pool = pool

    async def prepare(self):
        async with self.pool.connection() as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS blocks (
                    cid text PRIMARY KEY,
                    payload bytea NOT NULL,
                    CHECK (cid = encode(sha256(payload), 'hex'))
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS manifests (
                    cid text PRIMARY KEY,
                    payload bytea NOT NULL,
                    CHECK (cid = encode(sha256(payload), 'hex'))
                )
            """)

    async def save(self, blocks: dict[str, bytes], manifest: tuple[str, bytes] | None = None):
        async with self.pool.connection() as db:
            if blocks:
                async with db.cursor() as cursor:
                    await cursor.executemany(
                        """INSERT INTO blocks (cid, payload) VALUES (%s, %s)
                           ON CONFLICT (cid) DO NOTHING""",
                        sorted(blocks.items()),
                    )
            if manifest is not None:
                await db.execute(
                    """INSERT INTO manifests (cid, payload) VALUES (%s, %s)
                       ON CONFLICT (cid) DO NOTHING""",
                    manifest,
                )

    async def get_manifest(self, cid: str) -> bytes | None:
        async with self.pool.connection() as db:
            cursor = await db.execute("SELECT payload FROM manifests WHERE cid = %s", (cid,))
            row = await cursor.fetchone()
            return row[0] if row else None

    async def get_blocks(self, cids: set[str]) -> dict[str, bytes]:
        if not cids:
            return {}
        async with self.pool.connection() as db:
            cursor = await db.execute(
                "SELECT cid, payload FROM blocks WHERE cid = ANY(%s)", (list(cids),)
            )
            return dict(await cursor.fetchall())

    async def catalog(self) -> set[str]:
        async with self.pool.connection() as db:
            cursor = await db.execute("SELECT cid FROM manifests")
            return {cid for (cid,) in await cursor.fetchall()}
