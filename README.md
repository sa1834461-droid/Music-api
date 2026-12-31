# DIABLO PLAY SONG API v2.1

Flask song lookup and audio URL API with provider fallback.

## Auto fallback order
1. YouTube (`ytsearch1`) — default
2. SoundCloud (`scsearch1`)
3. YouTube Music (`ytmsearch1`)
4. Yahoo Video (`yvsearch1`)
5. Deezer catalogue preview (short preview only)
6. Apple/iTunes catalogue preview (short preview only)

Deezer and Apple/iTunes are independent catalogue APIs, but their audio URLs are short previews (typically about 30 seconds), not full songs. YouTube Music and YouTube are separate search extractors but share YouTube infrastructure/limits. No provider can guarantee every track is available.

## Endpoints
- `GET /` — API overview
- `GET /health` — health check
- `GET /search?q=pinklips` — metadata
- `GET /play?q=pinklips` — metadata and audio URL
- `GET /stream?q=pinklips` — redirect to playable audio
- `GET /download?q=pinklips` — download full audio from supported yt-dlp sources, or a short catalogue preview as last resort

Manual source examples:
- `/play?q=pinklips&source=soundcloud`
- `/play?q=pinklips&source=youtube_music`
- `/play?q=pinklips&source=yahoo_video`
- `/play?q=pinklips&source=deezer`
- `/play?q=pinklips&source=itunes`

## Run in Termux
```bash
pip install -r requirements.txt
python app.py
```

Downloads are saved in `downloads/` beside `app.py` by default. Set `DOWNLOAD_DIR` to change it.

## Render
Build: `pip install -r requirements.txt`
Start: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120`
Health check: `/health`

Only use audio you own, are licensed to use, or are otherwise permitted to access. Extracted media URLs can expire; call `/play` again to refresh.
