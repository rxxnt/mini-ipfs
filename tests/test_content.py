import pytest

from ipfs_node.content import CHUNK_SIZE, Manifest, assemble, chunks, digest, split_file


@pytest.mark.parametrize(("data", "expected"), [
    (b"", []),
    (b"ab", [b"ab"]),
    (b"abcdef", [b"abc", b"def"]),
    (b"abcdefg", [b"abc", b"def", b"g"]),
])
def test_chunk_boundaries(data, expected):
    assert list(chunks(data, 3)) == expected


def test_invalid_step():
    with pytest.raises(ValueError):
        list(chunks(b"abc", 0))


def test_sha256_of_abc():
    assert digest(b"abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_empty_file():
    manifest, blocks = split_file(b"")
    assert manifest.encode() == b'{"chunks":[],"size":0}'
    assert assemble(manifest, blocks) == b""


def test_repeated_block():
    first = b"A" * CHUNK_SIZE
    data = first + first + b"end"
    manifest, blocks = split_file(data)
    assert manifest.chunks == [digest(first), digest(first), digest(b"end")]
    assert len(blocks) == 2
    assert assemble(manifest, dict(reversed(blocks.items()))) == data


def test_change_one_byte():
    prefix = b"A" * (2 * CHUNK_SIZE)
    before, _ = split_file(prefix + b"end")
    after, _ = split_file(prefix + b"End")
    assert before.chunks[:2] == after.chunks[:2]
    assert before.chunks[2] != after.chunks[2]
    assert digest(before.encode()) != digest(after.encode())


def test_wrong_block_order_matters():
    left, right = b"x" * CHUNK_SIZE, b"y" * CHUNK_SIZE
    first, blocks = split_file(left + right)
    second, _ = split_file(right + left)
    assert digest(first.encode()) != digest(second.encode())
    assert assemble(second, blocks) == right + left


def test_missing_or_damaged_block():
    manifest, blocks = split_file(b"abc")
    with pytest.raises(KeyError):
        assemble(manifest, {})
    blocks[manifest.chunks[0]] = b"abd"
    with pytest.raises(ValueError):
        assemble(manifest, blocks)


def test_wrong_manifest_hash():
    raw = b'{"chunks":[],"size":0}'
    with pytest.raises(ValueError):
        Manifest.parse(raw, digest(b"xyz"))


@pytest.mark.parametrize("raw", [b'{"chunks":[],"size":1}', b'{"size":0,"chunks":[]}'])
def test_invalid_manifest_even_with_matching_hash(raw):
    with pytest.raises(ValueError):
        Manifest.parse(raw, digest(raw))
