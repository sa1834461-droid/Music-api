import os
import re
import uuid
import time
from pathlib import Path
from urllib.parse import urlencode

import requests
import yt_dlp
from flask import Flask, request, jsonify, redirect, send_file

app = Flask(__name__)

# Termux-friendly: keep downloads beside app.py unless DOWNLOAD_DIR is set.
DEFAULT_DOWNLOAD_DIR = Path(__file__).resolve().parent / "downloads"
DOWNLOAD_DIR = Path(os.getenv("DOWNLOAD_DIR", str(DEFAULT_DOWNLOAD_DIR))).expanduser()
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

HTTP = requests.Session()
HTTP.headers.update({"User-Agent": "DIABLO-Play-Song-API/2.0 (music metadata lookup)"})

YDL_BASE = {
    "quiet": True,
    "no_warnings": True,
    "noplaylist": True,
    "extract_flat": False,
    "socket_timeout": 20,
    "retries": 2,
    "extractor_retries": 2,
    "fragment_retries": 2,
}

# These are real yt-dlp search prefixes. Do not add unsupported pseudo-schemes
# such as bcsearch1 or mcsearch1.
# Fallback priority: YouTube first, then SoundCloud, then other providers.
YTDLP_PROVIDERS = {
    "youtube": "ytsearch1:{query}",
    "soundcloud": "scsearch1:{query}",
    "youtube_music": "ytmsearch1:{query}",
    "yahoo_video": "yvsearch1:{query}",
}

PREVIEW_PROVIDERS = ("deezer", "itunes")
ALL_PROVIDERS = tuple(YTDLP_PROVIDERS) + PREVIEW_PROVIDERS


def clean_query(value):
    value = (value or "").strip()
    if not value or len(value) > 200:
        raise ValueError("Provide a song query (max 200 characters).")
    return value


def first_result(info):
    entries = info.get("entries") if info else None
    return next((x for x in entries or [] if x), info)


def normalize_ytdlp_song(item, provider):
    if not item or not item.get("url"):
        raise RuntimeError("No playable result")
    return {
        "id": str(item.get("id") or uuid.uuid4().hex[:12]),
        "title": item.get("title") or "Unknown title",
        "artist": item.get("artist") or item.get("uploader") or "Unknown artist",
        "duration": item.get("duration"),
        "thumbnail": item.get("thumbnail"),
        "webpage_url": item.get("webpage_url") or item.get("original_url"),
        "source": provider,
        "audio_url": item["url"],
        "ext": item.get("ext") or "unknown",
        "is_preview": False,
    }


def search_ytdlp(query, provider):
    target = YTDLP_PROVIDERS[provider].format(query=query)
    opts = dict(YDL_BASE)
    opts["format"] = "bestaudio/best"
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(target, download=False)
    return normalize_ytdlp_song(first_result(info), provider)


def search_deezer(query):
    # Deezer's public catalogue endpoint returns short preview clips, not full tracks.
    response = HTTP.get(
        "https://api.deezer.com/search/track",
        params={"q": query, "limit": 1}, timeout=12
    )
    response.raise_for_status()
    data = response.json().get("data") or []
    if not data or not data[0].get("preview"):
        raise RuntimeError("No Deezer preview available")
    item = data[0]
    return {
        "id": str(item.get("id")),
        "title": item.get("title") or "Unknown title",
        "artist": (item.get("artist") or {}).get("name", "Unknown artist"),
        "duration": item.get("duration"),
        "thumbnail": (item.get("album") or {}).get("cover_medium"),
        "webpage_url": item.get("link"),
        "source": "deezer",
        "audio_url": item["preview"],
        "ext": "mp3",
        "is_preview": True,
        "preview_seconds": 30,
    }


def search_itunes(query):
    # Apple's Search API provides promotional 30-second previews only.
    response = HTTP.get(
        "https://itunes.apple.com/search",
        params={"term": query, "entity": "song", "limit": 1}, timeout=12
    )
    response.raise_for_status()
    data = response.json().get("results") or []
    if not data or not data[0].get("previewUrl"):
        raise RuntimeError("No Apple preview available")
    item = data[0]
    return {
        "id": str(item.get("trackId")),
        "title": item.get("trackName") or "Unknown title",
        "artist": item.get("artistName") or "Unknown artist",
        "duration": round((item.get("trackTimeMillis") or 0) / 1000) or 30,
        "thumbnail": item.get("artworkUrl100"),
        "webpage_url": item.get("trackViewUrl"),
        "source": "itunes",
        "audio_url": item["previewUrl"],
        "ext": "m4a",
        "is_preview": True,
        "preview_seconds": 30,
    }


PREVIEW_SEARCHERS = {"deezer": search_deezer, "itunes": search_itunes}


def provider_order(source):
    if source == "auto":
        # Independent catalogue previews are kept after full-track sources.
        return ["youtube", "soundcloud", "youtube_music", "yahoo_video", "deezer", "itunes"]
    if source not in ALL_PROVIDERS:
        raise ValueError("source must be auto, " + ", ".join(ALL_PROVIDERS))
    return [source]


def search_provider(query, provider):
    if provider in YTDLP_PROVIDERS:
        return search_ytdlp(query, provider)
    return PREVIEW_SEARCHERS[provider](query)


def extract_song(query, source="auto"):
    errors = []
    for provider in provider_order(source):
        try:
            song = search_provider(query, provider)
            song["fallback_order"] = provider_order(source)
            return song
        except Exception as exc:
            # Continue on rate limits, blocked requests, no results, or extractor errors.
            errors.append(f"{provider}: {str(exc)[:180]}")
            time.sleep(0.25)
    raise RuntimeError("All providers failed. " + " | ".join(errors))


def get_ytdlp_download_targets(query, source):
    order = provider_order(source)
    return [(name, YTDLP_PROVIDERS[name].format(query=query))
            for name in order if name in YTDLP_PROVIDERS]


@app.get("/")
def home():
    return jsonify({
        "name": "DIABLO PLAY SONG API",
        "version": "2.1",
        "status": "online",
        "endpoints": {
            "GET /search?q=pinklips": "Search song metadata",
            "GET /play?q=pinklips": "Return audio URL and metadata",
            "GET /stream?q=pinklips": "Redirect to playable audio",
            "GET /download?q=pinklips": "Download full audio where supported",
            "GET /health": "Health check",
        },
        "auto_fallback_order": ["youtube", "soundcloud", "youtube_music", "yahoo_video", "deezer_preview", "itunes_preview"],
        "note": "Deezer and Apple provide short previews only, not full tracks."
    })


@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": "DIABLO PLAY SONG API", "version": "2.1"})


@app.get("/search")
def search():
    try:
        q = clean_query(request.args.get("q"))
        source = request.args.get("source", "auto").lower()
        song = extract_song(q, source)
        song.pop("audio_url", None)
        return jsonify({"success": True, "result": song})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": "Song not found", "details": str(exc)}), 404


@app.get("/play")
def play():
    try:
        q = clean_query(request.args.get("q"))
        source = request.args.get("source", "auto").lower()
        song = extract_song(q, source)
        stream_url = request.host_url.rstrip("/") + "/stream?" + urlencode({"q": q, "source": source})
        return jsonify({
            "success": True,
            "title": song["title"],
            "artist": song["artist"],
            "duration": song["duration"],
            "thumbnail": song["thumbnail"],
            "source": song["source"],
            "is_preview": song.get("is_preview", False),
            "preview_seconds": song.get("preview_seconds"),
            "webpage_url": song["webpage_url"],
            "audio_url": song["audio_url"],
            "stream_url": stream_url,
        })
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": "Unable to get playable audio", "details": str(exc)}), 404


@app.get("/stream")
def stream():
    try:
        q = clean_query(request.args.get("q"))
        source = request.args.get("source", "auto").lower()
        song = extract_song(q, source)
        return redirect(song["audio_url"], code=302)
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"success": False, "error": "Stream unavailable", "details": str(exc)}), 404


@app.get("/download")
def download():
    try:
        q = clean_query(request.args.get("q"))
        source = request.args.get("source", "auto").lower()
        filename = re.sub(r"[^a-zA-Z0-9._-]+", "_", q).strip("._")[:70] or "song"
        errors = []

        # First try full-track-capable yt-dlp providers.
        for provider, target in get_ytdlp_download_targets(q, source):
            try:
                outtmpl = str(DOWNLOAD_DIR / (filename + "_%(id)s.%(ext)s"))
                opts = dict(YDL_BASE)
                opts.update({
                    "format": "bestaudio/best",
                    "outtmpl": outtmpl,
                    "postprocessors": [{
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "192",
                    }],
                })
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(target, download=True)
                item = first_result(info)
                if item:
                    candidate = DOWNLOAD_DIR / f"{filename}_{item.get('id')}.mp3"
                    if candidate.exists():
                        return send_file(candidate, as_attachment=True, download_name=candidate.name)
            except Exception as exc:
                errors.append(f"{provider}: {str(exc)[:180]}")

        # Last-resort preview download (short sample only).
        if source in ("auto", "deezer", "itunes"):
            for provider in ([source] if source != "auto" else ["deezer", "itunes"]):
                try:
                    song = search_provider(q, provider)
                    response = HTTP.get(song["audio_url"], timeout=20)
                    response.raise_for_status()
                    suffix = ".m4a" if song["ext"] == "m4a" else ".mp3"
                    path = DOWNLOAD_DIR / f"{filename}_{song['id']}{suffix}"
                    path.write_bytes(response.content)
                    return send_file(path, as_attachment=True, download_name=path.name)
                except Exception as exc:
                    errors.append(f"{provider}: {str(exc)[:180]}")

        return jsonify({"success": False, "error": "Download failed on available sources", "details": errors}), 404
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


if __name__ == "__main__":
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
