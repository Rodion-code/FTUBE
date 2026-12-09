# -*- coding: utf-8 -*-
"""FTUBE FastAPI server: auth, library CRUD, YouTube discovery, lyrics, and MP3 export."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db
import media

try:
    import bcrypt
    BCRYPT_AVAILABLE = True
except ImportError:
    BCRYPT_AVAILABLE = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
SESSION_COOKIE = "ftube_session"
LOGOUT_COOKIE = "ftube_logged_out"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
_ACTIVE_BACKEND = "sqlite"


def _get_session_secret() -> bytes:
    env_secret = os.environ.get("FTUBE_SESSION_SECRET", "").strip()
    if env_secret:
        return env_secret.encode("utf-8")
    turso_token = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
    if turso_token:
        return hashlib.sha256(f"ftube-session::{turso_token}".encode("utf-8")).digest()
    secret_file = os.path.join(BASE_DIR, ".ftube_secret")
    if os.path.exists(secret_file):
        with open(secret_file, "rb") as f:
            data = f.read().strip()
            if data:
                return data
    new_secret = secrets.token_hex(32).encode("utf-8")
    try:
        with open(secret_file, "wb") as f:
            f.write(new_secret)
    except OSError:
        pass
    return new_secret


_SESSION_SECRET = _get_session_secret()


def hash_password(password: str) -> str:
    if BCRYPT_AVAILABLE:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(password: str, stored_hash: str) -> bool:
    if BCRYPT_AVAILABLE and stored_hash.startswith("$2"):
        try:
            return bcrypt.checkpw(password.encode("utf-8"), stored_hash.encode("utf-8"))
        except Exception:
            return False
    return hashlib.sha256(password.encode("utf-8")).hexdigest() == stored_hash


def _sign_session(user: Dict[str, Any]) -> str:
    payload = {
        "uid": user["id"],
        "username": user["username"],
        "exp": int(time.time()) + SESSION_MAX_AGE,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(_SESSION_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{b64}.{sig}"


def _verify_session(token: str) -> Optional[Dict[str, Any]]:
    if not token or "." not in token:
        return None
    b64, sig = token.split(".", 1)
    expected = hmac.new(_SESSION_SECRET, b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = b64 + "=" * (-len(b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return {"id": int(payload["uid"]), "username": str(payload["username"])}
    except Exception:
        return None


def _set_session_cookies(response: Response, user: Dict[str, Any]) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=_sign_session(user),
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(LOGOUT_COOKIE)


def get_optional_user(request: Request) -> Optional[Dict[str, Any]]:
    token = request.cookies.get(SESSION_COOKIE, "")
    session_user = _verify_session(token)
    if not session_user:
        return None
    return db.get_user_by_id(session_user["id"])


def require_user(user: Optional[Dict[str, Any]] = Depends(get_optional_user)) -> Dict[str, Any]:
    if not user:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    return user


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _ACTIVE_BACKEND
    _ACTIVE_BACKEND = db.init_db()
    yield


app = FastAPI(title="FTUBE Hybrid", lifespan=lifespan)
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


# ------------------------------------------------------------------------------
# Request schemas
# ------------------------------------------------------------------------------
class AuthPayload(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class FavoriteTogglePayload(BaseModel):
    title: str
    url: str


class PlaylistCreatePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    items: Optional[List[Dict[str, Any]]] = None


class PlaylistAddTrackPayload(BaseModel):
    track: Dict[str, Any]


class HistoryAddPayload(BaseModel):
    title: str
    url: str


class ChannelAddPayload(BaseModel):
    query: str = Field(..., min_length=1, max_length=256)


# ------------------------------------------------------------------------------
# Root & health
# ------------------------------------------------------------------------------
@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/favicon.ico")
def serve_favicon() -> Response:
    ico_path = os.path.join(BASE_DIR, "icon.ico")
    if os.path.exists(ico_path):
        return FileResponse(ico_path)
    return Response(status_code=204)


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {"status": "ok", "backend": _ACTIVE_BACKEND, "ytdlp": media.YTDLP_AVAILABLE}


# ------------------------------------------------------------------------------
# Auth routes
# ------------------------------------------------------------------------------
@app.get("/api/me")
def api_me(request: Request, response: Response) -> Dict[str, Any]:
    user = get_optional_user(request)
    auto_local = (
        user is None
        and not db.is_turso_configured()
        and request.cookies.get(LOGOUT_COOKIE) != "1"
    )
    if auto_local:
        user = db.get_or_create_local_user(hash_password)
        _set_session_cookies(response, user)
    return {
        "user": user,
        "backend": _ACTIVE_BACKEND,
        "ytdlp_available": media.YTDLP_AVAILABLE,
    }


@app.post("/api/auth/login")
def api_login(payload: AuthPayload, response: Response) -> Dict[str, Any]:
    username = payload.username.strip()
    row = db.get_user_by_username(username)
    if not row or not verify_password(payload.password, row["password"]):
        raise HTTPException(status_code=401, detail="아이디 또는 비밀번호가 일치하지 않습니다.")
    user = {"id": row["id"], "username": row["username"]}
    _set_session_cookies(response, user)
    return {"user": user}


@app.post("/api/auth/register")
def api_register(payload: AuthPayload) -> Dict[str, Any]:
    username = payload.username.strip()
    if not username or not payload.password:
        raise HTTPException(status_code=400, detail="아이디와 비밀번호를 입력해주세요.")
    existing = db.get_user_by_username(username)
    if existing:
        raise HTTPException(status_code=409, detail="이미 존재하는 아이디입니다.")
    user = db.create_user(username, hash_password(payload.password))
    return {"user": user, "message": "가입이 완료되었습니다."}


@app.post("/api/auth/local")
def api_login_local(response: Response) -> Dict[str, Any]:
    user = db.get_or_create_local_user(hash_password)
    _set_session_cookies(response, user)
    return {"user": user}


@app.post("/api/auth/logout")
def api_logout(response: Response) -> Dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE)
    response.set_cookie(key=LOGOUT_COOKIE, value="1", max_age=SESSION_MAX_AGE, httponly=True, samesite="lax")
    return {"ok": True}


# ------------------------------------------------------------------------------
# Library bootstrap & CRUD
# ------------------------------------------------------------------------------
def _normalize_playlist_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    normalized = []
    for pl in rows:
        items = pl.get("items_list")
        if items is None:
            try:
                items = json.loads(pl.get("items") or "[]")
            except (TypeError, json.JSONDecodeError):
                items = []
        enriched_items = []
        for item in items:
            raw_t = item.get("title", "Track")
            parsed = media.smart_parse_title(raw_t)
            enriched_items.append({
                "title": parsed["song"],
                "raw_title": raw_t,
                "artist": item.get("artist") or parsed["artist"],
                "url": item.get("url", ""),
                "duration": item.get("duration", ""),
                "channel": item.get("channel", ""),
                "tags": parsed["tags"],
                "is_music": media.is_music_track(raw_t, channel=item.get("channel", ""), tags=parsed["tags"]),
            })
        normalized.append({
            "id": pl["id"],
            "name": pl["name"],
            "items": enriched_items,
        })
    return normalized


def _normalize_favorites(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    result = []
    for fav in rows:
        raw_t = fav.get("title", "Track")
        parsed = media.smart_parse_title(raw_t)
        result.append({
            "id": fav["id"],
            "raw_title": raw_t,
            "title": parsed["song"],
            "artist": parsed["artist"],
            "url": fav.get("url", ""),
            "tags": parsed["tags"],
            "is_music": media.is_music_track(raw_t, tags=parsed["tags"]),
        })
    return result


def _normalize_history(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    result = []
    for item in rows:
        raw_t = item.get("title", "Track")
        parsed = media.smart_parse_title(raw_t)
        watched_date = (item.get("watched_at") or "")[:10]
        result.append({
            "id": item["id"],
            "raw_title": raw_t,
            "title": parsed["song"],
            "artist": f"{parsed['artist']} · {watched_date}" if watched_date else parsed["artist"],
            "url": item.get("url", ""),
            "tags": parsed["tags"],
            "is_music": media.is_music_track(raw_t, tags=parsed["tags"]),
            "watched_at": item.get("watched_at", ""),
        })
    return result


@app.get("/api/bootstrap")
def api_bootstrap(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    uid = user["id"]
    return {
        "favorites": _normalize_favorites(db.get_favorites(uid)),
        "playlists": _normalize_playlist_rows(db.get_playlists(uid)),
        "history": _normalize_history(db.get_history(uid, limit=30)),
        "channels": db.get_user_channels(uid),
    }


@app.post("/api/favorites/toggle")
def api_toggle_favorite(payload: FavoriteTogglePayload, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    is_fav = db.toggle_favorite(user["id"], payload.title, payload.url)
    return {
        "is_favorite": is_fav,
        "favorites": _normalize_favorites(db.get_favorites(user["id"])),
    }


@app.post("/api/playlists")
def api_create_playlist(payload: PlaylistCreatePayload, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="플레이리스트 이름을 입력해주세요.")
    db.create_playlist(user["id"], name, payload.items)
    return {"playlists": _normalize_playlist_rows(db.get_playlists(user["id"]))}


@app.delete("/api/playlists/{playlist_id}")
def api_delete_playlist(playlist_id: int, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    db.delete_playlist(user["id"], playlist_id)
    return {"playlists": _normalize_playlist_rows(db.get_playlists(user["id"]))}


@app.post("/api/playlists/{playlist_id}/tracks")
def api_add_playlist_track(playlist_id: int, payload: PlaylistAddTrackPayload, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    added = db.add_track_to_playlist(user["id"], playlist_id, payload.track)
    return {
        "added": added,
        "playlists": _normalize_playlist_rows(db.get_playlists(user["id"])),
    }


@app.delete("/api/playlists/{playlist_id}/tracks")
def api_remove_playlist_track(playlist_id: int, url: str = Query(...), user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    db.remove_track_from_playlist(user["id"], playlist_id, url)
    return {"playlists": _normalize_playlist_rows(db.get_playlists(user["id"]))}


@app.post("/api/history")
def api_add_history(payload: HistoryAddPayload, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    db.add_history(user["id"], payload.title, payload.url)
    return {"history": _normalize_history(db.get_history(user["id"], limit=30))}


@app.delete("/api/history/{history_id}")
def api_delete_history_item(history_id: int, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    db.delete_history_item(user["id"], history_id)
    return {"history": _normalize_history(db.get_history(user["id"], limit=30))}


@app.delete("/api/history")
def api_clear_history(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    db.clear_history(user["id"])
    return {"history": []}


@app.post("/api/channels")
async def api_add_channel(payload: ChannelAddPayload, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    resolved = await run_in_threadpool(media.resolve_youtube_channel, payload.query)
    if not resolved:
        raise HTTPException(status_code=404, detail="채널을 찾을 수 없습니다. @핸들 또는 채널 링크를 확인해주세요.")
    added = db.add_user_channel(user["id"], resolved)
    return {
        "added": added,
        "channel": resolved,
        "channels": db.get_user_channels(user["id"]),
    }


@app.delete("/api/channels/{channel_id}")
def api_remove_channel(channel_id: str, user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    db.remove_user_channel(user["id"], channel_id)
    return {"channels": db.get_user_channels(user["id"])}


@app.get("/api/channels/{channel_id}/videos")
async def api_channel_videos(
    channel_id: str,
    channel_name: str = Query(""),
    _user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    tracks = await run_in_threadpool(media.fetch_channel_videos, channel_id, channel_name)
    return {"tracks": tracks}


# ------------------------------------------------------------------------------
# YouTube discovery, lyrics, MP3 export
# ------------------------------------------------------------------------------
@app.get("/api/recommendations")
async def api_recommendations(user: Dict[str, Any] = Depends(require_user)) -> Dict[str, Any]:
    uid = user["id"]
    keywords = db.get_keywords(uid)
    history = db.get_history(uid, limit=30)
    favorites = db.get_favorites(uid)
    tracks, keyword_label = await run_in_threadpool(media.get_recommendations, keywords, history, favorites)
    return {"tracks": tracks, "keyword": keyword_label}


@app.get("/api/search")
async def api_search(
    q: str = Query(..., min_length=1),
    max_items: int = Query(30, ge=1, le=50),
    _user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    tracks = await run_in_threadpool(media.search_youtube_raw, q, max_items)
    return {"tracks": tracks}


@app.get("/api/related")
async def api_related(
    artist: str = Query(""),
    title: str = Query(""),
    exclude: str = Query(""),
    count: int = Query(5, ge=1, le=15),
    _user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    exclude_urls = {u for u in exclude.split("|") if u}
    tracks = await run_in_threadpool(media.fetch_related_tracks, artist, title, exclude_urls, count)
    return {"tracks": tracks}


@app.get("/api/lyrics")
async def api_lyrics(
    song: str = Query(""),
    artist: str = Query(""),
    _user: Dict[str, Any] = Depends(require_user),
) -> Dict[str, Any]:
    lyrics = await run_in_threadpool(media.fetch_lyrics, song, artist)
    return {"lyrics": lyrics}


@app.get("/api/mp3")
async def api_download_mp3(
    url: str = Query(...),
    title: str = Query("audio"),
    _user: Dict[str, Any] = Depends(require_user),
) -> Response:
    try:
        mp3_bytes, filename = await run_in_threadpool(media.download_mp3_from_youtube, url, title)
    except Exception as exc:
        return JSONResponse(status_code=500, content={"detail": f"다운로드 실패: {exc}"})

    ascii_fallback = "".join(ch if ch.isascii() and ch.isalnum() or ch in " .-_()" else "_" for ch in filename).strip() or "track.mp3"
    encoded_name = quote(filename)
    return Response(
        content=mp3_bytes,
        media_type="audio/mpeg",
        headers={
            "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_name}",
        },
    )
