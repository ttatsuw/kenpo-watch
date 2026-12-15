# kenpo-watch

ITS健保のレストラン予約カレンダーを10分おきに確認し（起動は cron-job.org から GitHub の workflow_dispatch を呼ぶ方式）、☓ だった枠が △ / ○ になったらメールで知らせます。予約操作はしません。

## 監視対象を変える

`config.json` を編集します。

- `enabled` を `true` / `false` にすると、その席種の監視をオン・オフできます
- `tel` はメール本文に載せる電話番号です
- 別の店を足すときは `services` に `{"id": 数字, "name": "表示名", "enabled": true}` を追加します。`id` はカレンダーページで店のタブを開いたときの `apply_service_id`（HTML の `id="link-数字"`）です
- `weeks_ahead` は何週先まで見るか（初期値18週。予約受付は利用月の3か月前の1日に始まるため、最長で約17週先まで開く）

監視する席種 × 週数のぶんだけサイトへアクセスします。増やしすぎないでください。

## 通知先を変える

リポジトリの Settings → Secrets and variables → Actions で `NOTIFY_TO` を更新します（カンマ区切りで複数指定可）。

## テストメール

Actions → watch → Run workflow →「テストメールを送る」にチェック → Run workflow

## 止める

cron-job.org のジョブを無効にする（または Actions → watch → 右上の「…」→ Disable workflow）

## Secrets

| 名前 | 内容 |
|---|---|
| `GMAIL_USER` | 送信元の Gmail アドレス |
| `GMAIL_APP_PASSWORD` | Gmail のアプリパスワード（16文字） |
| `NOTIFY_TO` | 通知先アドレス（カンマ区切り） |
