from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import secrets
import string
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token as google_id_token
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from supabase import create_client, Client
from pywebpush import webpush, WebPushException

load_dotenv()
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("amonggay-web")

BASE_DIR = Path(__file__).resolve().parent.parent
JST = timezone(timedelta(hours=9))
LINE_AUTHORIZE = "https://access.line.me/oauth2/v2.1/authorize"
LINE_TOKEN = "https://api.line.me/oauth2/v2.1/token"
LINE_VERIFY = "https://api.line.me/oauth2/v2.1/verify"
LINE_PROFILE = "https://api.line.me/v2/profile"
GOOGLE_AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"

LINE_CHANNEL_ID = os.getenv("LINE_LOGIN_CHANNEL_ID", "").strip()
LINE_CHANNEL_SECRET = os.getenv("LINE_LOGIN_CHANNEL_SECRET", "").strip()
LINE_REDIRECT_URI = os.getenv("LINE_LOGIN_REDIRECT_URI", "").strip()
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "").strip()
SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
SESSION_SECRET = os.getenv("SESSION_SECRET", "").strip()
SESSION_SECRET_CONFIGURED = bool(SESSION_SECRET)
ADMIN_LINE_USER_ID = os.getenv("ADMIN_LINE_USER_ID", "").strip()
APP_BASE_URL = os.getenv("APP_BASE_URL", "").strip()
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true").lower() == "true"
VAPID_PUBLIC_KEY = os.getenv("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY = os.getenv("VAPID_PRIVATE_KEY", "").strip()
VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", APP_BASE_URL or "https://amonggay-web-j9b9.onrender.com").strip()
NOTIFICATION_DEFAULTS = {"game_start": True, "game_end": True, "meeting_start": True, "vote_result": True, "death": True, "personal": True, "room_activity": False, "sabotage": True, "task_complete": False, "vote_cast": False}
NOTIFICATION_LABELS = {"game_start": "ゲーム開始", "game_end": "ゲーム終了", "meeting_start": "会議・緊急会議開始", "vote_result": "投票結果・追放", "death": "死亡の公開", "personal": "自分に関係する通知", "room_activity": "ルーム参加・退出", "sabotage": "サボタージュ発生・解除", "task_complete": "タスク完了", "vote_cast": "投票が行われたとき"}

if not SESSION_SECRET:
    # Local startup convenience only. Set a stable secret in Render before deployment.
    SESSION_SECRET = secrets.token_urlsafe(48)
    log.warning("SESSION_SECRET is unset; sessions will be invalidated after restart")

serializer = URLSafeTimedSerializer(SESSION_SECRET, salt="amonggay-web-session")
oauth_serializer = URLSafeTimedSerializer(SESSION_SECRET, salt="amonggay-web-oauth")
supabase: Client | None = None
if SUPABASE_URL and SUPABASE_KEY:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

app = FastAPI(title="AmongGay Web", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

ROOM_LOCKS: dict[str, asyncio.Lock] = {}
LAST_GUEST_CLEANUP_AT: datetime | None = None


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_after(**kwargs) -> str:
    return (now_utc() + timedelta(**kwargs)).isoformat()


def db() -> Client:
    if supabase is None:
        raise HTTPException(503, "Supabaseが設定されていません。管理者が環境変数を設定してください。")
    return supabase


def room_lock(room_id: str) -> asyncio.Lock:
    return ROOM_LOCKS.setdefault(room_id, asyncio.Lock())


def user_is_admin(user: dict) -> bool:
    return bool(user.get("is_admin")) or bool(ADMIN_LINE_USER_ID and user.get("line_user_id") == ADMIN_LINE_USER_ID)


def session_user(request: Request) -> dict | None:
    raw = request.cookies.get("ag_session")
    if not raw:
        return None
    try:
        data = serializer.loads(raw, max_age=60 * 60 * 24 * 365)
        row = db().table("users").select("id,line_user_id,google_sub,display_name,picture_url,is_admin,line_display_name,line_picture_url,profile_customized,profile_comment,is_guest,last_activity_at").eq("id", data.get("uid")).maybe_single().execute().data
        if row and row.get("is_guest"):
            last_seen = row.get("last_activity_at")
            try:
                stale = not last_seen or now_utc() - datetime.fromisoformat(last_seen.replace("Z", "+00:00")) >= timedelta(hours=6)
            except Exception:
                stale = True
            if stale:
                db().table("users").update({"last_activity_at": now_utc().isoformat()}).eq("id", row["id"]).eq("is_guest", True).execute()
        return row
    except (BadSignature, SignatureExpired, Exception):
        return None


def require_user(request: Request) -> dict:
    user = session_user(request)
    if not user:
        raise HTTPException(401, "ログインが必要です。LINEログインを行ってください。")
    return user


def safe_internal_path(path: str | None) -> str:
    value = str(path or "/home").strip()
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/home"
    return value


def require_page_user(request: Request) -> dict | RedirectResponse:
    user = session_user(request)
    if user:
        return user
    next_path = request.url.path
    if request.url.query:
        next_path += "?" + request.url.query
    login_url = "/auth/login?next=" + quote(safe_internal_path(next_path), safe="")
    return RedirectResponse(login_url, status_code=303)


def require_admin(user: dict = Depends(require_user)) -> dict:
    if not user_is_admin(user):
        raise HTTPException(403, "管理者のみ利用できます。")
    return user


def get_room(code: str) -> dict:
    result = db().table("rooms").select("*").eq("room_code", code.upper()).maybe_single().execute().data
    if not result:
        raise HTTPException(404, "ルームが見つかりません。")
    return result


def room_identity_user_id(room_id: str, user_id: str) -> str:
    resolved = db().rpc("resolve_room_identity_user", {
        "p_room_id": room_id, "p_user_id": user_id
    }).execute().data
    return resolved or user_id


def get_member(room_id: str, user_id: str) -> dict | None:
    effective_id = room_identity_user_id(room_id, user_id)
    rows = (
        db().table("room_members")
        .select("*")
        .eq("room_id", room_id)
        .eq("user_id", effective_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    return rows[0] if rows else None


def require_member(room: dict, user: dict) -> dict:
    effective_id = room_identity_user_id(room["id"], user["id"])
    member = get_member(room["id"], effective_id)
    if not member and not user_is_admin(user):
        raise HTTPException(403, "このルームの参加者ではありません。")
    # Resolve only in this request's in-memory user object. The global account is untouched.
    user["id"] = effective_id
    return member or {"member_role": "admin"}


def is_room_owner(room: dict, user: dict) -> bool:
    effective_id = room_identity_user_id(room["id"], user.get("id"))
    return room.get("owner_id") == effective_id or user_is_admin(user)


def add_event(room_id: str, message: str, event_type: str = "info") -> None:
    db().table("game_events").insert({"room_id": room_id, "event_type": event_type, "message": message}).execute()


def normalized_notification_preferences(raw: dict | None) -> dict:
    values = dict(NOTIFICATION_DEFAULTS)
    if isinstance(raw, dict):
        for key in NOTIFICATION_DEFAULTS:
            if isinstance(raw.get(key), bool):
                values[key] = raw[key]
    return values


async def send_push_to_users(user_ids: list[str], category: str, title: str, body: str, url: str = "/home", force: bool = False) -> None:
    if not (VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY and user_ids):
        return
    try:
        pref_rows = db().table("notification_preferences").select("user_id,preferences").in_("user_id", user_ids).execute().data or []
        prefs_by_user = {row["user_id"]: normalized_notification_preferences(row.get("preferences")) for row in pref_rows}
        subscriptions = db().table("push_subscriptions").select("id,user_id,endpoint,p256dh,auth").in_("user_id", user_ids).execute().data or []
    except Exception:
        log.exception("push notification lookup failed")
        return

    payload = json.dumps({"title": title, "body": body, "url": url}, ensure_ascii=False)
    async def deliver(subscription: dict) -> None:
        preferences = prefs_by_user.get(subscription["user_id"], dict(NOTIFICATION_DEFAULTS))
        if not force and not preferences.get(category, False):
            return
        info = {"endpoint": subscription["endpoint"], "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]}}
        try:
            await asyncio.to_thread(
                webpush,
                subscription_info=info,
                data=payload,
                vapid_private_key=VAPID_PRIVATE_KEY,
                vapid_claims={"sub": VAPID_SUBJECT},
                ttl=3600,
            )
        except WebPushException as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (404, 410):
                try:
                    db().table("push_subscriptions").delete().eq("id", subscription["id"]).execute()
                except Exception:
                    log.exception("stale push subscription cleanup failed")
            else:
                log.warning("web push delivery failed (status=%s)", status)
        except Exception:
            log.exception("web push delivery failed")

    await asyncio.gather(*(deliver(item) for item in subscriptions))


async def send_room_push(room_id: str, category: str, title: str, body: str, url: str = "/home") -> None:
    try:
        members = db().table("room_members").select("user_id").eq("room_id", room_id).execute().data or []
        user_ids = list(dict.fromkeys(item["user_id"] for item in members if item.get("user_id")))
        await send_push_to_users(user_ids, category, title, body, url)
    except Exception:
        log.exception("room push notification failed")


async def broadcast(room_code: str, message: dict | None = None) -> None:
    # Clients also refresh state on a short interval, so an instance restart is recoverable.
    await WSManager.broadcast(room_code, message or {"type": "refresh"})


class WSManager:
    connections: dict[str, set[WebSocket]] = {}

    @classmethod
    async def connect(cls, code: str, ws: WebSocket):
        await ws.accept()
        cls.connections.setdefault(code, set()).add(ws)

    @classmethod
    def disconnect(cls, code: str, ws: WebSocket):
        cls.connections.get(code, set()).discard(ws)

    @classmethod
    async def broadcast(cls, code: str, message: dict):
        dead = []
        for ws in list(cls.connections.get(code, set())):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            cls.disconnect(code, ws)


class CreateRoomBody(BaseModel):
    max_players: int = Field(default=10, ge=3, le=50)


class StartBody(BaseModel):
    imposter_count: int = Field(ge=1, le=19)


class VoteBody(BaseModel):
    target_user_id: str


class KillBody(BaseModel):
    target_user_id: str


class SabotageBody(BaseModel):
    text: str = Field(min_length=1, max_length=200)


class RoomTaskBody(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RoomTaskUpdateBody(BaseModel):
    enabled: bool


class PushSubscriptionBody(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)
    keys: dict[str, str]


class PushUnsubscribeBody(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2048)


class NotificationSettingsBody(BaseModel):
    preferences: dict[str, bool]


class ProfileSettingsBody(BaseModel):
    display_name: str = Field(min_length=1, max_length=24)
    profile_comment: str = Field(default="", max_length=240)


@app.get("/health")
async def health():
    missing = []
    if not (LINE_CHANNEL_ID and LINE_CHANNEL_SECRET and LINE_REDIRECT_URI):
        missing.append("LINE Login")
    if not (SUPABASE_URL and SUPABASE_KEY and supabase is not None):
        missing.append("Supabase")
    if not SESSION_SECRET_CONFIGURED:
        missing.append("SESSION_SECRET（Renderで自動生成、または固定値を設定）")
    if missing:
        raise HTTPException(503, "未設定の環境変数・サービス: " + ", ".join(missing))
    try:
        db().table("users").select("id").limit(1).execute()
    except Exception:
        log.exception("health check: Supabase connection failed")
        raise HTTPException(503, "Supabaseに接続できません。")
    return {"status": "ok", "service": "AmongGay-Web"}


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    user = session_user(request)
    return templates.TemplateResponse(request=request, name="index.html", context={"request": request, "user": user, "admin": user_is_admin(user) if user else False})


@app.get("/home", response_class=HTMLResponse)
async def home(request: Request):
    user = require_page_user(request)
    if isinstance(user, RedirectResponse):
        return user
    return templates.TemplateResponse(request=request, name="home.html", context={"request": request, "user": user, "admin": user_is_admin(user)})


@app.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request):
    user = require_page_user(request)
    if isinstance(user, RedirectResponse):
        return user
    return templates.TemplateResponse(request=request, name="settings.html", context={"request": request, "user": user})


@app.get("/help", response_class=HTMLResponse)
async def help_page(request: Request):
    user = require_page_user(request)
    if isinstance(user, RedirectResponse):
        return user
    return templates.TemplateResponse(request=request, name="help.html", context={"request": request, "user": user})


@app.get("/rooms/{code}", response_class=HTMLResponse)
async def room_page(request: Request, code: str):
    user = require_page_user(request)
    if isinstance(user, RedirectResponse):
        return user
    room = get_room(code)
    require_member(room, user)
    return templates.TemplateResponse(request=request, name="room.html", context={"request": request, "user": user, "room_code": room["room_code"], "admin": user_is_admin(user)})


@app.get("/admin", response_class=HTMLResponse)
async def admin_page(request: Request):
    user = session_user(request)
    if not user or not user_is_admin(user):
        raise HTTPException(403, "管理者のみ利用できます。")
    return templates.TemplateResponse(request=request, name="admin.html", context={"request": request, "user": user})


@app.get("/auth/guest")
async def guest_login(request: Request, next: str = "/home"):
    current_user = session_user(request)
    if current_user:
        return RedirectResponse(safe_internal_path(next), status_code=303)
    guest_data = {
        "line_user_id": "guest:" + secrets.token_urlsafe(24),
        "display_name": "ゲスト",
        "picture_url": None,
        "line_display_name": None,
        "line_picture_url": None,
        "profile_customized": False,
        "profile_comment": "",
        "is_guest": True,
        "last_login_at": now_utc().isoformat(),
        "last_activity_at": now_utc().isoformat(),
    }
    saved = db().table("users").insert(guest_data).execute().data
    if not saved:
        raise HTTPException(500, "ゲストアカウントを作成できませんでした。")
    response = RedirectResponse(safe_internal_path(next), status_code=303)
    response.set_cookie("ag_session", serializer.dumps({"uid": saved[0]["id"]}), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=60 * 60 * 24 * 365, path="/")
    return response


@app.get("/auth/login")
async def auth_login(next: str = "/home"):
    next_path = safe_internal_path(next)
    if not (LINE_CHANNEL_ID and LINE_CHANNEL_SECRET and LINE_REDIRECT_URI):
        raise HTTPException(503, "LINE Loginの環境変数が未設定です。")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    signed_state = oauth_serializer.dumps({"state": state, "nonce": nonce, "next": next_path})
    params = {
        "response_type": "code",
        "client_id": LINE_CHANNEL_ID,
        "redirect_uri": LINE_REDIRECT_URI,
        "state": state,
        "scope": "profile openid",
        "nonce": nonce,
    }
    response = RedirectResponse(f"{LINE_AUTHORIZE}?{urlencode(params)}", status_code=302)
    response.set_cookie("ag_oauth", signed_state, httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=600)
    return response


@app.get("/auth/google/login")
async def google_login(next: str = "/home"):
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REDIRECT_URI):
        raise HTTPException(503, "Googleログインの設定がまだ完了していません。")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    signed_state = oauth_serializer.dumps({"provider": "google", "state": state, "nonce": nonce, "next": safe_internal_path(next)})
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",
    }
    response = RedirectResponse(f"{GOOGLE_AUTHORIZE}?{urlencode(params)}", status_code=302)
    response.set_cookie("ag_oauth", signed_state, httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=600, path="/")
    return response


@app.get("/auth/google/link")
async def google_link(request: Request):
    user = require_user(request)
    if not (GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REDIRECT_URI):
        raise HTTPException(503, "Googleログインの設定がまだ完了していません。")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    signed_state = oauth_serializer.dumps({
        "provider": "google", "state": state, "nonce": nonce,
        "purpose": "link_google_account", "uid": user["id"],
    })
    params = {
        "client_id": GOOGLE_CLIENT_ID,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "prompt": "select_account",
    }
    response = RedirectResponse(f"{GOOGLE_AUTHORIZE}?{urlencode(params)}", status_code=302)
    response.set_cookie("ag_oauth", signed_state, httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=600, path="/")
    return response


@app.get("/auth/google/callback")
async def google_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    if error:
        return RedirectResponse("/?login_error=google_cancelled", status_code=303)
    if not code or not state:
        raise HTTPException(400, "Google認証情報が不足しています。")
    signed = request.cookies.get("ag_oauth")
    try:
        oauth = oauth_serializer.loads(signed, max_age=600)
    except Exception:
        raise HTTPException(400, "ログイン状態を確認できません。最初からやり直してください。")
    if oauth.get("provider") != "google" or not secrets.compare_digest(str(oauth.get("state")), state):
        raise HTTPException(400, "Google認証状態が一致しません。")

    async with httpx.AsyncClient(timeout=15) as client:
        token_response = await client.post(GOOGLE_TOKEN, data={
            "code": code,
            "client_id": GOOGLE_CLIENT_ID,
            "client_secret": GOOGLE_CLIENT_SECRET,
            "redirect_uri": GOOGLE_REDIRECT_URI,
            "grant_type": "authorization_code",
        }, headers={"Content-Type": "application/x-www-form-urlencoded"})
        if token_response.status_code != 200:
            log.error("Google token exchange failed: %s", token_response.text[:500])
            raise HTTPException(401, "Googleログインに失敗しました。")
        token_data = token_response.json()
    raw_id_token = token_data.get("id_token")
    if not raw_id_token:
        raise HTTPException(401, "Googleから本人確認情報を取得できませんでした。")
    try:
        claims = await asyncio.to_thread(
            google_id_token.verify_oauth2_token,
            raw_id_token,
            GoogleAuthRequest(),
            GOOGLE_CLIENT_ID,
        )
    except Exception:
        log.exception("Google ID token verification failed")
        raise HTTPException(401, "Googleアカウントを確認できませんでした。")
    if claims.get("nonce") != oauth.get("nonce"):
        raise HTTPException(401, "Google認証のnonceが一致しません。")
    if not claims.get("email_verified"):
        raise HTTPException(401, "Googleアカウントのメールアドレスが確認されていません。")
    google_sub = claims.get("sub")
    if not google_sub:
        raise HTTPException(401, "GoogleユーザーIDを取得できませんでした。")

    existing_rows = db().table("users").select("*").eq("google_sub", google_sub).limit(1).execute().data or []
    existing = existing_rows[0] if existing_rows else None
    if oauth.get("purpose") == "link_google_account":
        current_user = session_user(request)
        if not current_user or current_user.get("id") != oauth.get("uid"):
            raise HTTPException(401, "連携元アカウントを確認できません。元のアカウントでログインし直してください。")
        if existing and existing["id"] != current_user["id"]:
            raise HTTPException(409, "このGoogleアカウントは別のAmongGayアカウントに登録済みです。")
        if not existing:
            db().table("users").update({"google_sub": google_sub, "is_guest": False, "last_activity_at": now_utc().isoformat()}).eq("id", current_user["id"]).execute()
        response = RedirectResponse("/settings?google_link=success", status_code=303)
        response.delete_cookie("ag_oauth", path="/")
        return response

    if existing:
        user = db().table("users").update({"last_login_at": now_utc().isoformat(), "last_activity_at": now_utc().isoformat(), "is_guest": False}).eq("id", existing["id"]).execute().data
        user = user[0] if user else existing
    else:
        display_name = (claims.get("name") or claims.get("given_name") or claims.get("email", "").split("@")[0] or "プレイヤー")[:24]
        user_data = {
            "line_user_id": "google:" + google_sub,
            "google_sub": google_sub,
            "display_name": display_name,
            "picture_url": claims.get("picture"),
            # Preserve the Google-original profile for the reset-to-default action.
            "line_display_name": display_name,
            "line_picture_url": claims.get("picture"),
            "profile_customized": False,
            "last_login_at": now_utc().isoformat(),
            "last_activity_at": now_utc().isoformat(),
            "is_guest": False,
        }
        try:
            saved = db().table("users").insert(user_data).execute().data
            user = saved[0] if saved else None
        except Exception:
            # A simultaneous first login may have inserted the same Google identity.
            retry_rows = db().table("users").select("*").eq("google_sub", google_sub).limit(1).execute().data or []
            user = retry_rows[0] if retry_rows else None
        if not user:
            raise HTTPException(500, "ユーザー情報を保存できませんでした。")
    response = RedirectResponse(safe_internal_path(oauth.get("next") or "/home"), status_code=303)
    response.set_cookie("ag_session", serializer.dumps({"uid": user["id"]}), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=60 * 60 * 24 * 365, path="/")
    response.delete_cookie("ag_oauth", path="/")
    response.delete_cookie("ag_invite", path="/")
    return response


@app.get("/auth/link")
async def auth_link(request: Request):
    user = require_user(request)
    if not (LINE_CHANNEL_ID and LINE_CHANNEL_SECRET and LINE_REDIRECT_URI):
        raise HTTPException(503, "LINE Loginの環境変数が未設定です。")
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    signed_state = oauth_serializer.dumps({
        "state": state,
        "nonce": nonce,
        "purpose": "link_line_account",
        "uid": user["id"],
    })
    params = {
        "response_type": "code",
        "client_id": LINE_CHANNEL_ID,
        "redirect_uri": LINE_REDIRECT_URI,
        "state": state,
        "scope": "profile openid",
        "nonce": nonce,
    }
    response = RedirectResponse(f"{LINE_AUTHORIZE}?{urlencode(params)}", status_code=302)
    response.set_cookie("ag_oauth", signed_state, httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=600)
    return response


@app.get("/auth/callback")
async def auth_callback(request: Request, code: str | None = None, state: str | None = None, error: str | None = None):
    if error:
        return RedirectResponse("/?login_error=" + error, status_code=303)
    if not code or not state:
        raise HTTPException(400, "LINE認証情報が不足しています。")
    signed = request.cookies.get("ag_oauth")
    try:
        oauth = oauth_serializer.loads(signed, max_age=600)
    except Exception:
        raise HTTPException(400, "ログイン状態を確認できません。最初からやり直してください。")
    if not secrets.compare_digest(str(oauth.get("state")), state):
        raise HTTPException(400, "認証状態が一致しません。")

    async with httpx.AsyncClient(timeout=15) as client:
        token_response = await client.post(LINE_TOKEN, data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": LINE_REDIRECT_URI,
            "client_id": LINE_CHANNEL_ID,
            "client_secret": LINE_CHANNEL_SECRET,
        }, headers={"Content-Type": "application/x-www-form-urlencoded"})
        if token_response.status_code != 200:
            log.error("LINE token exchange failed: %s", token_response.text[:500])
            raise HTTPException(401, "LINEログインに失敗しました。")
        token_data = token_response.json()
        id_token = token_data.get("id_token")
        if not id_token:
            raise HTTPException(401, "LINEから本人確認情報を取得できませんでした。")
        verify_response = await client.post(LINE_VERIFY, data={"id_token": id_token, "client_id": LINE_CHANNEL_ID})
        if verify_response.status_code != 200:
            log.error("LINE id token verify failed: %s", verify_response.text[:500])
            raise HTTPException(401, "LINEアカウントを確認できませんでした。")
        claims = verify_response.json()
        if claims.get("nonce") != oauth.get("nonce"):
            raise HTTPException(401, "LINE認証のnonceが一致しません。")
        profile_response = await client.get(LINE_PROFILE, headers={"Authorization": f"Bearer {token_data['access_token']}"})
        if profile_response.status_code != 200:
            raise HTTPException(401, "LINEプロフィールを取得できませんでした。")
        profile = profile_response.json()

    line_user_id = profile.get("userId") or claims.get("sub")
    if not line_user_id:
        raise HTTPException(401, "LINEユーザーIDを取得できませんでした。")

    if oauth.get("purpose") == "link_line_account":
        current_user = session_user(request)
        if not current_user or current_user.get("id") != oauth.get("uid"):
            raise HTTPException(401, "連携元アカウントを確認できません。元のアカウントでログインし直してください。")
        if current_user.get("line_user_id") == line_user_id:
            raise HTTPException(409, "このLINEアカウントは既にログイン中のアカウントです。")
        claimed_users = (
            db().table("users").select("id").eq("line_user_id", line_user_id).limit(1).execute().data or []
        )
        claimed_alias_user_id = db().rpc(
            "resolve_line_user_alias", {"p_line_user_id": line_user_id}
        ).execute().data
        if claimed_users and claimed_users[0]["id"] != current_user["id"]:
            raise HTTPException(409, "このLINEアカウントは別のAmongGayアカウントに登録済みです。")
        if claimed_alias_user_id and claimed_alias_user_id != current_user["id"]:
            raise HTTPException(409, "このLINEアカウントは別のAmongGayアカウントに連携済みです。")
        if current_user.get("is_guest"):
            if claimed_users or claimed_alias_user_id:
                raise HTTPException(409, "このLINEアカウントは別のAmongGayアカウントに登録済みです。")
            db().table("users").update({
                "line_user_id": line_user_id,
                "line_display_name": display_name,
                "line_picture_url": picture_url,
                "is_guest": False,
                "last_activity_at": now_utc().isoformat(),
            }).eq("id", current_user["id"]).execute()
        elif not claimed_users and not claimed_alias_user_id:
            linked_user_id = db().rpc(
                "claim_line_user_alias",
                {"p_line_user_id": line_user_id, "p_user_id": current_user["id"]},
            ).execute().data
            if linked_user_id != current_user["id"]:
                raise HTTPException(409, "このLINEアカウントは別のAmongGayアカウントに連携済みです。")
        response = RedirectResponse("/settings?account_link=success", status_code=303)
        response.delete_cookie("ag_oauth", path="/")
        return response

    display_name = profile.get("displayName") or "プレイヤー"
    picture_url = profile.get("pictureUrl")
    # Legacy migration aliases: only explicitly mapped LINE accounts resolve to
    # the canonical user. New users continue to use their own LINE identity.
    canonical_user_id = db().rpc(
        "resolve_line_user_alias", {"p_line_user_id": line_user_id}
    ).execute().data
    if canonical_user_id:
        existing_profile = db().table("users").select("profile_customized").eq("id", canonical_user_id).maybe_single().execute().data or {}
        update_data = {
            "line_display_name": display_name,
            "line_picture_url": picture_url,
            "last_login_at": now_utc().isoformat(),
        }
        if not existing_profile.get("profile_customized", False):
            update_data.update({"display_name": display_name, "picture_url": picture_url})
        if ADMIN_LINE_USER_ID and line_user_id == ADMIN_LINE_USER_ID:
            update_data["is_admin"] = True
        saved = (
            db().table("users")
            .update(update_data)
            .eq("id", canonical_user_id)
            .execute()
            .data
        )
    else:
        user_data = {
            "line_user_id": line_user_id,
            "display_name": display_name,
            "picture_url": picture_url,
            "line_display_name": display_name,
            "line_picture_url": picture_url,
            "profile_customized": False,
            "last_login_at": now_utc().isoformat(),
            "last_activity_at": now_utc().isoformat(),
            "is_guest": False,
        }
        if ADMIN_LINE_USER_ID and line_user_id == ADMIN_LINE_USER_ID:
            user_data["is_admin"] = True
        saved = db().table("users").upsert(user_data, on_conflict="line_user_id").execute().data
    if not saved:
        raise HTTPException(500, "ユーザー情報を保存できませんでした。")
    user = saved[0]
    invite_code = None
    invite_cookie = request.cookies.get("ag_invite")
    if invite_cookie:
        try:
            invite_data = serializer.loads(invite_cookie, max_age=60 * 60 * 24)
            candidate = str(invite_data.get("room_code") or "").upper()
            if candidate and db().table("rooms").select("id").eq("room_code", candidate).in_("status", ["waiting", "running"]).maybe_single().execute().data:
                invite_code = candidate
        except Exception:
            invite_code = None
    target = "/invite/" + quote(invite_code, safe="") if invite_code else safe_internal_path(oauth.get("next") or "/home")
    response = RedirectResponse(target, status_code=303)
    response.set_cookie("ag_session", serializer.dumps({"uid": user["id"]}), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=60 * 60 * 24 * 365, path="/")
    response.delete_cookie("ag_oauth", path="/")
    response.delete_cookie("ag_invite", path="/")
    return response


@app.post("/auth/logout")
async def auth_logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie("ag_session", path="/")
    return response


@app.get("/api/me")
async def api_me(user: dict = Depends(require_user)):
    return {"user": user, "is_admin": user_is_admin(user)}


@app.get("/api/me/accounts")
async def get_my_linked_accounts(user: dict = Depends(require_user)):
    line_id = str(user.get("line_user_id") or "")
    is_google_primary = line_id.startswith("google:")
    return {
        "accounts": {
            "line": bool(line_id and not is_google_primary and not line_id.startswith("guest:")),
            "google": bool(user.get("google_sub")),
            "guest": bool(user.get("is_guest")),
        }
    }


@app.put("/api/me/profile")
async def update_my_profile(body: ProfileSettingsBody, user: dict = Depends(require_user)):
    display_name = body.display_name.strip()
    if not display_name:
        raise HTTPException(400, "表示名を入力してください。")
    profile_comment = body.profile_comment.strip()
    saved = db().table("users").update({
        "display_name": display_name,
        "profile_comment": profile_comment,
        "profile_customized": True,
    }).eq("id", user["id"]).execute().data
    if not saved:
        raise HTTPException(500, "プロフィールを保存できませんでした。")
    return {"ok": True, "user": saved[0]}


@app.post("/api/me/avatar")
async def upload_my_avatar(file: UploadFile = File(...), user: dict = Depends(require_user)):
    content_type = (file.content_type or "").lower()
    allowed = {
        "image/jpeg": (".jpg", lambda b: b.startswith(bytes.fromhex("FFD8FF"))),
        "image/png": (".png", lambda b: b.startswith(bytes.fromhex("89504E470D0A1A0A"))),
        "image/webp": (".webp", lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    }
    if content_type not in allowed:
        raise HTTPException(415, "JPEG・PNG・WebP画像を選択してください。")
    data = await file.read(5 * 1024 * 1024 + 1)
    if not data or len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "画像は5MB以下にしてください。")
    extension, validator = allowed[content_type]
    if not validator(data):
        raise HTTPException(415, "画像ファイルの形式を確認できませんでした。")
    path = f"{user['id']}/{secrets.token_hex(12)}{extension}"
    try:
        storage = db().storage.from_("user-avatars")
        storage.upload(path, data, file_options={"content-type": content_type, "cache-control": "31536000", "upsert": "true"})
        public_url = storage.get_public_url(path)
        saved = db().table("users").update({"picture_url": public_url, "profile_customized": True}).eq("id", user["id"]).execute().data
        if not saved:
            raise RuntimeError("profile update returned no row")
    except Exception:
        log.exception("avatar upload failed")
        raise HTTPException(500, "アイコンを保存できませんでした。")
    return {"ok": True, "picture_url": public_url}


@app.post("/api/me/profile/reset")
async def reset_my_profile(user: dict = Depends(require_user)):
    if user.get("is_guest"):
        raise HTTPException(400, "ゲストアカウントにはLINEプロフィールがありません。")
    saved = db().table("users").update({
        "display_name": user.get("line_display_name") or "プレイヤー",
        "picture_url": user.get("line_picture_url"),
        "profile_customized": False,
    }).eq("id", user["id"]).execute().data
    if not saved:
        raise HTTPException(500, "LINEプロフィールに戻せませんでした。")
    return {"ok": True}


@app.get("/api/notifications/config")
async def notification_config(user: dict = Depends(require_user)):
    return {"public_key": VAPID_PUBLIC_KEY, "configured": bool(VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY)}


@app.get("/api/notifications/settings")
async def get_notification_settings(user: dict = Depends(require_user)):
    row = db().table("notification_preferences").select("preferences").eq("user_id", user["id"]).maybe_single().execute().data
    return {"preferences": normalized_notification_preferences(row.get("preferences") if row else None)}


@app.put("/api/notifications/settings")
async def update_notification_settings(body: NotificationSettingsBody, user: dict = Depends(require_user)):
    preferences = normalized_notification_preferences(body.preferences)
    db().table("notification_preferences").upsert({
        "user_id": user["id"], "preferences": preferences, "updated_at": now_utc().isoformat()
    }, on_conflict="user_id").execute()
    return {"ok": True, "preferences": preferences}


@app.post("/api/notifications/subscribe")
async def subscribe_notifications(body: PushSubscriptionBody, user: dict = Depends(require_user)):
    if not (VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY):
        raise HTTPException(503, "プッシュ通知のサーバー設定が完了していません。")
    if not body.endpoint.startswith("https://"):
        raise HTTPException(400, "通知先URLが不正です。")
    p256dh, auth = body.keys.get("p256dh"), body.keys.get("auth")
    if not p256dh or not auth:
        raise HTTPException(400, "通知の暗号化情報が不足しています。")
    db().table("push_subscriptions").upsert({
        "user_id": user["id"], "endpoint": body.endpoint, "p256dh": p256dh, "auth": auth,
        "updated_at": now_utc().isoformat()
    }, on_conflict="endpoint").execute()
    return {"ok": True}


@app.post("/api/notifications/unsubscribe")
async def unsubscribe_notifications(body: PushUnsubscribeBody, user: dict = Depends(require_user)):
    db().table("push_subscriptions").delete().eq("user_id", user["id"]).eq("endpoint", body.endpoint).execute()
    return {"ok": True}


@app.post("/api/notifications/test")
async def test_notification(user: dict = Depends(require_user)):
    if not (VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY):
        raise HTTPException(503, "プッシュ通知のサーバー設定が完了していません。")
    rows = db().table("push_subscriptions").select("id,user_id,endpoint,p256dh,auth").eq("user_id", user["id"]).execute().data or []
    if not rows:
        raise HTTPException(409, "この端末の通知が有効になっていません。")
    await send_push_to_users([user["id"]], "personal", "AmongGayの通知テスト", "プッシュ通知が正常に届きました。", "/home", force=True)
    return {"ok": True}


@app.get("/api/my-rooms")
async def my_rooms(user: dict = Depends(require_user)):
    memberships = db().table("room_members").select("room_id,member_role,joined_at").eq("user_id", user["id"]).order("joined_at", desc=True).execute().data or []
    identity_links = db().rpc("list_room_identity_links_for_alias", {
        "p_alias_user_id": user["id"]
    }).execute().data or []
    canonical_ids = list({item["canonical_user_id"] for item in identity_links if item.get("canonical_user_id")})
    if canonical_ids:
        linked_memberships = db().table("room_members").select("room_id,member_role,joined_at").in_("user_id", canonical_ids).execute().data or []
        known_room_ids = {item["room_id"] for item in memberships}
        memberships.extend(item for item in linked_memberships if item["room_id"] not in known_room_ids)
    if not memberships:
        log.info("my-rooms: memberships=0 rooms=0")
        return {"rooms": []}
    room_ids = [item["room_id"] for item in memberships]
    rows = db().table("rooms").select("id,room_code,owner_id,status,max_players,created_at").in_("id", room_ids).in_("status", ["waiting", "running"]).order("created_at", desc=True).execute().data or []
    roles = {item["room_id"]: item["member_role"] for item in memberships}
    output = []
    for room in rows:
        count = db().table("room_members").select("id", count="exact").eq("room_id", room["id"]).execute()
        room["member_count"] = count.count or 0
        room["member_role"] = roles.get(room["id"], "member")
        output.append(room)
    log.info("my-rooms: memberships=%d active_rooms=%d", len(memberships), len(output))
    return {"rooms": output}

@app.post("/api/rooms")
async def create_room(body: CreateRoomBody, user: dict = Depends(require_user)):
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(10):
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        try:
            inserted = db().table("rooms").insert({"room_code": code, "owner_id": user["id"], "status": "waiting", "max_players": body.max_players}).execute().data
            room = inserted[0]
            db().table("room_members").insert({"room_id": room["id"], "user_id": user["id"], "member_role": "owner"}).execute()
            templates = db().table("task_catalog").select("name,enabled").eq("enabled", True).execute().data or []
            if templates:
                db().table("room_tasks").insert([
                    {"room_id": room["id"], "name": item["name"], "enabled": True}
                    for item in templates if item.get("name")
                ]).execute()
            add_event(room["id"], f"{user['display_name']}がルームを作成しました。")
            return {"room": room}
        except Exception as exc:
            if _ < 9:
                continue
            log.exception("room creation failed")
            raise HTTPException(500, "ルームを作成できませんでした。") from exc
    raise HTTPException(500, "ルームコードを発行できませんでした。")


@app.post("/api/rooms/{code}/join")
async def join_room(code: str, separate: bool = False, user: dict = Depends(require_user)):
    room = get_room(code)
    if room["status"] not in ["waiting", "running"]:
        raise HTTPException(409, "このルームは現在参加できません。")

    effective_id = room_identity_user_id(room["id"], user["id"])
    existing = get_member(room["id"], effective_id)
    if existing:
        user["id"] = effective_id
    else:
        # Exact-name matches are a prompt only; never merge automatically.
        members = room_players(room["id"])
        matches = [
            m for m in members
            if m.get("display_name") == user.get("display_name")
            and m.get("user_id") != user["id"]
        ]
        if matches and not separate:
            candidate = matches[0]
            return {
                "needs_identity_confirmation": True,
                "candidate": {
                    "user_id": candidate["user_id"],
                    "display_name": candidate.get("display_name") or user["display_name"],
                },
            }

    joined_now = False
    joined_game = False
    async with room_lock(room["id"]):
        room = get_room(code)
        effective_id = room_identity_user_id(room["id"], user["id"])
        user["id"] = effective_id
        existing = get_member(room["id"], effective_id)
        session = game_session(room["id"]) if room["status"] == "running" else None
        player_rows = (
            db().table("players").select("id").eq("room_id", room["id"])
            .eq("user_id", effective_id).limit(1).execute().data or []
        )
        already_in_game = bool(player_rows)
        can_join_running_game = bool(
            session and session.get("status") == "running"
            and session.get("phase") == "playing"
            and not session.get("meeting_end_at")
            and not session.get("sabotage_end_at")
            and not session.get("kill_notify_at")
        )
        if not existing:
            count = db().table("room_members").select("id", count="exact").eq("room_id", room["id"]).execute().count or 0
            if count >= room["max_players"]:
                raise HTTPException(409, "ルームが満員です。")
            initial_role = "member" if room["status"] == "waiting" or can_join_running_game else "spectator"
            db().table("room_members").insert({
                "room_id": room["id"], "user_id": effective_id, "member_role": initial_role
            }).execute()
            joined_now = True

        if room["status"] == "running" and can_join_running_game and not already_in_game:
            enabled = (
                db().table("room_tasks").select("name").eq("room_id", room["id"])
                .eq("enabled", True).execute().data or []
            )
            task_names = [item["name"] for item in enabled if item.get("name")]
            if len(task_names) < 3:
                raise HTTPException(409, "途中参加用のタスクを用意できません。管理者に連絡してください。")
            chosen = random.sample(task_names, 3)
            db().table("players").insert({
                "room_id": room["id"], "user_id": effective_id,
                "display_name": user["display_name"], "role": "crew", "alive": True,
                "tasks": [{"number": i + 1, "name": name, "completed": False} for i, name in enumerate(chosen)],
                "completed_tasks": 0,
            }).execute()
            db().table("game_sessions").update({
                "total_tasks": int(session.get("total_tasks") or 0) + 3,
                "updated_at": now_utc().isoformat(),
            }).eq("id", session["id"]).execute()
            db().table("room_members").update({"member_role": "member"}).eq(
                "room_id", room["id"]
            ).eq("user_id", effective_id).execute()
            add_event(room["id"], f"{user['display_name']}がアナルーとして途中参加しました。")
            joined_game = True
        elif room["status"] == "running" and already_in_game:
            db().table("room_members").update({"member_role": "member"}).eq(
                "room_id", room["id"]
            ).eq("user_id", effective_id).eq("member_role", "spectator").execute()
            joined_game = True
        elif joined_now:
            add_event(room["id"], f"{user['display_name']}が{'観戦者として' if room['status'] == 'running' else ''}参加しました。")

    if joined_now:
        await send_room_push(
            room["id"], "room_activity", "ルーム参加",
            f"{user['display_name']}が参加しました。", f"/rooms/{quote(room['room_code'], safe='')}"
        )
    await broadcast(room["room_code"])
    final_member = get_member(room["id"], effective_id)
    is_spectator = bool(final_member and final_member.get("member_role") == "spectator" and not (already_in_game or joined_game))
    return {
        "ok": True, "room_code": room["room_code"], "spectator": is_spectator,
        "joined_game": joined_game, "member_role": final_member.get("member_role") if final_member else None,
    }


@app.post("/api/rooms/{code}/identity/request")
async def request_room_identity(code: str, body: dict, user: dict = Depends(require_user)):
    room = get_room(code)
    candidate_id = str(body.get("candidate_user_id") or "")
    if not candidate_id or candidate_id == user["id"]:
        raise HTTPException(400, "確認対象が正しくありません。")
    if get_member(room["id"], user["id"]):
        raise HTTPException(409, "すでにこのルームに参加しています。")
    candidate = get_member(room["id"], candidate_id)
    if not candidate:
        raise HTTPException(404, "確認対象の参加者が見つかりません。")
    rows = db().table("users").select("id,display_name").eq("id", candidate_id).limit(1).execute().data or []
    if not rows or rows[0].get("display_name") != user.get("display_name"):
        raise HTTPException(409, "表示名が一致しません。もう一度ルームに参加してください。")
    try:
        db().rpc("create_room_identity_request", {
            "p_room_id": room["id"], "p_requester_user_id": user["id"],
            "p_canonical_user_id": candidate_id,
        }).execute()
    except Exception as exc:
        raise HTTPException(409, "本人確認リクエストを作成できませんでした。") from exc
    await send_push_to_users([candidate_id], "room_activity", "本人確認のお願い",
        f"ルーム {room['room_code']} に同じ表示名の参加希望者がいます。ルーム内で承認してください。",
        f"/rooms/{quote(room['room_code'], safe='')}", force=True)
    return {"ok": True, "pending_approval": True}


@app.post("/api/rooms/{code}/identity/respond/{request_id}")
async def respond_room_identity(code: str, request_id: str, body: dict, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    approved = bool(body.get("approved"))
    result = db().rpc("respond_room_identity_request", {
        "p_room_id": room["id"], "p_request_id": request_id,
        "p_canonical_user_id": user["id"], "p_approved": approved,
    }).execute().data
    if not result:
        raise HTTPException(404, "本人確認リクエストが見つからないか、すでに処理されています。")
    add_event(room["id"], "同じ表示名の本人確認が承認されました。" if approved else "同じ表示名の本人確認は承認されませんでした。")
    await broadcast(room["room_code"])
    return {"ok": True, "approved": approved}

@app.get("/invite/{code}", response_class=HTMLResponse)
async def invite_page(request: Request, code: str):
    room = get_room(code)
    if room.get("status") not in ["waiting", "running"]:
        raise HTTPException(410, "この招待リンクは現在利用できません。")
    user = session_user(request)
    if not user:
        response = RedirectResponse("/auth/login", status_code=303)
        response.set_cookie("ag_invite", serializer.dumps({"room_code": room["room_code"]}), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=60 * 60 * 24, path="/")
        return response
    count = db().table("room_members").select("id", count="exact").eq("room_id", room["id"]).execute().count or 0
    return templates.TemplateResponse(request=request, name="invite.html", context={"request": request, "user": user, "room": room, "member_count": count, "already_member": bool(get_member(room["id"], user["id"]))})


@app.post("/invite/{code}/join")
async def accept_room_invite(code: str, request: Request):
    user = require_user(request)
    result = await join_room(code, user=user)
    if result.get("needs_identity_confirmation"):
        room = get_room(code)
        count = db().table("room_members").select("id", count="exact").eq("room_id", room["id"]).execute().count or 0
        return templates.TemplateResponse(request=request, name="invite.html", context={
            "request": request, "user": user, "room": room, "member_count": count,
            "already_member": False, "identity_candidate": result["candidate"],
        })
    return RedirectResponse("/rooms/" + quote(code.upper(), safe=""), status_code=303)


@app.post("/api/rooms/{code}/leave")
async def leave_room(code: str, user: dict = Depends(require_user)):
    room = get_room(code)
    member = get_member(room["id"], user["id"])
    if not member:
        return {"ok": True}
    async with room_lock(room["id"]):
        session = game_session(room["id"])
        if room["owner_id"] == user["id"]:
            if session and session.get("status") == "running":
                raise HTTPException(409, "ゲーム進行中はルームを解散できません。先にゲームを終了してください。")
            db().table("rooms").update({"status": "closed"}).eq("id", room["id"]).execute()
            add_event(room["id"], "ルーム管理者がルームを閉鎖しました。")
            await send_room_push(room["id"], "room_activity", "ルーム閉鎖", f"ルーム {room['room_code']} が閉鎖されました。", "/home")
        else:
            # A player leaving during a game is treated as eliminated, so they
            # cannot remain counted as alive for victory checks.
            if session and session.get("status") == "running":
                db().table("players").update({"alive": False, "vote": None}).eq("room_id", room["id"]).eq("user_id", user["id"]).execute()
                db().table("players").update({"vote": None}).eq("room_id", room["id"]).eq("vote", user["id"]).execute()
            db().table("room_members").delete().eq("id", member["id"]).execute()
            add_event(room["id"], f"{user['display_name']}が退出しました。")
            await send_room_push(room["id"], "room_activity", "ルーム退出", f"{user['display_name']}が退出しました。", f"/rooms/{quote(room['room_code'], safe='')}")
            if session and session.get("status") == "running":
                won, message = check_win(room)
                if won:
                    await finish_game(room, message)
    await broadcast(room["room_code"])
    return {"ok": True}


def room_players(room_id: str) -> list[dict]:
    members = db().table("room_members").select("user_id,member_role,joined_at,users(id,display_name,picture_url,profile_comment)").eq("room_id", room_id).order("joined_at").execute().data or []
    result = []
    for m in members:
        u = m.get("users") or {}
        result.append({
            "user_id": m["user_id"],
            "display_name": u.get("display_name", "プレイヤー"),
            "picture_url": u.get("picture_url"),
            "profile_comment": u.get("profile_comment") or "",
            "member_role": m.get("member_role"),
        })
    return result


def game_session(room_id: str) -> dict | None:
    rows = db().table("game_sessions").select("*").eq("room_id", room_id).limit(1).execute().data or []
    return rows[0] if rows else None


def safe_game_state(room: dict, user: dict) -> dict:
    session = game_session(room["id"])
    players = db().table("players").select("user_id,display_name,alive,role,tasks,completed_tasks,vote").eq("room_id", room["id"]).order("created_at").execute().data or []
    me = next((p for p in players if p["user_id"] == user["id"]), None)
    membership = get_member(room["id"], user["id"])
    is_spectator = bool(membership and membership.get("member_role") == "spectator" and not me)
    events = db().table("game_events").select("event_type,message,created_at").eq("room_id", room["id"]).order("created_at", desc=True).limit(12).execute().data or []
    public_players = [{"user_id": p["user_id"], "display_name": p["display_name"], "alive": p["alive"], "has_voted": bool(p.get("vote"))} for p in players]
    room_tasks = db().table("room_tasks").select("id,name,enabled").eq("room_id", room["id"]).order("created_at").execute().data or []
    state = {"room": {"room_code": room["room_code"], "status": room["status"], "owner_id": room["owner_id"], "max_players": room["max_players"]}, "members": room_players(room["id"]), "players": public_players, "events": list(reversed(events)), "room_tasks": room_tasks, "session": None, "member_role": membership.get("member_role") if membership else None, "spectator": is_spectator}
    if session:
        state["session"] = {k: session.get(k) for k in ["status", "phase", "imposter_count", "total_tasks", "completed_tasks", "meeting_end_at", "sabotage_text", "sabotage_end_at", "kill_notify_at"]}
    pending_identity = db().rpc("list_room_identity_requests", {
        "p_room_id": room["id"],
        "p_canonical_user_id": room_identity_user_id(room["id"], user["id"]),
    }).execute().data or []
    state["identity_requests"] = pending_identity
    if me:
        state["me"] = {"role": me.get("role"), "alive": me.get("alive"), "tasks": me.get("tasks") or [], "completed_tasks": me.get("completed_tasks", 0), "vote": me.get("vote")}
        if me.get("role") == "imposter":
            state["me"]["imposter_teammates"] = [p["display_name"] for p in players if p.get("role") == "imposter" and p["user_id"] != user["id"]]
            state["kill_targets"] = [
                {"user_id": p["user_id"], "display_name": p["display_name"]}
                for p in players if p.get("role") == "crew" and p.get("alive")
            ]
    else:
        state["me"] = None
    return state


@app.get("/api/rooms/{code}/members/{target_user_id}/profile")
async def room_member_profile(code: str, target_user_id: str, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    target_member = get_member(room["id"], target_user_id)
    if not target_member:
        raise HTTPException(404, "このルームのメンバーではありません。")
    effective_target_id = room_identity_user_id(room["id"], target_user_id)
    profile = db().table("users").select(
        "id,display_name,picture_url,profile_comment"
    ).eq("id", effective_target_id).maybe_single().execute().data
    if not profile:
        raise HTTPException(404, "プロフィールが見つかりません。")
    now_jst = datetime.now(JST)
    current_month_start = now_jst.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    previous_month_start = (current_month_start - timedelta(days=1)).replace(day=1)
    current_month_utc = current_month_start.astimezone(timezone.utc).isoformat()
    previous_month_utc = previous_month_start.astimezone(timezone.utc).isoformat()
    current_results = (
        db().table("game_results").select("role,won")
        .eq("user_id", effective_target_id).gte("ended_at", current_month_utc)
        .execute().data or []
    )
    previous_results = (
        db().table("game_results").select("role,won")
        .eq("user_id", effective_target_id).gte("ended_at", previous_month_utc)
        .lt("ended_at", current_month_utc)
        .execute().data or []
    )
    monthly_wins = {
        "crew": sum(1 for item in current_results if item.get("role") == "crew" and item.get("won")),
        "imposter": sum(1 for item in current_results if item.get("role") == "imposter" and item.get("won")),
    }
    previous_month_wins = {
        "crew": sum(1 for item in previous_results if item.get("role") == "crew" and item.get("won")),
        "imposter": sum(1 for item in previous_results if item.get("role") == "imposter" and item.get("won")),
    }
    return {
        "profile": {
            "display_name": profile.get("display_name") or "プレイヤー",
            "picture_url": profile.get("picture_url"),
            "profile_comment": profile.get("profile_comment") or "",
            "joined_at": target_member.get("joined_at"),
            "monthly_wins": monthly_wins,
            "previous_month_wins": previous_month_wins,
        }
    }


@app.get("/api/rooms/{code}/state")
async def room_state(code: str, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    return safe_game_state(room, user)


@app.post("/api/rooms/{code}/tasks")
async def add_room_task(code: str, body: RoomTaskBody, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    if not is_room_owner(room, user):
        raise HTTPException(403, "ルーム管理者のみタスクを編集できます。")
    if room["status"] != "waiting":
        raise HTTPException(409, "ゲーム開始後はタスクを変更できません。")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "タスク名を入力してください。")
    try:
        row = db().table("room_tasks").insert({"room_id": room["id"], "name": name, "enabled": True}).execute().data[0]
    except Exception as exc:
        log.exception("room task insert failed")
        raise HTTPException(409, "同じ名前のタスクがすでに登録されているか、保存に失敗しました。") from exc
    await broadcast(room["room_code"])
    return {"task": row}


@app.patch("/api/rooms/{code}/tasks/{task_id}")
async def update_room_task(code: str, task_id: str, body: RoomTaskUpdateBody, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    if not is_room_owner(room, user):
        raise HTTPException(403, "ルーム管理者のみタスクを編集できます。")
    if room["status"] != "waiting":
        raise HTTPException(409, "ゲーム開始後はタスクを変更できません。")
    result = db().table("room_tasks").update({"enabled": body.enabled}).eq("id", task_id).eq("room_id", room["id"]).execute().data
    if not result:
        raise HTTPException(404, "タスクが見つかりません。")
    await broadcast(room["room_code"])
    return {"ok": True}


@app.delete("/api/rooms/{code}/tasks/{task_id}")
async def delete_room_task(code: str, task_id: str, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    if not is_room_owner(room, user):
        raise HTTPException(403, "ルーム管理者のみタスクを編集できます。")
    if room["status"] != "waiting":
        raise HTTPException(409, "ゲーム開始後はタスクを変更できません。")
    result = db().table("room_tasks").delete().eq("id", task_id).eq("room_id", room["id"]).execute().data
    if not result:
        raise HTTPException(404, "タスクが見つかりません。")
    await broadcast(room["room_code"])
    return {"ok": True}


@app.post("/api/rooms/{code}/start")
async def start_game(code: str, body: StartBody, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    if not is_room_owner(room, user):
        raise HTTPException(403, "ルーム管理者のみ開始できます。")
    async with room_lock(room["id"]):
        if room["status"] == "running":
            raise HTTPException(409, "ゲームはすでに進行中です。")
        members = room_players(room["id"])
        if len(members) < 3:
            raise HTTPException(400, "ゲーム開始には3人以上必要です。")
        if body.imposter_count >= len(members):
            raise HTTPException(400, "チンポスター人数は参加者数未満にしてください。")
        enabled = db().table("room_tasks").select("name").eq("room_id", room["id"]).eq("enabled", True).execute().data or []
        task_names = [x["name"] for x in enabled if x.get("name")]
        if len(task_names) < 3:
            raise HTTPException(400, f"このルームで有効なタスクが{len(task_names)}種類しかありません。3種類以上登録してください。")
        imposters = set(random.sample([m["user_id"] for m in members], body.imposter_count))
        player_rows = []
        crew_count = len(members) - body.imposter_count
        total_tasks = crew_count * 3
        for m in members:
            role = "imposter" if m["user_id"] in imposters else "crew"
            chosen = random.sample(task_names, 3)
            player_rows.append({"room_id": room["id"], "user_id": m["user_id"], "display_name": m["display_name"], "role": role, "alive": True, "tasks": [{"number": i + 1, "name": name, "completed": False} for i, name in enumerate(chosen)], "completed_tasks": 0})
        # Promote previous spectators to regular room members for this new round.
        db().table("room_members").update({"member_role": "member"}).eq("room_id", room["id"]).eq("member_role", "spectator").execute()
        db().table("players").delete().eq("room_id", room["id"]).execute()
        db().table("players").insert(player_rows).execute()
        old = game_session(room["id"])
        session_data = {"room_id": room["id"], "status": "running", "phase": "playing", "imposter_count": body.imposter_count, "total_tasks": total_tasks, "completed_tasks": 0, "meeting_end_at": None, "sabotage_text": None, "sabotage_end_at": None, "kill_target_user_id": None, "kill_notify_at": None, "kill_actor_user_id": None, "updated_at": now_utc().isoformat()}
        if old:
            db().table("game_sessions").update(session_data).eq("id", old["id"]).execute()
        else:
            db().table("game_sessions").insert(session_data).execute()
        db().table("rooms").update({"status": "running"}).eq("id", room["id"]).execute()
        add_event(room["id"], f"ゲーム開始！参加者{len(members)}人、チンポスター{body.imposter_count}人。")
    await send_room_push(room["id"], "game_start", "ゲーム開始", f"ルーム {room['room_code']} のゲームが始まりました。", f"/rooms/{quote(room['room_code'], safe='')}")
    await broadcast(room["room_code"])
    return {"ok": True}


async def finish_game(room: dict, message: str):
    session = game_session(room["id"])
    if session and session.get("status") == "running":
        # Record only games with an actual winning side. Admin-forced endings
        # do not count as wins. Results are unique per session and player.
        winning_role = None
        if "アナルー陣営の勝利" in message:
            winning_role = "crew"
        elif "チンポスター陣営の勝利" in message:
            winning_role = "imposter"
        if winning_role:
            participants = db().table("players").select("user_id,role").eq("room_id", room["id"]).execute().data or []
            ended_at = now_utc().isoformat()
            result_rows = [{
                "session_id": session["id"],
                "room_id": room["id"],
                "user_id": player["user_id"],
                "role": player["role"],
                "won": player["role"] == winning_role,
                "ended_at": ended_at,
            } for player in participants if player.get("role") in ("crew", "imposter")]
            if result_rows:
                db().table("game_results").upsert(result_rows, on_conflict="session_id,user_id,ended_at", ignore_duplicates=True).execute()
        db().table("game_sessions").update({
            "status": "finished", "phase": "finished",
            "meeting_end_at": None, "sabotage_end_at": None,
            "kill_notify_at": None, "kill_target_user_id": None,
            "kill_actor_user_id": None, "updated_at": now_utc().isoformat(),
        }).eq("id", session["id"]).execute()
    # A spectator is only excluded from the round currently in progress.
    # Once the round ends, promote them so they can join the next round normally.
    db().table("room_members").update({"member_role": "member"}).eq("room_id", room["id"]).eq("member_role", "spectator").execute()
    db().table("rooms").update({"status": "waiting"}).eq("id", room["id"]).execute()
    add_event(room["id"], message, "result")
    await send_room_push(room["id"], "game_end", "ゲーム終了", message[:180], f"/rooms/{quote(room['room_code'], safe='')}")
    await broadcast(room["room_code"])


def check_win(room: dict) -> tuple[bool, str | None]:
    players = db().table("players").select("role,alive").eq("room_id", room["id"]).execute().data or []
    alive = [p for p in players if p.get("alive")]
    imps = sum(1 for p in alive if p.get("role") == "imposter")
    crews = sum(1 for p in alive if p.get("role") == "crew")
    session = game_session(room["id"])
    if not players:
        return False, None
    if imps == 0:
        return True, "【アナルー陣営の勝利！】チンポスターが全員脱落しました。"
    if imps >= crews:
        return True, "【チンポスター陣営の勝利！】チンポスターの人数がアナルー以上になりました。"
    if session and session.get("total_tasks", 0) > 0 and session.get("completed_tasks", 0) >= session.get("total_tasks", 0):
        return True, "【アナルー陣営の勝利！】すべてのタスクが完了しました。"
    return False, None


@app.post("/api/rooms/{code}/end")
async def owner_end_game(code: str, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    if not is_room_owner(room, user):
        raise HTTPException(403, "ルーム管理者のみ終了できます。")
    await finish_game(room, "ルーム管理者がゲームを終了しました。")
    return {"ok": True}


@app.post("/api/rooms/{code}/close")
async def close_room(code: str, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    if not is_room_owner(room, user):
        raise HTTPException(403, "ルーム管理者のみ解散できます。")
    async with room_lock(room["id"]):
        room = get_room(code)
        session = game_session(room["id"])
        if room.get("status") == "closed":
            return {"ok": True}
        if session and session.get("status") == "running":
            raise HTTPException(409, "ゲーム進行中はルームを解散できません。先にゲームを終了してください。")
        db().table("rooms").update({"status": "closed"}).eq("id", room["id"]).execute()
        add_event(room["id"], "ルーム管理者がルームを解散しました。")
        await send_room_push(room["id"], "room_activity", "ルーム解散", f"ルーム {room['room_code']} が解散されました。", "/home")
    await broadcast(room["room_code"])
    return {"ok": True}


@app.post("/api/rooms/{code}/tasks/{number}/complete")
async def complete_task(code: str, number: int, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    async with room_lock(room["id"]):
        session = game_session(room["id"])
        if not session or session["status"] != "running":
            raise HTTPException(409, "ゲーム中ではありません。")
        if session.get("meeting_end_at"):
            raise HTTPException(409, "会議中はタスクを完了できません。")
        player = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", user["id"]).maybe_single().execute().data
        if not player:
            raise HTTPException(403, "ゲーム参加者ではありません。")
        if player["role"] == "imposter" and not player["alive"]:
            raise HTTPException(403, "脱落したチンポスターはタスクを完了できません。")
        tasks = player.get("tasks") or []
        task = next((t for t in tasks if int(t.get("number", 0)) == number), None)
        if not task:
            raise HTTPException(404, "タスクが見つかりません。")
        if task.get("completed"):
            raise HTTPException(409, "このタスクは完了済みです。")
        task["completed"] = True
        completed_count = sum(bool(t.get("completed")) for t in tasks)
        db().table("players").update({"tasks": tasks, "completed_tasks": completed_count}).eq("id", player["id"]).execute()
        if player["role"] == "crew":
            db().table("game_sessions").update({"completed_tasks": session.get("completed_tasks", 0) + 1, "updated_at": now_utc().isoformat()}).eq("id", session["id"]).execute()
        add_event(room["id"], f"{player['display_name']}がタスクを完了しました。")
        await send_room_push(room["id"], "task_complete", "タスク完了", f"{player['display_name']}がタスクを完了しました。", f"/rooms/{quote(room['room_code'], safe='')}")
    won, msg = check_win(room)
    if won:
        await finish_game(room, msg)
    else:
        await broadcast(room["room_code"])
    return {"ok": True}


@app.post("/api/rooms/{code}/kill")
async def kill_player(code: str, body: KillBody, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    async with room_lock(room["id"]):
        session = game_session(room["id"])
        if not session or session["status"] != "running":
            raise HTTPException(409, "ゲーム中ではありません。")
        if session.get("meeting_end_at"):
            raise HTTPException(409, "会議中は殺害できません。")
        if session.get("kill_notify_at"):
            raise HTTPException(409, "殺害のクールタイム中です。")
        if session.get("sabotage_end_at"):
            raise HTTPException(409, "サボタージュ発生中は実行できません。")
        actor = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", user["id"]).maybe_single().execute().data
        target = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", body.target_user_id).maybe_single().execute().data
        if not actor or actor.get("role") != "imposter" or not actor.get("alive"):
            raise HTTPException(403, "生存中のチンポスターのみ実行できます。")
        if not target or not target.get("alive") or target["user_id"] == user["id"]:
            raise HTTPException(400, "対象プレイヤーを選択できません。")
        if target.get("role") == "imposter":
            raise HTTPException(400, "チンポスター同士は脱落させられません。")
        notify_at = iso_after(minutes=5)
        db().table("players").update({"alive": False}).eq("id", target["id"]).execute()
        db().table("game_sessions").update({"kill_target_user_id": target["user_id"], "kill_actor_user_id": user["id"], "kill_notify_at": notify_at, "updated_at": now_utc().isoformat()}).eq("id", session["id"]).execute()
        add_event(room["id"], "プレイヤーが脱落しました。脱落通知は5分後に公開されます。", "hidden_action")
    await broadcast(room["room_code"])
    return {"ok": True, "message": "対象者は脱落しました。通知は5分後です。"}


@app.post("/api/rooms/{code}/meeting")
async def start_meeting(code: str, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    async with room_lock(room["id"]):
        session = game_session(room["id"])
        if not session or session["status"] != "running":
            raise HTTPException(409, "ゲーム中ではありません。")
        if session.get("meeting_end_at"):
            raise HTTPException(409, "会議はすでに進行中です。")
        if session.get("kill_notify_at") or session.get("sabotage_end_at"):
            raise HTTPException(409, "脱落通知待ち、またはサボタージュ発生中は会議を開始できません。")
        player = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", user["id"]).maybe_single().execute().data
        alive_count = db().table("players").select("id", count="exact").eq("room_id", room["id"]).eq("alive", True).execute().count or 0
        if not player or not player.get("alive") or alive_count < 2:
            raise HTTPException(403, "生存しているプレイヤーのみ会議を開始できます。")
        db().table("players").update({"vote": None}).eq("room_id", room["id"]).execute()
        end_at = iso_after(minutes=5)
        db().table("game_sessions").update({"meeting_end_at": end_at, "phase": "meeting", "updated_at": now_utc().isoformat()}).eq("id", session["id"]).execute()
        add_event(room["id"], "会議が開始されました。5分以内に投票してください。")
    await send_room_push(room["id"], "meeting_start", "会議開始", f"ルーム {room['room_code']} で会議が始まりました。", f"/rooms/{quote(room['room_code'], safe='')}")
    await broadcast(room["room_code"])
    return {"ok": True, "end_at": end_at}


@app.post("/api/rooms/{code}/vote")
async def cast_vote(code: str, body: VoteBody, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    async with room_lock(room["id"]):
        session = game_session(room["id"])
        if not session or session["status"] != "running" or not session.get("meeting_end_at"):
            raise HTTPException(409, "会議中ではありません。")
        voter = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", user["id"]).maybe_single().execute().data
        target = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", body.target_user_id).maybe_single().execute().data
        if not voter or not voter.get("alive"):
            raise HTTPException(403, "生存プレイヤーのみ投票できます。")
        if not target or not target.get("alive") or target["user_id"] == user["id"]:
            raise HTTPException(400, "投票対象が不正です。")
        if voter.get("vote"):
            raise HTTPException(409, "すでに投票しています。")
        db().table("players").update({"vote": target["user_id"]}).eq("id", voter["id"]).execute()
        add_event(room["id"], f"{voter['display_name']}が投票しました。")
        await send_room_push(room["id"], "vote_cast", "投票", f"{voter['display_name']}が投票しました。", f"/rooms/{quote(room['room_code'], safe='')}")
    await broadcast(room["room_code"])
    return {"ok": True}


async def finish_meeting(room: dict):
    players = db().table("players").select("*").eq("room_id", room["id"]).execute().data or []
    alive = [p for p in players if p.get("alive")]
    counts: dict[str, int] = {}
    for p in alive:
        target = p.get("vote")
        if target and any(x["user_id"] == target and x.get("alive") for x in alive):
            counts[target] = counts.get(target, 0) + 1
    ejected_id = None
    if counts:
        highest = max(counts.values())
        winners = [uid for uid, count in counts.items() if count == highest]
        if len(winners) == 1:
            ejected_id = winners[0]
    message = "【投票結果】\n"
    if counts:
        name_map = {p["user_id"]: p["display_name"] for p in players}
        message += "\n".join(f"・{name_map.get(uid, 'プレイヤー')}：{count}票" for uid, count in sorted(counts.items(), key=lambda x: -x[1]))
    else:
        message += "投票はありませんでした。"
    if ejected_id:
        target = next(p for p in players if p["user_id"] == ejected_id)
        db().table("players").update({"alive": False}).eq("id", target["id"]).execute()
        role = "チンポスター" if target["role"] == "imposter" else "アナルー"
        message += f"\n\n【追放結果】\n{target['display_name']}が追放されました。\n正体は「{role}」でした！"
    else:
        message += "\n\n【追放結果】\n同票または投票なしのため、追放者はいません。"
    db().table("game_sessions").update({"meeting_end_at": None, "phase": "playing", "updated_at": now_utc().isoformat()}).eq("room_id", room["id"]).execute()
    db().table("players").update({"vote": None}).eq("room_id", room["id"]).execute()
    add_event(room["id"], message, "result")
    await send_room_push(room["id"], "vote_result", "投票結果", "投票結果が公開されました。", f"/rooms/{quote(room['room_code'], safe='')}")
    if ejected_id:
        eliminated = next(p for p in players if p["user_id"] == ejected_id)
        await send_room_push(room["id"], "death", "追放者が決定", f"{eliminated['display_name']}が追放されました。", f"/rooms/{quote(room['room_code'], safe='')}")
        await send_push_to_users([ejected_id], "personal", "あなたは追放されました", f"ルーム {room['room_code']} で追放されました。", f"/rooms/{quote(room['room_code'], safe='')}")
    won, msg = check_win(room)
    if won:
        await finish_game(room, msg)
    else:
        await broadcast(room["room_code"])


@app.post("/api/rooms/{code}/sabotage")
async def start_sabotage(code: str, body: SabotageBody, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "内容を入力してください。")
    async with room_lock(room["id"]):
        session = game_session(room["id"])
        if not session or session["status"] != "running":
            raise HTTPException(409, "ゲーム中ではありません。")
        if session.get("meeting_end_at"):
            raise HTTPException(409, "会議中は利用できません。")
        if session.get("sabotage_end_at"):
            raise HTTPException(409, "すでにサボタージュが発生しています。")
        if session.get("kill_notify_at"):
            raise HTTPException(409, "脱落通知待ちの間はサボタージュを開始できません。")
        actor = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", user["id"]).maybe_single().execute().data
        if not actor or actor.get("role") != "imposter" or not actor.get("alive"):
            raise HTTPException(403, "生存中のチンポスターのみ実行できます。")
        end_at = iso_after(hours=2)
        db().table("game_sessions").update({"sabotage_text": text, "sabotage_end_at": end_at, "updated_at": now_utc().isoformat()}).eq("id", session["id"]).execute()
        add_event(room["id"], f"サボタージュ発生：{text}")
    await send_room_push(room["id"], "sabotage", "サボタージュ発生", text[:160], f"/rooms/{quote(room['room_code'], safe='')}")
    await broadcast(room["room_code"])
    return {"ok": True}


@app.post("/api/rooms/{code}/sabotage/resolve")
async def resolve_sabotage(code: str, user: dict = Depends(require_user)):
    room = get_room(code)
    require_member(room, user)
    async with room_lock(room["id"]):
        session = game_session(room["id"])
        if not session or session["status"] != "running" or not session.get("sabotage_end_at"):
            raise HTTPException(409, "サボタージュは発生していません。")
        if session.get("meeting_end_at"):
            raise HTTPException(409, "会議中は対処できません。")
        player = db().table("players").select("*").eq("room_id", room["id"]).eq("user_id", user["id"]).maybe_single().execute().data
        if not player or not player.get("alive"):
            raise HTTPException(403, "生存プレイヤーのみ対処できます。")
        db().table("game_sessions").update({"sabotage_text": None, "sabotage_end_at": None, "updated_at": now_utc().isoformat()}).eq("id", session["id"]).execute()
        add_event(room["id"], "サボタージュが解除されました。")
    await send_room_push(room["id"], "sabotage", "サボタージュ解除", "サボタージュが解除されました。", f"/rooms/{quote(room['room_code'], safe='')}")
    await broadcast(room["room_code"])
    return {"ok": True}


@app.get("/api/admin/overview")
async def admin_overview(user: dict = Depends(require_admin)):
    users = db().table("users").select("id,line_user_id,display_name,is_admin,created_at,last_login_at").order("created_at", desc=True).limit(100).execute().data or []
    rooms = db().table("rooms").select("id,room_code,owner_id,status,created_at").neq("status", "closed").order("created_at", desc=True).limit(100).execute().data or []
    return {"users": users, "rooms": rooms}


@app.post("/api/admin/rooms/{code}/close")
async def admin_close_room(code: str, user: dict = Depends(require_admin)):
    room = get_room(code)
    db().table("rooms").update({"status": "closed"}).eq("id", room["id"]).execute()
    session = game_session(room["id"])
    if session:
        db().table("game_sessions").update({"status": "finished", "phase": "finished"}).eq("id", session["id"]).execute()
    add_event(room["id"], "管理者によってルームが閉鎖されました。", "admin")
    await broadcast(room["room_code"])
    return {"ok": True}


@app.websocket("/ws/{code}")
async def websocket_room(ws: WebSocket, code: str):
    raw = ws.cookies.get("ag_session")
    try:
        data = serializer.loads(raw, max_age=60 * 60 * 24 * 30) if raw else None
        user_row = db().table("users").select("id,line_user_id,is_admin").eq("id", data.get("uid")).maybe_single().execute().data if data else None
        if not user_row:
            await ws.close(code=4401)
            return
        room = get_room(code)
        if not get_member(room["id"], user_row["id"]) and not (user_row.get("is_admin") or (ADMIN_LINE_USER_ID and user_row.get("line_user_id") == ADMIN_LINE_USER_ID)):
            await ws.close(code=4403)
            return
    except Exception:
        await ws.close(code=4401)
        return
    await WSManager.connect(room["room_code"], ws)
    try:
        await ws.send_json({"type": "refresh"})
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        WSManager.disconnect(room["room_code"], ws)
    except Exception:
        WSManager.disconnect(room["room_code"], ws)


@app.get("/manifest.webmanifest")
async def manifest():
    return JSONResponse({"name": "AmongGay", "short_name": "AmongGay", "start_url": "/home", "display": "standalone", "background_color": "#10121a", "theme_color": "#171a26", "icons": [{"src": "/static/icons/icon-192-2.png", "sizes": "192x192", "type": "image/png"}, {"src": "/static/icons/icon-512-2.png", "sizes": "512x512", "type": "image/png"}]})


@app.get("/sw.js")
async def service_worker():
    return Response((BASE_DIR / "static" / "sw.js").read_text(encoding="utf-8"), media_type="application/javascript", headers={"Service-Worker-Allowed": "/"})


@app.on_event("startup")
async def startup():
    asyncio.create_task(timer_loop())


async def cleanup_inactive_guests() -> int:
    cutoff = (now_utc() - timedelta(days=90)).isoformat()
    guests = db().table("users").select("id").eq("is_guest", True).lt("last_activity_at", cutoff).limit(100).execute().data or []
    deleted = 0
    for guest in guests:
        uid = guest["id"]
        # Never delete an account that owns a room; ownership is intentionally preserved.
        owned = db().table("rooms").select("id").eq("owner_id", uid).limit(1).execute().data or []
        if owned:
            continue
        memberships = db().table("room_members").select("room_id").eq("user_id", uid).execute().data or []
        active_member = False
        for membership in memberships:
            room_rows = db().table("rooms").select("status").eq("id", membership["room_id"]).limit(1).execute().data or []
            if room_rows and room_rows[0].get("status") == "running":
                active_member = True
                break
        if active_member:
            continue
        player_rows = db().table("players").select("room_id").eq("user_id", uid).execute().data or []
        in_running_game = False
        for player_row in player_rows:
            active_sessions = db().table("game_sessions").select("id").eq("room_id", player_row["room_id"]).eq("status", "running").limit(1).execute().data or []
            if active_sessions:
                in_running_game = True
                break
        if in_running_game:
            continue
        running_sessions = db().table("game_sessions").select("id,kill_actor_user_id,kill_target_user_id").eq("status", "running").execute().data or []
        if any(s.get("kill_actor_user_id") == uid or s.get("kill_target_user_id") == uid for s in running_sessions):
            continue
        # Clear restrictive historical references before cascading dependent rows.
        db().table("players").update({"vote": None}).eq("vote", uid).execute()
        db().table("game_sessions").update({"kill_actor_user_id": None}).eq("kill_actor_user_id", uid).execute()
        db().table("game_sessions").update({"kill_target_user_id": None}).eq("kill_target_user_id", uid).execute()
        db().table("game_results").delete().eq("user_id", uid).execute()
        removed = db().table("users").delete().eq("id", uid).eq("is_guest", True).lt("last_activity_at", cutoff).execute().data or []
        if removed:
            deleted += 1
    if deleted:
        log.info("Deleted %s inactive guest accounts", deleted)
    return deleted


async def timer_loop():
    global LAST_GUEST_CLEANUP_AT
    while True:
        try:
            if supabase:
                if LAST_GUEST_CLEANUP_AT is None or now_utc() - LAST_GUEST_CLEANUP_AT >= timedelta(hours=24):
                    try:
                        await cleanup_inactive_guests()
                    except Exception:
                        log.exception("inactive guest cleanup failed")
                    LAST_GUEST_CLEANUP_AT = now_utc()
                sessions = db().table("game_sessions").select("*,rooms(id,room_code,status)").execute().data or []
                for session in sessions:
                    room = session.get("rooms")
                    if not room:
                        continue
                    now = now_utc()
                    if session.get("meeting_end_at"):
                        try:
                            if now >= datetime.fromisoformat(session["meeting_end_at"].replace("Z", "+00:00")):
                                async with room_lock(room["id"]):
                                    fresh_room = get_room(room["room_code"])
                                    fresh_session = game_session(room["id"])
                                    if fresh_session and fresh_session.get("meeting_end_at") and now >= datetime.fromisoformat(fresh_session["meeting_end_at"].replace("Z", "+00:00")):
                                        await finish_meeting(fresh_room)
                        except Exception:
                            log.exception("meeting timer failed")
                    if session.get("sabotage_end_at") or session.get("kill_notify_at"):
                        try:
                            async with room_lock(room["id"]):
                                fresh_session = game_session(room["id"])
                                fresh_room = get_room(room["room_code"])
                                current = now_utc()
                                if fresh_session and fresh_session.get("status") == "running":
                                    sabotage_at = fresh_session.get("sabotage_end_at")
                                    if sabotage_at and current >= datetime.fromisoformat(sabotage_at.replace("Z", "+00:00")):
                                        await finish_game(fresh_room, "サボタージュの制限時間を超過しました。チンポスター側の勝利です。")
                                    else:
                                        notify_at = fresh_session.get("kill_notify_at")
                                        if notify_at and current >= datetime.fromisoformat(notify_at.replace("Z", "+00:00")):
                                            target_id = fresh_session.get("kill_target_user_id")
                                            target = db().table("players").select("display_name").eq("room_id", room["id"]).eq("user_id", target_id).maybe_single().execute().data if target_id else None
                                            db().table("game_sessions").update({
                                                "kill_notify_at": None, "kill_target_user_id": None,
                                                "kill_actor_user_id": None, "updated_at": current.isoformat(),
                                            }).eq("id", fresh_session["id"]).execute()
                                            name = target.get("display_name", "プレイヤー") if target else "プレイヤー"
                                            add_event(room["id"], f"【プレイヤー脱落】{name}が脱落しました。", "result")
                                            await send_room_push(room["id"], "death", "プレイヤー脱落", f"{name}が脱落しました。", f"/rooms/{quote(room['room_code'], safe='')}")
                                            if target_id:
                                                await send_push_to_users([target_id], "personal", "あなたは脱落しました", f"ルーム {room['room_code']} で脱落が公開されました。", f"/rooms/{quote(room['room_code'], safe='')}")
                                            won, message = check_win(fresh_room)
                                            if won:
                                                await finish_game(fresh_room, message)
                                            else:
                                                await broadcast(room["room_code"])
                        except Exception:
                            log.exception("room timer failed")
        except Exception:
            log.exception("timer loop failed")
        await asyncio.sleep(3)
