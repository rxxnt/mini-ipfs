# как проверить оба дополнительных задания в powershell

откройте powershell в папке с compose.yaml и выполняйте команды в одном окне. нужны docker с compose v2, свободные порты 8001, 8002, 8003, 8010 и curl.exe

## перед показом

если этот проект уже работает, остановите его в прежнем окне командой `docker compose --profile extra down`. тома сохранятся

для чистого опыта дайте проекту новое имя. так у третьей ноды будет пустая база, даже если вы уже проводили опыт. выполните этот блок один раз до загрузки файла

```powershell
$env:COMPOSE_PROJECT_NAME = 'ipfs-show-' + (Get-Date -Format yyyyMMddHHmmss)
$env:COMPOSE_PROJECT_NAME
docker compose --profile extra build
docker compose up -d --wait
docker compose ps
$one = 'http://127.0.0.1:8001'
$two = 'http://127.0.0.1:8002'
$three = 'http://127.0.0.1:8003'
```

пока работают пять контейнеров. подготовка образа для третьей ноды ее не запускает. запишите имя проекта, если потом планируете вернуться к тем же томам

## 1. что хранит postgresql

создайте файл из двух одинаковых частей по 65 536 байт и окончания `end`. загрузите его на первую ноду

```powershell
$bytes = [Text.Encoding]::ASCII.GetBytes(('A' * 131072) + 'end')
[IO.File]::WriteAllBytes("$PWD\sample.bin", $bytes)
$r = curl.exe -fsS -X PUT -F "file=@sample.bin" "$one/files" | ConvertFrom-Json
$r
$cid = $r.cid
```

проверьте размер 131075, начало cid `2de6b78c` и `replicas = 1`. если подтверждения нет, проверьте `docker compose ps` и повторите загрузку при двух работающих нодах

посмотрите манифест и таблицы второй ноды

```powershell
(Invoke-RestMethod "$two/manifests/${cid}?local=true").chunks
docker compose exec -T postgres-2 psql -U ipfs -d ipfs -c "\d blocks"
docker compose exec -T postgres-2 psql -U ipfs -d ipfs -c "\d manifests"
Get-Content -Raw inspect.sql | docker compose exec -T postgres-2 psql -U ipfs -d ipfs -v cid=$cid
```

[запрос](inspect.sql) берет из базы манифест по cid, читает список `chunks` и ищет байты каждой части. первые два адреса одинаковы. в выводе будут полные хеши, здесь они сокращены

| pos | block_cid | bytes | block_ok | manifest_ok |
| --- | --- | --- | --- | --- |
| 1 | 156c3844 | 65536 | t | t |
| 2 | 156c3844 | 65536 | t | t |
| 3 | 361e48d0 | 3 | t | t |

`t` означает, что postgresql заново вычислил sha-256 по байтам из таблицы и получил ожидаемый cid. в результате три позиции, в таблице два различных блока для этого файла. сравните с общим числом записей на чистой базе

```powershell
docker compose exec -T postgres-2 psql -U ipfs -c "SELECT count(*) FROM blocks"
docker compose exec -T postgres-2 psql -U ipfs -c "SELECT count(*) FROM manifests"
```

должно получиться 2 и 1. загрузите тот же файл второй раз, повторите запросы и сравните числа. другие файлы в этой же базе повлияют на общие счетчики

выключите первую ноду. пересоздайте контейнеры второй ноды и ее базы, оставив именованный том. проверьте все байты без обращений к соседям

```powershell
docker compose stop ipfs-node-1
docker compose up -d --force-recreate --wait postgres-2 ipfs-node-2
curl.exe -fsS "$two/files/${cid}?local=true" -o copy.bin
if ($LASTEXITCODE -ne 0) { throw 'download failed' }
(Get-FileHash sample.bin).Hash -eq (Get-FileHash copy.bin).Hash
docker compose up -d --wait ipfs-node-1
```

ожидается `True`. в [storage.py](ipfs_node/storage.py) откройте `prepare` и `save`. покажите тип `bytea`, проверку `CHECK`, первичный ключ и обе вставки внутри одного `async with`

## 2. как первая нода узнает о третьей

в [compose.yaml](compose.yaml) у первой и третьей нод в `IPFS_PEER` указан только адрес второй. у второй указан только адрес первой. посмотрите на список соседей первой до запуска третьей

```powershell
(Invoke-RestMethod "$one/peers").peers
docker compose --profile extra up -d --wait ipfs-node-3
```

через несколько секунд выполните следующий блок. у первой ноды должен появиться `http://ipfs-node-3:8000`, а у третьей уже должна быть старая версия файла

```powershell
(Invoke-RestMethod "$one/peers").peers
(Invoke-RestMethod "$three/peers").peers
curl.exe -fsS "$three/files/${cid}?local=true" -o old.bin
if ($LASTEXITCODE -ne 0) { throw 'local copy not ready' }
(Get-FileHash sample.bin).Hash -eq (Get-FileHash old.bin).Hash
```

если пришел `404`, дождитесь следующей сверки и повторите этот блок. `local=true` запрещает запросу скачать данные у соседей. при `True` копия уже была на третьей ноде

поменяйте только один байт. загрузите новую версию на первую ноду

```powershell
$bytes[131072] = 69
[IO.File]::WriteAllBytes("$PWD\changed.bin", $bytes)
$v = curl.exe -fsS -X PUT -F "file=@changed.bin" "$one/files" | ConvertFrom-Json
$v
$new = $v.cid
```

`69` кодирует заглавную `E`. теперь файл оканчивается на `End`, его cid начинается с `f336afcd`. дождитесь `replicas = 2`, при необходимости повторите загрузку. проверьте новую копию до остановки соседей

```powershell
curl.exe -fsS "$three/files/${new}?local=true" -o latest.bin
if ($LASTEXITCODE -ne 0) { throw 'new copy not ready' }
(Get-FileHash changed.bin).Hash -eq (Get-FileHash latest.bin).Hash
```

после `True` оставьте работать из трех нод только третью. проверьте обе версии по их адресам

```powershell
docker compose stop ipfs-node-1 ipfs-node-2
docker compose --profile extra ps
curl.exe -fsS "$three/files/$cid" -o first.bin
if ($LASTEXITCODE -ne 0) { throw 'first download failed' }
curl.exe -fsS "$three/files/$new" -o second.bin
if ($LASTEXITCODE -ne 0) { throw 'second download failed' }
(Get-FileHash sample.bin).Hash -eq (Get-FileHash first.bin).Hash
(Get-FileHash changed.bin).Hash -eq (Get-FileHash second.bin).Hash
```

ожидаются два `True`. в [peers.py](ipfs_node/peers.py) покажите `discover`, затем в [node.py](ipfs_node/node.py) откройте `sync_once` для старых файлов и `upload` для новых

## после показа

чтобы вернуть первые две ноды и продолжить работу, выполните `docker compose up -d --wait`. для остановки всего проекта в том же окне выполните

```powershell
docker compose --profile extra down
```

команда сохраняет тома. чтобы снова открыть эти данные, задайте прежнее значение `$env:COMPOSE_PROJECT_NAME` и запустите `docker compose --profile extra up -d --wait`
