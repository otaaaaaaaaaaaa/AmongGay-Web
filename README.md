# AmongGay-Web

スマートフォン向けのゲーム進行補助Webアプリ「AmongGay」のWeb版です。

友人同士など、実際に同じ場所に集まって遊ぶことを想定して開発しています。ルームの作成・参加から、ゲーム中の役職管理やタスク管理まで、ゲームの進行をサポートします。

## プロジェクトについて

AmongGay-Webは、個人が趣味で開発しているプロジェクトです。

もともとは仲間内で遊ぶためのツールとして制作を始めたもので、一般向けの商用サービスとして開発されたものではありません。

開発・運営は個人で行っており、機能や仕様は予告なく変更される場合があります。

## 主な機能

- ルームの作成・参加
- ルームIDを使った招待
- LINEログイン・Googleログイン
- アカウント連携
- ゲストプレイ
- プレイヤーのプロフィール設定
- 役職の割り当て・管理
- タスクの割り当て・進捗管理
- 会議・投票・ゲームイベントの管理
- ゲームログ・通知
- スマートフォン向けPWA対応
- 初回利用者向けの操作説明

## 遊び方

1. Webサイトにアクセスします。
2. LINE・Googleでログインするか、ゲストとして利用を開始します。
3. ルームを作成するか、既存のルームに参加します。
4. 参加者が集まったらゲームを開始します。
5. 画面の案内に従って、ゲームを進行します。

実際に集まって遊ぶことを想定した補助ツールです。ゲーム内の表示や通知を確認しながら、参加者同士でルールを守って遊んでください。

## 動作環境

- スマートフォン向けWebブラウザ
- PWA対応
- インターネット接続が必要

## 使用技術

- Python
- FastAPI
- Supabase
- WebSocket
- HTML / CSS / JavaScript
- LINE Login
- Google OAuth
- Progressive Web App（PWA）

## 開発者向け情報

### ローカル起動

1. Supabaseでプロジェクトを作成します。
2. `supabase/schema.sql` をSQL Editorで実行します。
3. `.env.example` を `.env` にコピーし、必要な環境変数を設定します。
4. 依存パッケージをインストールします。

```bash
pip install -r requirements.txt
```

5. アプリケーションを起動します。

```bash
uvicorn app.main:app --reload
```

6. ブラウザで `http://127.0.0.1:8000` にアクセスします。

LINE LoginのCallback URLには、設定した `LINE_LOGIN_REDIRECT_URI` と同じURLを登録してください。

### Renderへのデプロイ

GitHubリポジトリをRenderに接続し、Web Serviceとしてデプロイできます。

`render.yaml` を利用できます。LINE LoginとSupabaseに必要な環境変数はRenderのEnvironmentで設定してください。

Googleログインを利用する場合は、Google OAuth用の環境変数も設定する必要があります。

## 注意事項

- 本プロジェクトは個人による趣味開発です。
- 動作やデータの完全性を保証するものではありません。
- アカウント情報や認証情報などの秘密情報を公開しないでください。
- `.env` や各種APIキー、シークレットをGitHubに登録しないでください。
- 本プロジェクトは既存のゲーム作品の公式サービスではなく、独立した個人制作プロジェクトです。

---

# English

AmongGay-Web is a smartphone-oriented web application designed to assist with managing social deduction games.

It is intended for friends and other groups who gather in person to play. The application supports the flow of a game, from creating and joining rooms to managing roles and tasks during gameplay.

## About the Project

AmongGay-Web is an independently developed hobby project.

It originally started as a tool for playing games with friends and was not created as a commercial service for the general public.

The project is developed and maintained by an individual. Features and specifications may change without prior notice.

## Features

- Create and join game rooms
- Invite players using room IDs
- Sign in with LINE or Google
- Link accounts
- Guest play
- Player profile settings
- Role assignment and management
- Task assignment and progress tracking
- Meeting, voting, and game event management
- Game logs and notifications
- Smartphone-oriented Progressive Web App (PWA) support
- Interactive first-time user guide

## How to Play

1. Open the website.
2. Sign in with LINE or Google, or continue as a guest.
3. Create a room or join an existing room.
4. Start the game once all participants have joined.
5. Follow the on-screen guidance to proceed with the game.

This application is designed as a support tool for in-person play. Participants are expected to follow the agreed rules and use the in-game information and notifications appropriately.

## Supported Environment

- Smartphone web browsers
- PWA support
- Internet connection required

## Technologies

- Python
- FastAPI
- Supabase
- WebSocket
- HTML / CSS / JavaScript
- LINE Login
- Google OAuth
- Progressive Web App (PWA)

## Developer Information

### Run Locally

1. Create a project in Supabase.
2. Run `supabase/schema.sql` in the SQL Editor.
3. Copy `.env.example` to `.env` and configure the required environment variables.
4. Install the dependencies:

```bash
pip install -r requirements.txt
```

5. Start the application:

```bash
uvicorn app.main:app --reload
```

6. Open `http://127.0.0.1:8000` in your browser.

Register the same URL configured in `LINE_LOGIN_REDIRECT_URI` as the LINE Login callback URL.

### Deploy to Render

Connect the GitHub repository to Render and deploy it as a Web Service.

The included `render.yaml` can be used for deployment. Configure the required LINE Login and Supabase environment variables in Render's Environment settings.

To enable Google sign-in, configure the Google OAuth environment variables as well.

## Notes

- This is an independently developed hobby project.
- No guarantees are made regarding uninterrupted operation or data integrity.
- Do not publish account information, credentials, or other sensitive information.
- Never commit `.env` files, API keys, or secrets to GitHub.
- This is an independent fan-made project and is not an official service of any existing game.

---

**AmongGay-Web**  
Independent hobby project
