# times-Butler デバッグチェックリスト

private channel に Bot を招待したのに機能していない場合の確認順を、現状実装に合わせて整理する。

## 1. 最初に切り分けること

まず、次の 3 系統のどこで止まっているかを分ける。

1. サーバーが起動していない
2. Slack からイベントやコマンドが届いていない
3. 届いているが、アプリ内ロジックが動いていない

## 2. 起動確認

### 2.1 FastAPI が起動しているか

FastAPI の起動時に定時処理を始める。`SLACK_APP_TOKEN` があれば Socket Mode で Slack につなぐ。

確認項目:

* `uvicorn app:app --reload` などでアプリが起動しているか
* `/health` にアクセスして `{"status":"ok"}` が返るか

期待値:

* `GET /health` が成功する

## 3. 環境変数確認

### 3.1 最低限必要な値

確認項目:

* `SLACK_BOT_TOKEN`
* `SLACK_SIGNING_SECRET`
* `SOURCE_CHANNEL`
* `POST_TARGET_CHANNEL`

補足:

* `/times` には `SLACK_APP_TOKEN` が必要。空でも定時の投稿は動く。
* `SOURCE_CHANNEL` と `POST_TARGET_CHANNEL` が両方空なら、`/times` もイベントも断る。

### 3.2 Python バージョン

確認項目:

* `python --version`
* `python3 --version`
* `.python-version`

期待値:

* `Python 3.11.x`

## 4. Slack 側の到達確認

### 4.1 HTTP でイベントを受ける場合だけ、Event Subscriptions の Request URL が通っているか

確認項目:

* `Event Subscriptions` が ON
* Request URL が `Verified` になっている
* `/slack/events` に向いている

補足:

* URL の要約・`tag:`・入室のあいさつだけに必要。`/times` はここを通らない。

### 4.2 Socket Mode で `/times` を受けられるか

* Slack アプリの Socket Mode がオンで、Slash Commands に `/times` が登録されているか
* `SLACK_APP_TOKEN` に `connections:write` 付きのアプリ用トークンを設定したか
* 起動時に `/times` の接続失敗が記録されていないか。`/health` が正常でも接続に失敗することがある

## 5. private channel で特に疑う点

### 5.1 scope が private channel に足りていない

非公開チャンネルの投稿を読むには `groups:history` が必要。

優先確認:

* private channel 向けの閲覧 scope があるか
* Bot が private channel のイベントを受け取れる設定になっているか

今回まず疑うべき点:

* `channels:history` だけで済む前提になっている
* private channel 用の scope が不足している

### 5.2 イベント種別が public channel 前提になっている

`docs/setup.md` でも触れている通り、`message.channels` は public channel 向け。
private channel で URL 投稿を拾いたいなら、private channel 側のイベント種別を確認する必要がある。

確認項目:

* `message.channels` だけを購読していないか
* private channel 向けイベントを購読すべき状態ではないか

## 6. 現状実装で動く機能と前提

### 6.1 URL 投稿補助

動作条件:

* Slack の `message` event が `/slack/events` に届く
* 投稿本文に URL が含まれる
* Bot Token でリアクション追加とスレッド投稿ができる

確認方法:

1. private channel に URL 付きメッセージを投稿する
2. サーバーログに `/slack/events` の受信があるか確認する
3. リアクションが付くか確認する
4. スレッド返信が付くか確認する

止まりやすい箇所:

* Event が届いていない
* private channel 用権限が不足している
* Bot がその channel で投稿権限を持っていない

### 6.2 Welcome

動作条件:

* `member_joined_channel` event が届く

確認方法:

* Bot ではなく別ユーザーを channel に入れて event が飛ぶか確認する

補足:

* 既存参加者がいるだけでは発火しない

### 6.3 Slash Command

動作条件:

* `/times` が Slack 側で設定済み
* Socket Mode で接続済み
* 設定したチャンネルのスレッド外で、`OWNER_USER_IDS` の本人が入力（空なら全員）

確認方法:

* `/times digest today`
* `/times digest week`
* `/times search test`

止まりやすい箇所:

* アプリ用トークンの設定漏れ
* Slash Command 未作成
* Workspace 側で command 利用が止められている

### 6.4 Digest

動作条件:

* アプリ起動時に scheduler が動いている
* `POST_TARGET_CHANNEL` が設定されている
* DB に digest 対象メッセージがある

定時のまとめは、期間内に本人の投稿がないときは投稿しない。

## 7. 実装上の注意点

### 7.1 メンションには返事をしない

動作確認には `/times search` を使う。言葉を付けなければ使い方が返る。

### 7.2 投稿を取り込むタイミング

起動時、定時のまとめを作る前、`/times` のまとめ・検索の前、`python -m jobs.backfill` の実行時に `SOURCE_CHANNEL` から取り込む。
通常は直近 10 日分を取り直す。古い投稿を調べる場合は、過去分を取り込んだか確認する。

### 7.3 401 が返るとき

`/slack/events` は、Slack の署名が合わない要求と、時刻が 5 分以上ずれた要求を 401 で断る。

* `SLACK_SIGNING_SECRET` が Slack App の Signing Secret と同じか
* サーバーの時計がずれていないか

`SLACK_SIGNING_SECRET` が空のときは起動しない。

### 7.4 ほかのチャンネルでは動かない

イベントもコマンドも、`SOURCE_CHANNEL` か `POST_TARGET_CHANNEL` に入れたチャンネルのものだけを扱う。

## 8. 今日の確認順

1. FastAPI が起動していて `/health` が通るか確認する
2. `.env` に `SLACK_BOT_TOKEN` などが入っているか確認する
3. 非公開チャンネルなら `groups:history` と Bot の参加を確認する
4. Socket Mode の接続と `/times` の登録を確認する
5. 本人が `/times search 言葉` を試し、投稿が取り込まれたか確認する
6. HTTP でイベントを受ける場合だけ、Event Subscriptions と `/slack/events` の受信を確認する
