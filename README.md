# AmongGay-Web

スマートフォン向けAmongGay Web版。LINE Login + FastAPI + Supabase + WebSocket + PWA。

## ローカル起動

1. Supabaseで新規プロジェクトを作成。
2. `supabase/schema.sql` をSQL Editorで実行。
3. `.env.example` を `.env` にコピーし、LINE LoginとSupabaseの値を設定。
4. `pip install -r requirements.txt`
5. `uvicorn app.main:app --reload`
6. `http://127.0.0.1:8000` を開く。

LINE LoginのCallback URLには `LINE_LOGIN_REDIRECT_URI` と同じURLを登録する。ローカルでは `SESSION_SECRET` に十分長いランダム文字列を設定する。

## Render

GitHubリポジトリをRenderに接続し、Web Serviceとしてデプロイする。`render.yaml` を利用可能。`SESSION_SECRET` はBlueprintで自動生成する設定にしてある。LINE Loginの3項目（`LINE_LOGIN_CHANNEL_ID`、`LINE_LOGIN_CHANNEL_SECRET`、`LINE_LOGIN_REDIRECT_URI`）とSupabaseの2項目（`SUPABASE_URL`、`SUPABASE_SERVICE_ROLE_KEY`）はRenderのEnvironmentで必ず設定する。

`/health` はLINE LoginとSupabaseの設定・DB接続を確認し、不足や接続失敗があればHTTP 503を返す。

## 管理者

`ADMIN_LINE_USER_ID` に管理者のLINE user IDを設定する。管理者はAPI側でも判定される。

## 注意

- `.env` やSupabase Service Role Key、LINE Channel SecretをGitHubへ登録しない。
- SupabaseはWeb版専用の新規プロジェクトを使用する。
- 無料プランはスリープ・容量・通信量等の制限があり、常時稼働は保証されない。
- Render無料インスタンス1台を前提としたWebSocket接続管理。複数インスタンスに拡張する場合はRedis等の共有Pub/Subが必要。

## 既存タスクの移行

ZIP内にはタスク名のデータ自体は含まれていません。既存LINE版で使用しているSupabaseの `tasks` テーブルから `name` と `enabled` をCSV出力し、新しいWeb版Supabaseの `task_catalog` にインポートしてください。ゲーム開始には `enabled = true` のタスクが3種類以上必要です。

## 実装上の仕様

- 最低3人で開始、インポスターは1人以上かつ参加者数未満。
- 各プレイヤーにタスクを3つ割り当て。クルーのタスクだけが全体進捗に加算。
- 死亡したクルーはタスクを続行できる。死亡したインポスターはタスク不可。
- 会議は5分。生存者が1回投票し、同票・投票なしなら追放なし。追放時は役職公開。
- 殺害は対象者を即時脱落させ、全体通知を5分後に公開。通知まで次の殺害不可。
- サボタージュは2時間。時間切れでインポスター陣営の勝利。
- 勝利条件はインポスター全員脱落、インポスター数がクルー以上、またはクルーの全タスク完了。
