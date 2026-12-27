# Discord Bot と Slack Bot の違い

今回の `times-Butler` を理解するために、Discord Bot と Slack Bot の通信方式の差を整理する。

## 1. いちばん大きい違い

### Discord Bot

Discord Bot は、Bot 側から Discord に接続しに行く。

イメージ:

* Bot が Discord Gateway に WebSocket 接続する
* Discord のイベントをその接続上で受け取り続ける
* ローカルで起動していれば、その間は動く

つまり:

* Bot は「取りに行く側」
* 公開 URL は不要

### Slack Bot

この Bot は `/times` を Socket Mode で受ける。Bot から Slack に接続するため公開 URL は不要。

## 2. Slack で公開 URL が必要になる場合

URL の要約・`tag:`・入室のあいさつを使う場合は、Slack の Events を HTTP で `/slack/events` に届ける必要がある。
ローカルの `127.0.0.1:8000` には Slack から直接アクセスできない。

## 3. Slack の 2 つの方式

### 3.1 HTTP Request URL 方式

特徴:

* Slack がアプリへイベントを送る
* 公開 URL が必要
* FastAPI や Web サーバーと相性がよい

`times-Butler` の HTTP の入口はイベント用。

必要になるもの:

* `https://.../slack/events`

### 3.2 Socket Mode

特徴:

* アプリ側から Slack に接続する
* 公開 URL は不要
* Discord Bot に近い感覚で扱える

必要になるもの:

* Slack アプリの Socket Mode をオンにする
* `connections:write` 付きのアプリ用トークンを `SLACK_APP_TOKEN` に設定する
* Slash Commands に `/times` を登録する

## 4. Discord と Slack の比較

### Discord

* Bot が Discord に接続する
* 起動中ならローカルでも動く
* 公開 URL は不要

### Slack HTTP 方式

* Slack が Bot に送る
* 起動しているだけでは足りず、公開 URL が必要
* ローカル確認だけならできるが、Slack 実機連携は公開 URL が必要

### Slack Socket Mode

* Bot が Slack に接続する
* Discord にかなり近い
* 公開 URL は不要

## 5. `times-Butler` で使う方式

`/times` はローカルでも VPS でも Socket Mode を使う。定時のまとめと Canvas も外からの入口は要らない。

## 6. HTTP でイベントを受ける場合の独自ドメイン

例えば次のような URL を VPS に向ければよい。

```text
https://riumu.net/slack/events
```

またはサブドメインを切ってもよい。

```text
https://bot.riumu.net/slack/events
```

必要なのは:

* ドメインまたはサブドメインを VPS に向ける
* Web サーバーまたはリバースプロキシでアプリに流す
* Slack にその URL を設定する

1 つの受け口ドメインでパス分岐する形でもよい。

例:

```text
https://socket.slack-bot.riumu.net/times/slack/events
```
