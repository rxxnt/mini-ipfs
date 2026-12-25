# mini-ipfs

файл можно загрузить на одну ноду и скачать с другой по `cid`. каждая нода хранит блоки и манифесты в своей базе postgresql. недостающие блоки она запрашивает у соседей по http

## запуск

нужен docker с compose v2. откройте терминал в папке с compose.yaml

```sh
docker compose up --build -d --wait
```

запустятся две ноды, две базы и загрузчик. для остановки выполните `docker compose --profile extra down`. данные останутся в томах

## как проверить репликацию через swagger

1. вызовите `POST /uploads` в [загрузчике](http://localhost:8010/docs). он создаст png и отправит его на [первую ноду](http://localhost:8001/docs)
2. скопируйте `cid` из ответа. останавливайте первую ноду только после подтверждения от второй (`replicas: 1`)
3. выполните `docker compose stop ipfs-node-1`
4. на [второй ноде](http://localhost:8002/docs) вставьте `cid` в `GET /files/{cid}` и скачайте картинку
5. снова запустите первую ноду командой `docker compose up -d --wait ipfs-node-1`

## подключение третьей ноды

```sh
docker compose --profile extra up -d --build --wait ipfs-node-3
```

третья нода знает только адрес второй из `IPFS_PEER`. после обмена адресами она появится в [списке соседей первой ноды](http://localhost:8001/peers)

на [третьей ноде](http://localhost:8003/docs) вызовите `GET /files/{cid}` с `local=true`. если картинка скачалась, все ее блоки уже есть в местной базе

[как проверить записи в postgresql и скачать две версии файла с третьей ноды](DEMO.md)

## тесты

юнит-тесты в docker

```sh
docker compose run --build --rm unit-tests
```

интеграционный тест требует docker и python 3.12. он загружает файл на первую ноду, останавливает ее и побайтно сравнивает копию со второй ноды с оригиналом

```sh
python tests/integration.py
```

для полной проверки, включая подключение третьей ноды, выполните `python tests/integration.py --discovery`
