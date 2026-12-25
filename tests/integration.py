import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
HTTP = build_opener(ProxyHandler({}))


def request(url, method="GET", body=None, headers=None):
    req = Request(url, data=body, headers=headers or {}, method=method)
    with HTTP.open(req, timeout=35) as response:
        return response.read()


def upload(url, data, filename="example.bin"):
    boundary = uuid4().hex
    start = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    )
    body = start.encode() + data + f"\r\n--{boundary}--\r\n".encode()
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    return json.loads(request(url + "/files", "PUT", body, headers))


def wait_for(url, timeout=45, ready=bool):
    deadline = monotonic() + timeout
    while True:
        try:
            body = request(url)
            if ready(body):
                return body
        except (URLError, TimeoutError):
            pass
        if monotonic() >= deadline:
            raise TimeoutError(f"не дождались ответа от {url}")
        sleep(0.5)


class Cluster:
    def __init__(self):
        self.name = "ipfs-test-" + uuid4().hex[:12]
        self.env = os.environ | {
            "IPFS_NODE_1_PORT": "0", "IPFS_NODE_2_PORT": "0",
            "IPFS_NODE_3_PORT": "0", "UPLOADER_PORT": "0", "IPFS_SYNC_INTERVAL": "1",
        }

    def compose(self, *args, capture=False, check=True, stdin=None):
        command = ["docker", "compose", "-p", self.name, "-f", "compose.yaml", "--profile", "extra"]
        result = subprocess.run(
            [*command, *args], env=self.env, cwd=ROOT, check=check,
            stdout=subprocess.PIPE if capture else None, input=stdin, text=True,
        )
        if capture:
            return result.stdout.strip()

    def start(self, *services):
        self.compose("up", "--build", "-d", "--wait", "--wait-timeout", "120", *services)

    def url(self, service):
        return "http://" + self.compose("port", service, "8000", capture=True)

    def inspect(self, db, cid):
        query = (ROOT / "inspect.sql").read_text(encoding="utf-8")
        rows = self.compose(
            "exec", "-T", db, "psql", "-XAt", "-U", "ipfs", "-d", "ipfs",
            "-v", "ON_ERROR_STOP=1", "-v", "cid=" + cid, stdin=query, capture=True,
        )
        return rows.splitlines()

    def stop(self, service):
        container = self.compose("ps", "-q", service, capture=True)
        if not container:
            raise RuntimeError(f"контейнер {service} не запущен")
        subprocess.run(["docker", "stop", container], check=True)


def check_replication(cluster):
    cluster.start("ipfs-node-1", "ipfs-node-2", "uploader")
    one = cluster.url("ipfs-node-1")
    two = cluster.url("ipfs-node-2")
    uploader = cluster.url("uploader")
    for url in (one, two, uploader):
        assert b"Swagger UI" in request(url + "/docs")
    image = json.loads(request(uploader + "/uploads", "POST"))
    png = request(f"{one}/files/{image['cid']}")
    assert png.startswith(b"\x89PNG\r\n\x1a\n") and len(png) == image["size"]

    data = b"A" * 131072 + b"end"
    result = upload(one, data)
    cid = result["cid"]
    assert result["replicas"] == 1, result
    cluster.stop("ipfs-node-1")
    assert request(f"{two}/files/{cid}") == data
    print("ok: вторая нода вернула все байты после остановки первой", flush=True)

    raw = request(f"{two}/manifests/{cid}?local=true")
    assert sha256(raw).hexdigest() == cid
    manifest = json.loads(raw)
    assert manifest["size"] == len(data) == result["size"]
    keys = manifest["chunks"]
    assert len(keys) == 3 and keys[0] == keys[1] != keys[2]
    for key in set(keys):
        block = request(f"{two}/blocks/{key}?local=true")
        assert sha256(block).hexdigest() == key
    expected = [
        f"1|{keys[0]}|65536|t|t",
        f"2|{keys[0]}|65536|t|t",
        f"3|{keys[2]}|3|t|t",
    ]
    assert cluster.inspect("postgres-2", cid) == expected
    print("ok: PostgreSQL подтвердил хеши манифеста и обоих блоков", flush=True)
    test = (ROOT / "tests/check_rollback.py").read_text(encoding="utf-8")
    cluster.compose("exec", "-T", "ipfs-node-2", "python", "-", stdin=test)
    print("ok: из-за неверного cid манифеста база откатила и вставку блока", flush=True)

    cluster.compose("stop", "ipfs-node-2", "postgres-2")
    cluster.start("ipfs-node-2")
    two = cluster.url("ipfs-node-2")
    assert request(f"{two}/files/{cid}") == data
    renamed = upload(two, data, filename="renamed.bin")
    assert renamed["cid"] == cid
    assert cluster.inspect("postgres-2", cid) == expected
    print("ok: файл сохранился после перезапуска ноды и базы", flush=True)
    return two, cid, data


def check_discovery(cluster, two, cid, data):
    cluster.start("ipfs-node-1")
    one = cluster.url("ipfs-node-1")
    before = json.loads(request(one + "/peers"))
    cluster.start("ipfs-node-3")
    three = cluster.url("ipfs-node-3")
    address = json.loads(request(three + "/peers"))["address"]
    assert address not in before["peers"]
    for url in (one, two):
        wait_for(url + "/peers", ready=lambda body: address in json.loads(body)["peers"])
    assert wait_for(f"{three}/files/{cid}?local=true") == data
    print("ok: обе ноды узнали третью, она сама скопировала старый файл", flush=True)

    changed = data[:-3] + b"End"
    other = upload(one, changed)
    assert other["cid"] != cid and other["replicas"] == 2, other
    assert request(f"{three}/files/{other['cid']}?local=true") == changed
    cluster.stop("ipfs-node-1")
    cluster.stop("ipfs-node-2")
    assert request(f"{three}/files/{cid}") == data
    assert request(f"{three}/files/{other['cid']}") == changed
    print("ok: третья нода отдала обе версии файла", flush=True)


def main():
    parser = argparse.ArgumentParser(description="проверка репликации в отдельном проекте")
    parser.add_argument("--discovery", action="store_true", help="подключить третью ноду")
    args = parser.parse_args()
    cluster = Cluster()
    try:
        subprocess.run(["docker", "info"], check=True, stdout=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.CalledProcessError):
        parser.exit(1, "для проверки запустите docker с плагином compose v2\n")
    try:
        two, cid, data = check_replication(cluster)
        if args.discovery:
            check_discovery(cluster, two, cid, data)
    except Exception:
        cluster.compose("logs", "--tail", "40", check=False)
        raise
    finally:
        cluster.compose("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
