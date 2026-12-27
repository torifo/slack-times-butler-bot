# times-Butler 用 Slack Bot 初期セットアップ手順書

## 1. このドキュメントの目的

このドキュメントは、**Slack Bot をまだ作ったことがない人向け**に、times-Butler を動かすための最低限のセットアップ手順をまとめたものである。

Discord Bot を作った経験がある前提で、Slack 特有の考え方や、管理画面のどこで何を設定するのかをできるだけ具体的に書く。

対象は、まず **個人用 Bot を private channel で検証し、その後 `PRIVATE_TIMES_CHANNEL` に入れる** という流れである。

---

## 2. 先に理解しておくと楽な考え方

Slack Bot は Discord Bot と似ている部分もあるが、最初に少しだけ発想の違いを理解しておくとハマりにくい。

### 2.1 Discord との大きな違い

#### Discord では

* Bot をサーバーに入れる
* イベントを受ける
* メッセージを返す
* 権限はロールや権限セットで考える

#### Slack では

* **Slack App** を作る
* その App に **Bot User** がいる
* 権限は **OAuth Scope** で与える
* イベントは **Event Subscriptions** で受ける
* Slash Command や Bot Mention も App にぶら下がる

つまり、Slack では「Bot を作る」というより、**Bot を内包した Slack App を作る** イメージに近い。

---

## 3. 全体フロー

初期セットアップは大きく分けると次の順番になる。

1. Slack App を作成する
2. Bot Token Scope を設定する
3. Socket Mode をオンにし、アプリ用トークンを発行する
4. Slash Commands を作る
5. App をワークスペースにインストールする
6. Bot を対象チャンネルに招待する
7. ローカルサーバーを起動し、Bot から Slack につなぐ
8. private channel で動作確認する
9. 問題なければ `PRIVATE_TIMES_CHANNEL` に入れる

---

## 4. 事前に用意するもの

* Slack ワークスペース管理画面にアクセスできること
* Bot を追加したいワークスペースの権限
* Python 3.11
* JAPAN AI API Key
* `.env` で環境変数を管理できる準備
* リポジトリ直下の `.python-version` を使える Python バージョン管理ツール、または 3.11 系のローカル実行環境

### 4.1 Python 3.11 を実行前提にそろえる

このプロジェクトは **Python 3.11 固定で実行する前提** とする。
`pyproject.toml` では `>=3.11,<3.12` を要求し、リポジトリ直下の `.python-version` でも `3.11` を指定する。

### 4.2 使用中 Python の確認方法

作業前に、今のシェルが 3.11 系を向いていることを確認する。

```bash
python --version
python3 --version
cat .python-version
```

期待値の例:

```text
Python 3.11.x
```

`python3` が 3.12 以上を指している場合は、pyenv や mise などで 3.11 に切り替えてから進める。

---

## 5. Slack App を作る

### 5.1 作成場所

Slack の App 管理画面を開く。

開く場所:

* Slack API の App 管理ページ
* `Your Apps`
* `Create New App`

### 5.2 作成方法

`Create New App` を押すと、通常は以下のような選択がある。

* From scratch
* From an app manifest

最初は **From scratch** でよい。

### 5.3 入力する内容

* App Name: `times-Butler` など
* Pick a workspace: 対象ワークスペース

作成すると、App の設定画面に入る。

---

## 6. まず最初に見る設定画面

Slack App 作成後、左側メニューにいろいろ並ぶ。
最初に触ることが多いのは以下。

* **Basic Information**
* **OAuth & Permissions**
* **Event Subscriptions**
* **Slash Commands**
* **App Home**
* **Socket Mode**
* **Install App**

今回、最初に重点的に触るのは以下。

1. Basic Information
2. OAuth & Permissions
3. Socket Mode
4. Slash Commands
5. Install App

---

## 7. Basic Information で確認すること

### 7.1 どこを見るか

左メニューの **Basic Information**

### 7.2 主にやること

ここでは主に以下を確認する。

* App ID
* Client ID
* Client Secret
* Signing Secret

このうち、開発時にまず重要なのは:

* **Signing Secret**

HTTP で受けるイベントの署名を確かめるために使う。イベントを受けない場合も起動に必要。

### 7.3 環境変数として保存するもの

最低限、次の値を `.env` に入れる想定。

```env
SLACK_SIGNING_SECRET=...
SLACK_BOT_TOKEN=...
SLACK_APP_TOKEN=...
JAPAN_AI_API_KEY=...
JAPAN_AI_BASE_URL=https://api.japan-ai.co.jp
JAPAN_AI_MODEL=...
JAPAN_AI_FALLBACK_MODEL=...
JAPAN_AI_CHAT_ENDPOINT=...
SOURCE_CHANNEL=...
OWNER_USER_IDS=...
POST_TARGET_CHANNEL=...
```

この時点では `SLACK_BOT_TOKEN` と `SLACK_APP_TOKEN` はまだ未取得でもよい。

---

## 8. OAuth & Permissions を設定する

### 8.1 どこを見るか

左メニューの **OAuth & Permissions**

### 8.2 ここでやること

* Bot Token Scopes を設定する
* 必要なら User Token Scopes を見る
* インストール後に Bot Token を取得する

今回の基本は **Bot Token Scopes** の設定だけでよい。

### 8.3 Bot Token Scopes に追加するもの

* `channels:history` で公開チャンネルの投稿を読む。非公開チャンネルを読むなら `groups:history` が必要。
* `chat:write` で定時のまとめを投稿する。
* `commands` で `/times` を使う。
* Canvas を更新するなら `canvases:write` が必要。
* HTTP で URL 投稿のイベントを受け、リアクションを付ける場合は `reactions:write` を追加する。

### 8.4 注意点

Scope を追加しただけでは有効にならない。
**App をワークスペースに再インストール**して初めて反映される。

これは Slack で最初にハマりやすいポイント。

---

## 9. App をインストールする

### 9.1 どこでやるか

通常は次のどちらか。

* 左メニューの **Install App**
* OAuth & Permissions 内の **Install to Workspace** ボタン

### 9.2 実行内容

* `Install to Workspace` を押す
* 権限確認画面が出る
* 許可する

### 9.3 取得できるもの

インストール後、`OAuth & Permissions` に戻ると **Bot User OAuth Token** が表示される。

これを `.env` の以下に入れる。

```env
SLACK_BOT_TOKEN=replace-with-bot-token
```

### 9.4 再インストールが必要なタイミング

以下を変えた時は再インストールを疑う。

* Scope を追加した
* 権限を変更した
* 一部の連携機能が効かない

---

## 10. Socket Mode を設定する

1. Slack アプリの **Socket Mode** をオンにする。
2. **Basic Information** の **App-Level Tokens** で `connections:write` を付けたアプリ用トークンを発行する。
3. `SLACK_APP_TOKEN` に設定する。Bot から Slack に接続するので、公開 URL は要らない。

## 11. Slash Commands に `/times` を登録する

**Slash Commands** でコマンド名を `/times` にする。Request URL は不要。
使えるのは `/times digest today`、`/times digest week`、`/times search 言葉`。
入力した本人だけに、受付の返事と結果が順に届く。

---

## 12. App Home は後で良いが見ておく

### 12.1 どこを見るか

左メニューの **App Home**

### 12.2 今回の位置づけ

v1 では必須ではないが、将来的に次の用途に使える。

* Bot の自己紹介
* コマンド一覧
* 使い方案内
* 個別設定の UI

新規参加者への個別案内の置き場としても候補になる。

---

## 13. HTTP でイベントを受ける場合だけの設定

定時のまとめ、Canvas、`/times` には Event Subscriptions も外からの HTTP の入口も要らない。
Socket Mode で処理するのは `/times` だけ。

URL の要約・`tag:`・入室のあいさつを使う場合だけ、Slack の Events が HTTP の `/slack/events` に届く構成を用意する。
その場合は Event Subscriptions の Request URL で署名と challenge の確認を通し、投稿には `message.channels`（非公開なら `message.groups`）、参加には `member_joined_channel` を設定する。

---

## 14. Bot をチャンネルに入れる

### 14.1 やること

App を作っただけでは、対象チャンネルで何もできないことがある。
Bot をチャンネルに入れる必要がある。

Slack 上で対象チャンネルを開き、通常は以下のようにする。

```text
/invite @times-Butler
```

またはチャンネルのメンバー追加 UI から Bot を追加する。

### 14.2 今回のおすすめ運用

1. private channel を作る
2. そこに Bot を入れる
3. テストする
4. 問題なければ `PRIVATE_TIMES_CHANNEL` に Bot を入れる

### 14.3 注意点

* Bot がチャンネルにいないと `channels:history` でも見えないことがある
* private channel は特に Bot 参加が重要

---

## 15. private channel デバッグ運用

今回の要件では、最初に private channel で検証したい。
そのため、設定値で次を分ける前提にする。

```env
SOURCE_CHANNEL=C1234567890
POST_TARGET_CHANNEL=C1234567890
```

後から次のように変えられるようにする。

```env
SOURCE_CHANNEL=C_PRIVATE_TIMES_CHANNEL
POST_TARGET_CHANNEL=C_debug_private
```

または最終的に

```env
SOURCE_CHANNEL=C_PRIVATE_TIMES_CHANNEL
POST_TARGET_CHANNEL=C_PRIVATE_TIMES_CHANNEL
```

とする。

### 15.1 チャンネルIDの調べ方

Slack のチャンネルIDは URL や詳細画面で確認できる。
わからない場合はブラウザで Slack を開き、URL 内の `C...` や `G...` を見るとよい。

---

## 16. 最低限必要な環境変数

```env
SLACK_SIGNING_SECRET=...
SLACK_BOT_TOKEN=...
SLACK_APP_TOKEN=...
JAPAN_AI_API_KEY=...
JAPAN_AI_BASE_URL=https://api.japan-ai.co.jp
JAPAN_AI_MODEL=...
JAPAN_AI_FALLBACK_MODEL=...
JAPAN_AI_CHAT_ENDPOINT=...
SOURCE_CHANNEL=...
OWNER_USER_IDS=...
POST_TARGET_CHANNEL=...
DAILY_DIGEST_CRON=30 18 * * *
WEEKLY_DIGEST_CRON=0 19 * * FRI
DEFAULT_EXPLANATION_LEVEL=2
DATABASE_PATH=data/times_butler.sqlite3
```

補足:

* `SLACK_APP_TOKEN` が空なら `/times` は動かない。定時の投稿は続く。
* `OWNER_USER_IDS` に本人のユーザー ID を設定する。空なら設定したチャンネルの全員が `/times` を使える。
* `DEFAULT_EXPLANATION_LEVEL` は URL 解説のわかりやすさ初期値

---

## 17. 動作確認

1. `uvicorn app:app --host 127.0.0.1 --port 8000` で起動する。
2. 同じマシンで `curl http://127.0.0.1:8000/health` を実行し、`{"status":"ok"}` が返ることを確認する。
3. 本人のアカウントで、設定したチャンネルのスレッド外から `/times search` を打つ。自分だけに使い方が見えることを確かめる。
4. `/times search 設計` のように言葉を付け、受付の返事のあとに結果が届くことを確認する。

---

## 18. Slack 側でハマりやすいポイント

### 18.1 Scope を足したのに動かない

原因候補:

* 再インストールしていない

対応:

* `Install to Workspace` をもう一度行う

### 18.2 HTTP で受ける設定にしたイベントが来ない

原因候補:

* Request URL が外から見えない
* challenge 応答ができていない
* Bot が対象チャンネルに入っていない
* Event Subscriptions が OFF

### 18.3 Slash Command が来ない

原因候補:

* Socket Mode がオフ、または `/times` が未登録
* `SLACK_APP_TOKEN` が空、または `connections:write` が不足
* 起動時に Socket Mode への接続が失敗した

### 18.4 private channel でうまく動かない

原因候補:

* Bot が channel に招待されていない
* イベント種別が想定と違う
* チャンネルIDの取り違え

### 18.5 トークンと Signing Secret を混同する

役割は別。

* `SLACK_BOT_TOKEN`: Slack API を呼ぶためのトークン
* `SLACK_APP_TOKEN` は Socket Mode の接続用
* `SLACK_SIGNING_SECRET` は HTTP で受けるイベントの署名検証用
* `JAPAN_AI_API_KEY`: JAPAN AI API の認証用キー

### 18.6 JAPAN AI API の実装前提

このプロジェクトでは、JAPAN AI API を次の前提で使う。

* リクエストは `POST`
* レスポンスは `JSON`
* 文字コードは UTF-8
* Base URL は `https://api.japan-ai.co.jp`
* 現在の実装は `JAPAN_AI_CHAT_ENDPOINT` に OpenAI 互換の形で送り、非ストリーミングで応答を受ける
* 認証は `Authorization: Bearer <API_KEY>` を使う

個人のキーを使う場合は、`JAPAN_AI_USER_ID` も設定する。

---

## 19. 最初に確認するべき Slack 側チェックリスト

### App 作成直後

* [ ] App が作成されている
* [ ] 対象ワークスペースが正しい

### OAuth & Permissions

* [ ] 必要 Scope を追加した
* [ ] Install to Workspace を実行した
* [ ] Bot User OAuth Token を取得した

### Socket Mode と Slash Commands

* [ ] Socket Mode をオンにした
* [ ] `connections:write` 付きのアプリ用トークンを `SLACK_APP_TOKEN` に設定した
* [ ] `/times` を登録した

### Slack 本体

* [ ] Bot を private channel に招待した
* [ ] 必要なら `PRIVATE_TIMES_CHANNEL` にも招待した

### ローカル / サーバー

* [ ] `.env` がある
* [ ] `/health` で起動を確認した
* [ ] `/times search` で使い方が返った
