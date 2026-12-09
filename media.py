# -*- coding: utf-8 -*-
"""Media utilities: YouTube search/channel RSS scraping, music filtering, lyrics, and MP3 export."""

import json
import os
import re
import shutil
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from collections import Counter, deque
from typing import Any, Dict, List, Optional, Set, Tuple

import requests

try:
    import yt_dlp
    YTDLP_AVAILABLE = True
except ImportError:
    YTDLP_AVAILABLE = False

_CACHE_LOCK = threading.Lock()
_TTL_CACHE: Dict[Tuple[str, str], Tuple[float, Any]] = {}


def _cache_get(namespace: str, key: str, ttl_seconds: int) -> Optional[Any]:
    now = time.time()
    with _CACHE_LOCK:
        entry = _TTL_CACHE.get((namespace, key))
        if entry and (now - entry[0]) < ttl_seconds:
            return entry[1]
        if entry:
            _TTL_CACHE.pop((namespace, key), None)
    return None


def _cache_set(namespace: str, key: str, value: Any) -> None:
    with _CACHE_LOCK:
        _TTL_CACHE[(namespace, key)] = (time.time(), value)


STRONG_MUSIC_KEYWORDS = (
    "cover", "커버", "歌ってみた", "우타이테", "utaite",
    "mv", "m/v", "music video", "뮤직비디오", "official mv", "official audio", "official video",
    "음악", "노래", "song", "album", "앨범", "ost", "soundtrack", "bgm",
    "remix", "리믹스", "lofi", "로파이", "acoustic", "어쿠스틱",
    "flac", "가사", "full ver", "full ver.", "vocal", "보컬",
    "playlist", "플레이리스트", "inst", "instrumental", "singing", "karaoke",
    "노래방", "가창", "작곡", "작사", "음원", "track", "feat.", "feat", "single", "싱글", "ep",
    "노래방송", "우타와꾸", "singing stream",
)

NON_MUSIC_KEYWORDS = (
    "gameplay", "walkthrough", "playthrough", "실황", "게임", "하이라이트", "다시보기",
    "vlog", "브이로그", "리뷰", "review", "먹방", "mukbang", "unboxing", "언박싱",
    "토크", "talk", "잡담", "뉴스", "news", "강의", "lecture", "tutorial", "튜토리얼",
    "반응", "reaction", "shorts", "쇼츠", "q&a", "공지", "notice", "월드컵", "이상형월드컵",
    "챌린지", "challenge", "trailer", "트레일러", "티저", "teaser", "예고편", "영화", "movie",
    "drama", "드라마", "animation", "애니메이션", "highlight", "클립", "clip",
    "생방송", "livestream", "소통",
)

TAG_KEYWORDS = {
    "COVER": ("cover", "커버", "歌ってみた", "우타이테"),
    "ORIGINAL": ("official mv", "official music video", "원곡", "뮤직비디오", "m/v"),
    "LIVE": ("live clip", "라이브 클립", "concert", "콘서트", "live stage", "stage mix"),
    "REMIX": ("remix", "리믹스"),
    "BGM": ("lofi", "로파이", "bgm", "chill hop", "chill beats"),
    "ACOUSTIC": ("acoustic", "어쿠스틱", "unplugged"),
}

STOPWORDS = {
    "이", "그", "저", "것", "수", "을", "를", "가", "은", "는", "에", "의", "로", "으로",
    "와", "과", "도", "만", "다", "에서", "하다", "있다", "없다", "하고", "했다", "한", "등",
    "the", "a", "an", "in", "of", "to", "is", "on", "at", "by", "for",
}

YT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


def build_youtube_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def extract_video_id(url: str) -> str:
    if not url:
        return ""
    match = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([A-Za-z0-9_-]{11})", url)
    return match.group(1) if match else ""


def analyze_title(title: str) -> List[str]:
    title_lower = title.lower()
    return [tag for tag, keywords in TAG_KEYWORDS.items() if any(kw in title_lower for kw in keywords)]


def is_music_track(title: str, channel: str = "", tags: Optional[List[str]] = None) -> bool:
    t_lower = title.lower()
    c_lower = channel.lower()

    if any(kw in t_lower for kw in STRONG_MUSIC_KEYWORDS):
        return True
    if any(kw in t_lower for kw in NON_MUSIC_KEYWORDS):
        return False

    if tags:
        music_tags = {"COVER", "ORIGINAL", "REMIX", "BGM", "ACOUSTIC", "LIVE"}
        if any(t in music_tags for t in tags):
            return True

    if any(sep in title for sep in (" - ", " – ", " — ", " / ", " | ")):
        if any(mkw in c_lower for mkw in ("records", "music", "audio", "vevo", "sound", "band", "orchestra", "topic", "엔터테인먼트", "ent")):
            return True
        if any(mkw in t_lower for mkw in ("feat", "ft.", "prod.", "ver.", "mix", "theme", "op", "ed")):
            return True

    return False


def smart_parse_title(raw_title: str) -> Dict[str, Any]:
    cleaned = (raw_title or "").strip()
    tags = analyze_title(cleaned)
    clean_text = re.sub(r"[\[【\(\「『].*?[\]】\)\」』]", "", cleaned).strip()
    cover_match = re.search(
        r"^(.*?)\s*(?:covered\s+by|cover\s+by|vocal\s+by|song\s+by)\s*(.*?)$",
        clean_text, re.IGNORECASE,
    )
    if cover_match:
        return {
            "artist": cover_match.group(2).strip() or "Artist",
            "song": cover_match.group(1).strip() or raw_title,
            "tags": tags,
        }
    parts = [p.strip() for p in re.split(r"[-–—/|:~]", clean_text) if p.strip()]
    if len(parts) >= 2:
        noise_pattern = r"(?i)\b(cover|커버|live|official|mv|full|ver)\b"
        artist_candidate = re.sub(noise_pattern, "", parts[0]).strip()
        song_candidate = re.sub(noise_pattern, "", parts[1]).strip()
        return {"artist": artist_candidate or parts[0], "song": song_candidate or parts[1], "tags": tags}
    return {"artist": "Audio Track", "song": clean_text or raw_title, "tags": tags}


def parse_lrc_lines(synced_text: Optional[str]) -> List[Dict[str, Any]]:
    if not synced_text:
        return []
    lines = []
    lrc_regex = re.compile(r"\[(\d{2}):(\d{2}\.\d{2,3})\](.*)")
    for line in synced_text.splitlines():
        match = lrc_regex.match(line)
        if not match:
            continue
        minutes, seconds, text = int(match.group(1)), float(match.group(2)), match.group(3).strip()
        if text:
            lines.append({"sec": minutes * 60 + seconds, "text": text})
    return lines


def fetch_lyrics(song: str, artist: str) -> Optional[Dict[str, Any]]:
    if not song or song in {"STANDBY MODE", "NO TRACK LOADED", "Direct Stream Media"}:
        return None
    cache_key = f"{song.lower()}::{artist.lower()}"
    cached = _cache_get("lyrics", cache_key, ttl_seconds=3600)
    if cached is not None:
        return cached or None

    api_base = "https://lrclib.net/api"
    result: Optional[Dict[str, Any]] = None
    try:
        res = requests.get(f"{api_base}/get", params={"track_name": song, "artist_name": artist}, timeout=3)
        if res.status_code == 200:
            data = res.json()
            if data.get("syncedLyrics") or data.get("plainLyrics"):
                synced = data.get("syncedLyrics")
                result = {
                    "synced": synced,
                    "plain": data.get("plainLyrics"),
                    "lines": parse_lrc_lines(synced),
                    "track": song,
                    "artist": artist,
                }
        if not result:
            query = f"{song} {artist}".strip()
            search_res = requests.get(f"{api_base}/search", params={"q": query}, timeout=3)
            if search_res.status_code == 200:
                results = search_res.json()
                if results and isinstance(results, list):
                    first = results[0]
                    synced = first.get("syncedLyrics")
                    if synced or first.get("plainLyrics"):
                        result = {
                            "synced": synced,
                            "plain": first.get("plainLyrics"),
                            "lines": parse_lrc_lines(synced),
                            "track": song,
                            "artist": artist,
                        }
    except requests.RequestException:
        pass

    _cache_set("lyrics", cache_key, result or False)
    return result


def search_youtube_raw(query: str, max_items: int = 25) -> List[Dict[str, Any]]:
    if not query or not query.strip():
        return []
    clean_query = query.strip()
    cache_key = f"{clean_query.lower()}::{max_items}"
    cached = _cache_get("yt_search", cache_key, ttl_seconds=300)
    if cached is not None:
        return cached

    encoded_query = requests.utils.quote(clean_query)
    url = f"https://www.youtube.com/results?search_query={encoded_query}&hl=ko&gl=KR"
    try:
        response = requests.get(url, headers=YT_HEADERS, timeout=6)
        if response.status_code != 200:
            return []
        patterns = [
            r"var ytInitialData\s*=\s*({.+?});</script>",
            r'window\["ytInitialData"\]\s*=\s*({.+?});',
            r"ytInitialData\s*=\s*({.+?});",
        ]
        raw_json = None
        for pattern in patterns:
            match = re.search(pattern, response.text)
            if match:
                try:
                    raw_json = json.loads(match.group(1))
                    break
                except json.JSONDecodeError:
                    continue
        if not raw_json:
            return []

        results: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()

        def parse_video_renderer(renderer: Dict[str, Any]) -> Optional[Dict[str, Any]]:
            video_id = renderer.get("videoId", "")
            if not video_id or len(video_id) != 11 or video_id in seen_ids:
                return None
            seen_ids.add(video_id)

            title_runs = renderer.get("title", {}).get("runs", [])
            title = title_runs[0].get("text", "Untitled") if title_runs else renderer.get("title", {}).get("simpleText", "Untitled")
            owner_runs = renderer.get("ownerText", {}).get("runs", [])
            channel = owner_runs[0].get("text", "") if owner_runs else ""
            duration = renderer.get("lengthText", {}).get("simpleText", "")

            thumbs = renderer.get("thumbnail", {}).get("thumbnails", [])
            thumb_url = thumbs[-1].get("url", "") if thumbs else f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
            if thumb_url.startswith("//"):
                thumb_url = "https:" + thumb_url

            parsed = smart_parse_title(title)
            artist = parsed["artist"] if parsed["artist"] != "Audio Track" else (channel or "Unknown Artist")
            is_music = is_music_track(title, channel=channel, tags=parsed["tags"])

            return {
                "id": video_id,
                "raw_title": title,
                "title": parsed["song"] if parsed.get("song") else title,
                "artist": artist,
                "tags": parsed["tags"],
                "channel": channel,
                "duration": duration,
                "thumbnail": thumb_url,
                "url": build_youtube_url(video_id),
                "is_music": is_music,
            }

        try:
            sections = (
                raw_json.get("contents", {})
                .get("twoColumnSearchResultsRenderer", {})
                .get("primaryContents", {})
                .get("sectionListRenderer", {})
                .get("contents", [])
            )
            for section in sections:
                item_section = section.get("itemSectionRenderer", {})
                for item in item_section.get("contents", []):
                    if "videoRenderer" in item:
                        v_info = parse_video_renderer(item["videoRenderer"])
                        if v_info:
                            results.append(v_info)
                            if len(results) >= max_items:
                                break
                if len(results) >= max_items:
                    break
        except Exception:
            pass

        if not results:
            queue = deque([raw_json])
            while queue and len(results) < max_items:
                curr = queue.popleft()
                if isinstance(curr, dict):
                    if "videoRenderer" in curr:
                        v_info = parse_video_renderer(curr["videoRenderer"])
                        if v_info:
                            results.append(v_info)
                    for v in curr.values():
                        if isinstance(v, (dict, list)):
                            queue.append(v)
                elif isinstance(curr, list):
                    for elem in curr:
                        if isinstance(elem, (dict, list)):
                            queue.append(elem)

        _cache_set("yt_search", cache_key, results)
        return results
    except Exception:
        return []


def filter_music_only(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    music_only = [r for r in results if r.get("is_music", False)]
    return music_only if music_only else results


def resolve_youtube_channel(channel_input: str) -> Optional[Dict[str, Any]]:
    if not channel_input or not channel_input.strip():
        return None
    raw = channel_input.strip()

    direct_match = re.search(r"(UC[A-Za-z0-9_-]{22})", raw)
    if direct_match:
        channel_id = direct_match.group(1)
        try:
            rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
            res = requests.get(rss_url, timeout=5)
            if res.status_code == 200:
                root = ET.fromstring(res.content)
                title_elem = root.find("{http://www.w3.org/2005/Atom}title")
                author_elem = root.find("{http://www.w3.org/2005/Atom}author/{http://www.w3.org/2005/Atom}name")
                name = (title_elem.text if title_elem is not None else None) or (author_elem.text if author_elem is not None else None) or channel_id
                return {"channel_id": channel_id, "name": name, "handle": f"@{name}", "avatar": ""}
        except Exception:
            return {"channel_id": channel_id, "name": channel_id, "handle": "", "avatar": ""}

    if raw.startswith("http") or raw.startswith("@"):
        handle_match = re.search(r"(@[A-Za-z0-9_.-]+)", raw)
        handle = handle_match.group(1) if handle_match else ("@" + raw.lstrip("@/ "))
        target_url = f"https://www.youtube.com/{handle}" if not raw.startswith("http") else raw
        try:
            res = requests.get(target_url, headers=YT_HEADERS, timeout=5)
            if res.status_code == 200:
                text = res.text
                cid_match = (
                    re.search(r'<meta itemprop="channelId" content="(UC[A-Za-z0-9_-]{22})">', text)
                    or re.search(r'<link rel="canonical" href="https://www.youtube.com/channel/(UC[A-Za-z0-9_-]{22})">', text)
                    or re.search(r'"channelId":"(UC[A-Za-z0-9_-]{22})"', text)
                )
                if cid_match:
                    channel_id = cid_match.group(1)
                    name_match = re.search(r'<meta property="og:title" content="([^"]+)">', text) or re.search(r'"channelMetadataRenderer":\{"title":"([^"]+)"', text)
                    channel_name = name_match.group(1) if name_match else handle
                    return {"channel_id": channel_id, "name": channel_name, "handle": handle, "avatar": ""}
        except Exception:
            pass

    try:
        encoded = requests.utils.quote(raw)
        search_url = f"https://www.youtube.com/results?search_query={encoded}&sp=EgIQAg%253D%253D&hl=ko&gl=KR"
        res = requests.get(search_url, headers=YT_HEADERS, timeout=5)
        if res.status_code == 200:
            match = re.search(r"var ytInitialData\s*=\s*({.+?});</script>", res.text) or re.search(r"ytInitialData\s*=\s*({.+?});", res.text)
            if match:
                raw_json = json.loads(match.group(1))
                stack = [raw_json]
                while stack:
                    curr = stack.pop()
                    if isinstance(curr, dict):
                        if "channelRenderer" in curr:
                            rend = curr["channelRenderer"]
                            cid = rend.get("channelId")
                            if cid:
                                title = rend.get("title", {}).get("simpleText") or rend.get("title", {}).get("runs", [{}])[0].get("text")
                                handle = rend.get("subscriberCountText", {}).get("simpleText", "")
                                return {"channel_id": cid, "name": title or raw, "handle": handle or f"@{raw}", "avatar": ""}
                        stack.extend(curr.values())
                    elif isinstance(curr, list):
                        stack.extend(curr)
    except Exception:
        pass

    return None


def fetch_channel_videos(channel_id: str, channel_name: str = "") -> List[Dict[str, Any]]:
    if not channel_id:
        return []
    cached = _cache_get("channel_feed", channel_id, ttl_seconds=300)
    if cached is not None:
        return cached

    videos: List[Dict[str, Any]] = []
    rss_url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    try:
        res = requests.get(rss_url, timeout=5)
        if res.status_code == 200:
            root = ET.fromstring(res.content)
            ns = {
                "atom": "http://www.w3.org/2005/Atom",
                "yt": "http://www.youtube.com/xml/schemas/2015",
                "media": "http://search.yahoo.com/mrss/",
            }
            for entry in root.findall("atom:entry", ns):
                vid_elem = entry.find("yt:videoId", ns)
                if vid_elem is None or not vid_elem.text:
                    continue
                video_id = vid_elem.text
                title_elem = entry.find("atom:title", ns)
                title = title_elem.text if title_elem is not None and title_elem.text else "Untitled"
                author_elem = entry.find("atom:author/atom:name", ns)
                channel = (author_elem.text if author_elem is not None and author_elem.text else "") or channel_name
                published_elem = entry.find("atom:published", ns)
                published = published_elem.text[:10] if published_elem is not None and published_elem.text else ""

                parsed = smart_parse_title(title)
                artist = parsed["artist"] if parsed["artist"] != "Audio Track" else (channel or "Channel Track")
                is_music = is_music_track(title, channel=channel, tags=parsed["tags"])

                videos.append({
                    "id": video_id,
                    "raw_title": title,
                    "title": parsed["song"],
                    "artist": artist,
                    "tags": parsed["tags"],
                    "channel": channel,
                    "duration": published,
                    "thumbnail": f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg",
                    "url": build_youtube_url(video_id),
                    "is_music": is_music,
                })
    except Exception:
        pass

    if not videos and channel_name:
        videos = search_youtube_raw(channel_name, max_items=20)

    _cache_set("channel_feed", channel_id, videos)
    return videos


def get_recommendations(
    user_keywords: List[Dict[str, Any]],
    history: List[Dict[str, Any]],
    favorites: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], str]:
    if user_keywords:
        top_keyword = " ".join([k["keyword"] for k in user_keywords[:3]])
        results = filter_music_only(search_youtube_raw(f"{top_keyword} 노래 MV", max_items=20))
        if results:
            return results[:12], top_keyword

    all_titles = [h.get("title", "") for h in history] + [f.get("title", "") for f in favorites]
    if not all_titles:
        results = filter_music_only(search_youtube_raw("인기 노래 플레이리스트", max_items=20))
        return results[:12], "인기 음악 추천"

    words = [
        word for title in all_titles
        for word in title.split()
        if len(word) > 1 and word.lower() not in STOPWORDS
    ]
    top_words = [word for word, _ in Counter(words).most_common(2)]
    keyword = " ".join(top_words) if top_words else "음악"
    results = filter_music_only(search_youtube_raw(f"{keyword} 노래 MV", max_items=20))
    return results[:12], keyword


def fetch_related_tracks(
    artist: str,
    title: str,
    exclude_urls: Optional[Set[str]] = None,
    count: int = 5,
) -> List[Dict[str, Any]]:
    artist_clean = (artist or "").strip()
    title_clean = (title or "").strip()

    if artist_clean and artist_clean not in {"Unknown Artist", "External Link", "Track", "Unknown", "Audio Track", "STANDBY MODE"}:
        query = f"{artist_clean} 인기 노래 MV"
    elif title_clean and title_clean not in {"Track", "Direct Stream Media", "Untitled", "NO TRACK LOADED"}:
        stripped = re.sub(r"\[.*?\]|\(.*?\)|【.*?】", "", title_clean).strip()
        query = f"{stripped} 노래 추천"
    else:
        query = "인기 노래 플레이리스트"

    try:
        results = search_youtube_raw(query, max_items=count + 15)
        music_results = filter_music_only(results)
        excluded = exclude_urls or set()
        return [t for t in music_results if t.get("url") not in excluded][:count]
    except Exception:
        return []


def safe_filename(name: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|]', "", name or "")
    clean = re.sub(r"\s+", " ", clean)
    return clean.strip() or "track"


def download_mp3_from_youtube(youtube_url: str, title: str) -> Tuple[bytes, str]:
    """Extract high-quality MP3 bytes from a YouTube URL with multi-client fallback."""
    if not YTDLP_AVAILABLE:
        raise RuntimeError("yt-dlp가 설치되지 않았습니다.")

    tmpdir = tempfile.mkdtemp(prefix="ftube_dl_")
    clean_title = safe_filename(title)
    outtmpl = os.path.join(tmpdir, f"{clean_title}.%(ext)s")

    cookie_path = None
    cookie_candidates = [
        "cookies.txt",
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "cookies.txt"),
    ]
    for cp in cookie_candidates:
        if os.path.exists(cp) and os.path.getsize(cp) > 0:
            cookie_path = cp
            break

    if not cookie_path:
        env_cookies = os.environ.get("YOUTUBE_COOKIES", "")
        if env_cookies and env_cookies.strip():
            secret_cp = os.path.join(tmpdir, "env_cookies.txt")
            with open(secret_cp, "w", encoding="utf-8") as cf:
                cf.write(env_cookies.strip())
            cookie_path = secret_cp

    attempts = [
        {
            "format": "bestaudio/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": True,
            "extractor_args": {"youtube": {"player_client": ["android", "web"]}},
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "320",
            }],
            **({"cookiefile": cookie_path} if cookie_path else {}),
        },
        {
            "format": "bestaudio/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": True,
            "extractor_args": {"youtube": {"player_client": ["ios", "android"]}},
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        },
        {
            "remote_components": ["ejs:github"],
            "format": "bestaudio/best",
            "outtmpl": outtmpl,
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": True,
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
            **({"cookiefile": cookie_path} if cookie_path else {}),
        },
    ]

    last_error: Optional[Exception] = None
    try:
        for opts in attempts:
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ydl.download([youtube_url])

                for fname in os.listdir(tmpdir):
                    if fname.endswith(".mp3"):
                        mp3_path = os.path.join(tmpdir, fname)
                        if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 0:
                            with open(mp3_path, "rb") as f:
                                return f.read(), f"{clean_title}.mp3"
            except Exception as exc:
                last_error = exc
        raise RuntimeError(str(last_error or "음원 파일을 추출하지 못했습니다."))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
