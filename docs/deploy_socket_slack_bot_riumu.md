# socket.slack-bot.riumu.net 配備メモ

`times-Butler` を `socket.slack-bot.riumu.net` 配下で運用する前提の、公開して問題ない設定メモ。

## 1. 今回の前提

`/times` は Socket Mode で Bot から Slack につなぐ。定時の投稿と Canvas の更新も外向きの通信だけで動く。
外からの HTTP の入口は不要。以下のドメイン、DNS、リバースプロキシの設定は、Slack の Events を HTTP で受ける場合だけ使う。

## 2. パス設計

受け口ドメインは 1 つにまとめ、Bot ごとに prefix を分ける。

今回の `times-Butler` は:

* `/times/`

将来の別 Bot の例:

* `/opus/`
* `/notify/`

## 3. アプリ側のパス

`times-Butler` の FastAPI 側パスは次で固定。

* `/slack/events`
* `/health`

そのため reverse proxy 側で `/times/` prefix を剥がしてアプリへ流す。

例:

* 外向き:
  `https://socket.slack-bot.riumu.net/times/slack/events`
* アプリ内:
  `http://127.0.0.1:8000/slack/events`

## 4. DNS

必要なこと:

* `socket.slack-bot.riumu.net` を VPS に向ける
* IPv4 なら `A` レコード
* IPv6 を使うなら `AAAA` も設定

## 5. VPS 構成

役割分担:

* Nginx または Caddy が `socket.slack-bot.riumu.net` を受ける
* `times-Butler` は `127.0.0.1:8000` で待受
* systemd で常駐

サンプル:

* Nginx:
  [deploy/nginx/socket.slack-bot.riumu.net.conf.example](../deploy/nginx/socket.slack-bot.riumu.net.conf.example)
* systemd:
  [deploy/systemd/times-butler.service.example](../deploy/systemd/times-butler.service.example)

### 5.1 専用のユーザーで動かす

root では動かさない。書けるのは `data/` だけ、`.env` は読めるだけにする。

```bash
useradd --system --no-create-home --shell /usr/sbin/nologin times-butler
cd /opt/times_butler
python3.11 -m venv .venv && .venv/bin/pip install -r requirements.txt
mkdir -p data
chown -R root:times-butler . && chmod -R o-rwx .
chown -R times-butler:times-butler data
chmod 640 .env
cp deploy/systemd/times-butler.service.example /etc/systemd/system/times-butler.service
systemctl daemon-reload && systemctl enable --now times-butler
```

確かめ:

```bash
systemctl show -p User times-butler                       # User=times-butler
curl -s http://127.0.0.1:8000/health                      # {"status":"ok"}
curl -s -X POST http://127.0.0.1:8000/slack/events        # {"detail":"Unauthorized"}
```

## 6. Slack 側で必要な設定

### 6.1 Socket Mode と Slash Commands

* Socket Mode をオンにする
* `connections:write` の付いたアプリ用トークンを発行し、`SLACK_APP_TOKEN` に設定する
* Slash Commands に `/times` を登録する。Request URL は不要

### 6.2 Event Subscriptions（HTTP でイベントを受ける場合だけ）

URL の要約・`tag:`・入室のあいさつには `/slack/events` への HTTP 配信が必要。
`/times` 用の Socket Mode はこれらのイベントを処理しない。

## 7. まず入れる scope の方針

最初は最小構成に絞る方が切り分けしやすい。

候補:

* `chat:write`
* `commands`
* `links:read`
* `reactions:write`
* `app_mentions:read`
* 対象 channel 種別に応じた history / message 関連 scope

## 8. `.env` で持つべきもの

最低限:

```env
SLACK_SIGNING_SECRET=...
SLACK_BOT_TOKEN=...
SLACK_APP_TOKEN=...
OWNER_USER_IDS=...
JAPAN_AI_API_KEY=...
SOURCE_CHANNEL=...
POST_TARGET_CHANNEL=...
DATABASE_PATH=data/times_butler.sqlite3
```

補足:

* `SLACK_APP_TOKEN` が空なら `/times` は動かない。`OWNER_USER_IDS` が空なら、設定したチャンネルの全員が使える
* `PUBLIC_BASE_URL` のような環境変数は現実装では不要

## 9. ローカルと本番の違い

ローカル:

* `uvicorn app:app --host 127.0.0.1 --port 8000`

本番:

* 同じアプリを systemd で常駐させる

どちらも `/times` は Bot から Slack に接続する。`/health` と、設定したチャンネルでの `/times search` で動作を確認する。
