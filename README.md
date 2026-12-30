# times-Butler

<!-- tech-stack:start (auto-generated) -->
<p align="center">
  <img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
</p>
<!-- tech-stack:end -->

Slack の個人用 times チャンネルの投稿を SQLite に取り込み、定時にまとめを投稿する Bot です。
`/times` で、自分だけに見えるまとめを作ったり、投稿を探したりできます。

## 主要機能

時刻は日本時間です。定時のまとめは `POST_TARGET_CHANNEL` に指定した各チャンネルに投稿します。

| 機能 | 説明 |
|------|------|
| 毎日のまとめ | 営業日の 18:30 に、前回のまとめ以降の投稿をまとめる |
| 休み明けのまとめ | 土日・祝日・12/31〜1/3 の次の営業日の 9:00 に、前の営業日の夕方からの投稿をまとめる |
| 週のまとめ | 週の最後の営業日の 19:00 に、前の週の締め以降の投稿をまとめる |
| Canvas | 週のまとめと一緒に更新。過去の週も残し、新しい週を上に置く |
| 手動のまとめと検索 | `/times` で受付の返事をしてから、最新の投稿を取り込んで結果を返す。手動のまとめは保存せず、定時の投稿や Canvas にも入れない |
| タグ | 言葉の一致で付ける |

まとめは、元の投稿を見なくても話が分かるように書きます。もとにした投稿にリンクがあれば、行の後ろに付けます。身近な人の名前は「同僚」などに置き換えるよう、AI に指示しています。

取り込むのはチャンネルに出ている投稿です。スレッド内だけの返信は除き、「チャンネルにも投稿」を付けた返信は含めます。

### Slack の Events と HTTP の入口を用意したときだけ動く機能

`/slack/events` で受け取ります。`/times` 用の Socket Mode では受け取りません。

- URL の要約は投稿の文と URL だけを使い、リンク先の本文は読みません。要約と対象読者のラベルをスレッドに返します。
- スレッドの `tag: +法務 -技術` でタグを変更できます。
- チャンネルに新しく参加した人にあいさつします。

---

## 技術スタック

| カテゴリ | 採用技術 |
|----------|----------|
| 言語 | Python 3.11 |
| Web フレームワーク | FastAPI + uvicorn |
| Slack | Slack Bolt for Python（`/times` の受信）、Slack SDK for Python（投稿の取得・送信、Canvas の更新） |
| スケジューラ | APScheduler |
| DB | SQLite |
| LLM | JAPAN AI（2 つのモデルを順に）／ llm-gateway 経由の Claude（最後の控え） |

### LLM を呼ぶ順番

1. JAPAN AI の `JAPAN_AI_MODEL`
2. JAPAN AI の `JAPAN_AI_FALLBACK_MODEL`
3. 同じホストの llm-gateway（Claude）

どれかが使える返事を返した時点で止まります。定時のまとめですべて失敗したときは、投稿先の先頭のチャンネルにだけ失敗を知らせます。
llm-gateway は Claude のサブスクリプション枠で動くローカル API で、このリポジトリには含まれません。無くても 1 と 2 で動きます。

---

## ディレクトリ構成

```
slack-times-butler-bot/
├── app.py               # アプリケーションエントリポイント
├── settings.py          # 設定管理（pydantic-settings）
├── dependencies.py      # DI ヘルパー
├── routes/              # FastAPI ルーター
│   ├── events.py        # Slack イベント受信
│   └── health.py        # ヘルスチェック
├── handlers/            # イベントとまとめの処理
│   └── times_command.py # Socket Mode で /times を受ける
├── services/            # ビジネスロジック
├── repositories/        # DB アクセス層（SQLite）
├── models/              # データモデル
├── jobs/                # 定時のまとめと過去分の作成
├── deploy/              # デプロイ設定サンプル（nginx / systemd）
├── docs/                # セットアップ手順・仕様書
└── tests/               # テスト
```

---

## セットアップ

### 前提条件

- Python 3.11
- Slack ワークスペースの管理権限（App 作成・インストール）
- JAPAN AI API Key

### 1. リポジトリをクローンして依存関係をインストール

```bash
git clone https://github.com/torifo/slack-times-butler-bot.git
cd slack-times-butler-bot
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 環境変数を設定

`.env.example` をコピーして各値を入力します。

```bash
cp .env.example .env
```

**Slack**

| 変数名 | 説明 |
|--------|------|
| `SLACK_SIGNING_SECRET` | Slack App の Signing Secret（空だと起動しない） |
| `SLACK_BOT_TOKEN` | Bot User OAuth Token（`xoxb-...`） |
| `SLACK_APP_TOKEN` | `/times` に使う。空なら `/times` は動かない |

**チャンネル**

| 変数名 | 説明 |
|--------|------|
| `SOURCE_CHANNEL` | 読み取り対象チャンネルの ID |
| `OWNER_USER_IDS` | 本人の Slack ユーザー ID（カンマ区切り）。`/times` の利用者とまとめの対象を決める。空なら全員を本人として扱う |
| `POST_TARGET_CHANNEL` | Bot が投稿するチャンネルの ID（カンマ区切り。失敗の知らせは先頭にだけ出す） |
| `WEEKLY_SUMMARY_CANVAS_ID` | まとめを積む Canvas の ID（不要なら空）。毎回まるごと書き直すため、手で書き足した内容は消える |

**LLM（llm-gateway）**

| 変数名 | 説明 |
|--------|------|
| `LLM_GATEWAY_URL` | llm-gateway のベース URL（デフォルト: `http://127.0.0.1:8100`） |
| `LLM_GATEWAY_URL_BACKUP` | 本命ポートが塞がっていた場合の接続先（デフォルト: `http://127.0.0.1:8101`） |
| `LLM_GATEWAY_TIMEOUT_SECONDS` | llm-gateway の応答待ち秒数（デフォルト: `180.0`） |

**LLM（JAPAN AI）**

| 変数名 | 説明 |
|--------|------|
| `JAPAN_AI_API_KEY` | JAPAN AI の API Key |
| `JAPAN_AI_BASE_URL` | JAPAN AI の Base URL |
| `JAPAN_AI_MODEL` | 最初に使うモデル名（空なら JAPAN AI は使わない） |
| `JAPAN_AI_FALLBACK_MODEL` | 失敗したときに使うモデル名（不要なら空） |
| `JAPAN_AI_USER_ID` | リクエストに付与するユーザー ID（個人のキーで必要） |
| `JAPAN_AI_CHAT_ENDPOINT` | チャット API のパス（OpenAI 互換の形のもの） |
| `REQUEST_TIMEOUT_SECONDS` | JAPAN AI の応答待ち秒数（デフォルト: `120.0`） |

**動作設定**

| 変数名 | 説明 |
|--------|------|
| `DATABASE_PATH` | SQLite ファイルのパス（デフォルト: `data/times_butler.sqlite3`） |
| `DAILY_DIGEST_CRON` | 毎日のまとめの実行時刻（cron 形式、デフォルト: `30 18 * * *`） |
| `OFFDAY_DIGEST_CRON` | 休み明けのまとめの実行時刻（cron 形式、デフォルト: `0 9 * * *`） |
| `WEEKLY_DIGEST_CRON` | 週のまとめの実行時刻（cron 形式、デフォルト: `0 19 * * FRI`） |
| `DEFAULT_EXPLANATION_LEVEL` | URL 解説のわかりやすさレベル（1〜3、デフォルト: `2`） |
| `URL_REACTION_NAME` | URL 投稿へのリアクション絵文字名（デフォルト: `eyes`） |

`*_DIGEST_CRON` で使うのは分と時だけです。出す日は、土日・祝日・12/31〜1/3 を除く営業日の暦で決まります。

### 3. Slack アプリで `/times` を設定

1. Socket Mode をオンにします。
2. `connections:write` を付けたアプリ用トークンを発行し、`SLACK_APP_TOKEN` に設定します。
3. Slash Commands に `/times` を登録します。

同じ `SLACK_APP_TOKEN` で 2 か所同時に動かさないでください。コマンドがどちらか片方にだけ届きます。

Bot から Slack に接続するため、`/times` に外部公開の HTTP の入口は要りません。定時の投稿と Canvas の更新も外向きの通信だけで動きます。

### 4. 起動

```bash
uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

> Slack App の設定（OAuth Scope・Event Subscriptions・Slash Commands）の詳細手順は [docs/setup.md](docs/setup.md) を参照してください。

---

## 過去のまとめを作り足す

指定した日を含む週から今日までのまとめを作り、保存します。Slack には何も送りません。Canvas には、次の週次の更新で載ります。

```bash
python -m jobs.backfill 2026-12-21
```

---

## `/times` の使い方

`SOURCE_CHANNEL` または `POST_TARGET_CHANNEL` のチャンネルで、本人だけが使えます。`OWNER_USER_IDS` が空なら、そのチャンネルの誰でも使えます。スレッドの外で入力してください。返事は入力した人だけに見えます。

| コマンド | 説明 |
|----------|------|
| `/times digest today` | 今日の 0 時から今までのまとめ |
| `/times digest week` | 今週の月曜の 0 時から今までのまとめ（土日も同じ） |
| `/times search 言葉` | 投稿を探す。`/times search API 設計` なら、両方の言葉を含む投稿を新しい順に最大 10 件表示 |

`/times` だけ、または `/times search` だけなら使い方を返します。まとめと検索は、受付の返事のあとに結果を返します。

---

## デプロイ

VPS へのデプロイを想定しています。`deploy/` 配下に設定例があります。

- `deploy/nginx/` — HTTP でイベントを受ける場合のリバースプロキシ設定例
- `deploy/systemd/` — systemd サービスユニットサンプル

詳細は [docs/deploy_socket_slack_bot_riumu.md](docs/deploy_socket_slack_bot_riumu.md) を参照してください。

## ライセンス

© 2026 torifo. All rights reserved.

無断での利用・改変・再配布はできません。
