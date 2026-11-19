import base64
import html
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
import pysubs2
import requests
import urllib3.util.connection as urllib3_cn
import yt_dlp
from yt_dlp.utils import download_range_func
from youtube_transcript_api import YouTubeTranscriptApi

# Force IPv4 so unstable Wi-Fi/mobile hotspots do not stall on IPv6 handshakes
urllib3_cn.allowed_gai_family = lambda: socket.AF_INET

PROJECT_DIR = Path(__file__).resolve().parent
ENV_FILE = PROJECT_DIR / ".env"

CAM_PRESETS = {
    "split_bl": {"x": 0.015, "y": 0.69, "w": 0.28, "h": 0.29},
    "split_br": {"x": 0.705, "y": 0.69, "w": 0.28, "h": 0.29},
    "split_tl": {"x": 0.015, "y": 0.02, "w": 0.28, "h": 0.29},
    "split_tr": {"x": 0.705, "y": 0.02, "w": 0.28, "h": 0.29},
}

LAYOUT_MODES = {
    "split_bl": "Streamer Split — Webcam Bottom-Left",
    "split_br": "Streamer Split — Webcam Bottom-Right",
    "split_tl": "Streamer Split — Webcam Top-Left",
    "split_tr": "Streamer Split — Webcam Top-Right",
    "split_custom": "Streamer Split — Custom Dragged Box",
    "split_wide": "Streamer Split — Wide Gameplay (Full HUD)",
    "center": "9:16 Center Crop (Full Screen)",
}

CAPTION_STYLES = {
    "hormozi": {
        "name": "Viral Pop (Hormozi)",
        "desc": "Bold uppercase with word-by-word yellow pop",
        "font": "Arial Black",
        "size": 68,
        "bold": True,
        "primary": (255, 255, 255, 0),
        "outline_color": (0, 0, 0, 0),
        "back_color": (0, 0, 0, 160),
        "outline": 5,
        "shadow": 2,
        "border_style": 1,
        "margin_v": 280,
        "highlight_bgr": "&H00FFFF&",
        "uppercase": True,
        "words_per_chunk": 3,
    },
    "neon": {
        "name": "Cyber Neon",
        "desc": "Electric cyan text with magenta active-word glow",
        "font": "Arial Black",
        "size": 66,
        "bold": True,
        "primary": (0, 245, 255, 0),
        "outline_color": (12, 16, 36, 0),
        "back_color": (0, 0, 0, 150),
        "outline": 4,
        "shadow": 3,
        "border_style": 1,
        "margin_v": 280,
        "highlight_bgr": "&HC840FF&",
        "uppercase": True,
        "words_per_chunk": 3,
    },
    "pill": {
        "name": "Editorial Box",
        "desc": "Crisp white captions inside a dark studio pill",
        "font": "Segoe UI",
        "size": 56,
        "bold": True,
        "primary": (255, 255, 255, 0),
        "outline_color": (15, 23, 42, 40),
        "back_color": (15, 23, 42, 40),
        "outline": 14,
        "shadow": 0,
        "border_style": 3,
        "margin_v": 250,
        "highlight_bgr": "&H78FF50&",
        "uppercase": False,
        "words_per_chunk": 5,
    },
    "minimal": {
        "name": "Cinema Minimal",
        "desc": "Clean soft-cream subtitles with subtle shadow",
        "font": "Segoe UI",
        "size": 54,
        "bold": False,
        "primary": (248, 250, 252, 0),
        "outline_color": (0, 0, 0, 80),
        "back_color": (0, 0, 0, 120),
        "outline": 2,
        "shadow": 2,
        "border_style": 1,
        "margin_v": 220,
        "highlight_bgr": None,
        "uppercase": False,
        "words_per_chunk": 6,
    },
}


def load_saved_api_key() -> str:
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        if os.environ.get(var):
            return os.environ[var].strip()
    if ENV_FILE.is_file():
        for raw in ENV_FILE.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
            line = raw.lstrip("\ufeff").strip()
            if line.startswith("GEMINI_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def save_api_key(api_key: str) -> None:
    clean = api_key.strip()
    if not clean:
        return
    os.environ["GEMINI_API_KEY"] = clean
    lines = []
    if ENV_FILE.is_file():
        lines = [
            l.lstrip("\ufeff")
            for l in ENV_FILE.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
            if not l.lstrip("\ufeff").startswith("GEMINI_API_KEY=")
        ]
    lines.append(f"GEMINI_API_KEY={clean}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def clean_caption_text(text: str) -> str:
    """Strips YouTube speaker chevrons (>>), bracketed audio tags ([music]), and stray underscores."""
    if not text:
        return ""
    t = html.unescape(str(text))
    t = re.sub(r"(?:^|\s)>>+\s*", " ", t)
    t = re.sub(r"^\s*>+\s*", " ", t)
    t = re.sub(r"\[[^\]]*\]", " ", t)
    t = re.sub(r"\((?:music|singing|applause|laughter|cheering|noise|inaudible|silence)[^)]*\)", " ", t, flags=re.IGNORECASE)
    t = re.sub(r"\b_+\b", " ", t)
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def clean_error(msg: str) -> str:
    txt = re.sub(r"(?:\x1b)?\[[0-9;]*m", "", str(msg)).strip()
    return re.sub(r"^ERROR:\s*(?:\[[^\]]+\]\s*[0-9A-Za-z_-]{11}:\s*)?", "", txt).strip()


def format_ts(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hrs}:{mins:02d}:{secs:02d}" if hrs else f"{mins:02d}:{secs:02d}"


def extract_video_id(url: str) -> str:
    patterns = [
        r"(?:v=|\/)([0-9A-Za-z_-]{11}).*",
        r"youtu\.be\/([0-9A-Za-z_-]{11})",
        r"shorts\/([0-9A-Za-z_-]{11})",
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    raise ValueError("Could not extract a valid YouTube video ID from that URL.")


def _client_auth_candidates() -> list[tuple[str, dict]]:
    """Returns YouTube client configs from most reliable native-HD client to fallback."""
    cookies_file = PROJECT_DIR / "cookies.txt"
    if cookies_file.is_file():
        return [
            ("cookies+default", {"cookiefile": str(cookies_file)}),
            ("cookies+web_safari", {"cookiefile": str(cookies_file), "extractor_args": {"youtube": {"player_client": ["web_safari"]}}}),
            ("cookies+tv", {"cookiefile": str(cookies_file), "extractor_args": {"youtube": {"player_client": ["tv"]}}}),
        ]
    return [
        ("default", {}),
        ("web_safari", {"extractor_args": {"youtube": {"player_client": ["web_safari"]}}}),
        ("android_vr", {"extractor_args": {"youtube": {"player_client": ["android_vr"]}}}),
        ("tv", {"extractor_args": {"youtube": {"player_client": ["tv"]}}}),
    ]


def run_yt_dlp(url: str, base_opts: dict, download: bool = False) -> dict | None:
    last_err = ""
    for _, auth_opts in _client_auth_candidates():
        opts = {**base_opts, **auth_opts}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(url, download=download)
        except Exception as exc:
            last_err = clean_error(exc)

    cookies_file = PROJECT_DIR / "cookies.txt"
    for browser in ("edge", "chrome", "firefox", "brave"):
        try:
            browser_opts = {**base_opts, "cookiesfrombrowser": (browser,)}
            with yt_dlp.YoutubeDL(browser_opts) as ydl:
                return ydl.extract_info(url, download=download)
        except Exception:
            continue

    if "live event has ended" in last_err.lower():
        raise RuntimeError(
            "This livestream has ended and its VOD replay is still processing on YouTube "
            "(or the streamer disabled VOD replays)."
        )
    if "not a bot" in last_err.lower() or "sign in" in last_err.lower():
        raise RuntimeError(
            "YouTube blocked unauthenticated requests on this IP. Export cookies via "
            f"'Get cookies.txt LOCALLY' into {cookies_file} and retry."
        )
    raise RuntimeError(last_err or "Could not extract video info from YouTube.")


def _decode_rgb_grid(frame_path: Path, W: int = 160, H: int = 90):
    raw = subprocess.check_output(
        [
            "ffmpeg", "-v", "error", "-i", str(frame_path),
            "-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        stderr=subprocess.DEVNULL,
        timeout=8,
    )
    if len(raw) < W * H * 3:
        return None
    gray = [[0.0] * W for _ in range(H)]
    skin = [[0] * W for _ in range(H)]
    for y in range(H):
        row_off = y * W * 3
        g_row = gray[y]
        s_row = skin[y]
        for x in range(W):
            idx = row_off + x * 3
            r = raw[idx]
            g = raw[idx + 1]
            b = raw[idx + 2]
            yv = 0.299 * r + 0.587 * g + 0.114 * b
            cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
            cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
            g_row[x] = yv
            std_skin = (45.0 < yv < 235.0 and 77.0 <= cb <= 127.0 and 133.0 <= cr <= 173.0)
            led_skin = (r > 65 and r > g * 1.12 and b > g * 0.85 and yv < 225.0)
            if std_skin or led_skin:
                s_row[x] = 1
    return gray, skin


def _gemini_vision_boxes(frame_path: Path, is_wide: bool = False) -> dict | None:
    key = load_saved_api_key()
    if not key or not frame_path.is_file():
        return None
    gw = 0.75 if is_wide else 0.4688
    img_b64 = base64.b64encode(frame_path.read_bytes()).decode("ascii")
    prompt = (
        "You are framing a 16:9 gaming livestream screenshot for a 9:16 vertical split-screen Short.\n"
        "Locate TWO regions using normalized integer coordinates [ymin, xmin, ymax, xmax] from 0 to 1000:\n"
        "1. webcam_box_2d: The streamer's small Picture-in-Picture (PiP) camera overlay box (usually near the left or right border, showing the real-life streamer in their room/chair, often near a stream chat widget). Do NOT select 3D game characters, cutscenes, or text signs.\n"
        "2. gameplay_box_2d: The main 3D game action/vehicle/character area. Exclude the webcam box and exclude any vertical stream chat overlay.\n"
        "Return ONLY valid JSON:\n"
        "{\n"
        '  "has_webcam": true,\n'
        '  "is_fullscreen_facecam": false,\n'
        '  "webcam_box_2d": [410, 10, 620, 185],\n'
        '  "gameplay_box_2d": [50, 260, 950, 960]\n'
        "}"
    )
    try:
        parsed, _ = call_gemini(
            key,
            "gemini-2.5-flash",
            [
                {"inlineData": {"mimeType": "image/jpeg", "data": img_b64}},
                {"text": prompt},
            ],
            low_res_video=False,
        )
    except Exception:
        return None

    def _norm_box(arr):
        if not isinstance(arr, (list, tuple)) or len(arr) != 4:
            return None
        y0, x0, y1, x1 = [max(0.0, min(1000.0, float(v))) / 1000.0 for v in arr]
        if x1 <= x0 + 0.03 or y1 <= y0 + 0.03:
            return None
        return {"x": round(x0, 4), "y": round(y0, 4), "w": round(x1 - x0, 4), "h": round(y1 - y0, 4)}

    wb = _norm_box(parsed.get("webcam_box_2d"))
    gb = _norm_box(parsed.get("gameplay_box_2d"))

    if parsed.get("is_fullscreen_facecam"):
        cx_mid = (wb["x"] + wb["w"] * 0.5) if wb else 0.5
        cw = 0.3164
        cx = round(max(0.0, min(1.0 - cw, cx_mid - cw * 0.5)), 4)
        return {
            "found_cam": True,
            "layout": "center",
            "cam_box": {"x": cx, "y": 0.0, "w": cw, "h": 1.0},
            "game_box": {"x": round(0.5 - gw * 0.5, 4), "y": 0.0, "w": gw, "h": 1.0},
        }

    has_cam = bool(parsed.get("has_webcam") and wb and wb["w"] <= 0.45 and wb["h"] <= 0.55)
    g_mid = (gb["x"] + gb["w"] * 0.5) if gb else 0.55
    gx = max(0.0, min(1.0 - gw, g_mid - gw * 0.5))

    # Prevent gameplay box from overlapping the streamer webcam/chat side
    if has_cam:
        cam_center = wb["x"] + wb["w"] * 0.5
        if cam_center < 0.40:
            gx = max(gx, min(1.0 - gw, wb["x"] + wb["w"] + 0.02))
        elif cam_center > 0.60:
            gx = min(gx, max(0.0, wb["x"] - gw - 0.02))

    gx = round(max(0.0, min(1.0 - gw, gx)), 4)

    if has_cam:
        return {
            "found_cam": True,
            "layout": "split_wide" if is_wide else "split_custom",
            "cam_box": wb,
            "game_box": {"x": gx, "y": 0.0, "w": gw, "h": 1.0},
        }

    return {
        "found_cam": False,
        "layout": "split_wide" if is_wide else "split_bl",
        "cam_box": CAM_PRESETS["split_bl"].copy(),
        "game_box": {"x": gx, "y": 0.0, "w": gw, "h": 1.0},
    }


def detect_webcam_and_gameplay(frame_path: Path, frame_path_2: Path | None = None, is_wide: bool = False) -> dict:
    """Detects OBS PiP webcam box & gameplay focus via Gemini Vision with local pixel-grid fallback."""
    vision_res = _gemini_vision_boxes(frame_path, is_wide=is_wide)
    if vision_res is not None:
        return vision_res

    gw = 0.75 if is_wide else 0.4688
    default_cam = CAM_PRESETS["split_bl"].copy()
    default_game = compute_auto_game_box(default_cam, is_wide=is_wide)

    try:
        W, H = 160, 90
        decoded1 = _decode_rgb_grid(frame_path, W, H)
        if decoded1 is None:
            return {"found_cam": False, "layout": "split_bl", "cam_box": default_cam, "game_box": default_game}
        gray, skin = decoded1

        gx = [[0.0] * W for _ in range(H)]
        gy = [[0.0] * W for _ in range(H)]
        for y in range(H):
            for x in range(1, W):
                gx[y][x] = abs(gray[y][x] - gray[y][x - 1])
        for y in range(1, H):
            for x in range(W):
                gy[y][x] = abs(gray[y][x] - gray[y - 1][x])

        def rect_mean(grid, x0: int, y0: int, x1: int, y1: int) -> float:
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(W, x1), min(H, y1)
            if x1 <= x0 or y1 <= y0:
                return 0.0
            return sum(sum(grid[yy][x0:x1]) for yy in range(y0, y1)) / ((x1 - x0) * (y1 - y0))

        y_band_0, y_band_1 = int(H * 0.14), int(H * 0.86)
        band_h = max(1, y_band_1 - y_band_0)
        col_energy = [sum(gx[y][x] + gy[y][x] for y in range(y_band_0, y_band_1)) / band_h for x in range(W)]

        win_px = max(6, int(gw * W))
        best_g_score, best_gx = -1.0, 0.5 - gw * 0.5
        for px in range(0, int((1.0 - gw) * W) + 1):
            cand_x = px / float(W)
            detail = sum(col_energy[px:min(W, px + win_px)]) / win_px
            score = detail * (1.0 - 0.18 * abs(cand_x - (0.5 - gw * 0.5)))
            if score > best_g_score:
                best_g_score, best_gx = score, cand_x

        best_score, best_box = -1.0, None
        for inset in (0, 2, 5):
            for w_pct in (0.18, 0.22, 0.26, 0.30):
                cw_px = int(w_pct * W)
                for x0, x1 in ((inset, inset + cw_px), (W - inset - cw_px, W - inset)):
                    for h_pct in (0.20, 0.25, 0.30, 0.34):
                        ch_px = int(h_pct * H)
                        for y0 in range(0, H - ch_px + 1, 3):
                            y1 = y0 + ch_px
                            face_core = rect_mean(skin, x0 + int(cw_px * 0.2), y0 + int(ch_px * 0.15), x0 + int(cw_px * 0.8), y0 + int(ch_px * 0.85))
                            if face_core < 0.08:
                                continue
                            clutter = rect_mean(gx, x0 + 3, y0 + 3, x1 - 3, y1 - 3)
                            sc = face_core * 4.0 + max(0.0, (18.0 - clutter) * 0.04)
                            if sc > best_score:
                                best_score, best_box = sc, (x0, y0, x1, y1)

        if best_box is not None:
            rx0, ry0, rx1, ry1 = best_box
            cam_box = {
                "x": round(rx0 / float(W), 4),
                "y": round(ry0 / float(H), 4),
                "w": round((rx1 - rx0) / float(W), 4),
                "h": round((ry1 - ry0) / float(H), 4),
            }
            return {
                "found_cam": True,
                "layout": "split_wide" if is_wide else "split_custom",
                "cam_box": cam_box,
                "game_box": {"x": round(best_gx, 4), "y": 0.0, "w": gw, "h": 1.0},
            }

        return {
            "found_cam": False,
            "layout": "split_wide" if is_wide else "split_bl",
            "cam_box": default_cam,
            "game_box": {"x": round(best_gx, 4), "y": 0.0, "w": gw, "h": 1.0},
        }
    except Exception:
        return {"found_cam": False, "layout": "split_bl", "cam_box": default_cam, "game_box": default_game}


_FRAME_STREAM_CACHE: dict[str, tuple[str, dict]] = {}


def _cached_detect(frame_path: Path, is_wide: bool = False) -> dict:
    tag = "w" if is_wide else "n"
    det_cache = frame_path.with_name(f"{frame_path.stem}_{tag}.json")
    if det_cache.is_file():
        try:
            return json.loads(det_cache.read_text(encoding="utf-8"))
        except Exception:
            pass
    det = detect_webcam_and_gameplay(frame_path, is_wide=is_wide)
    try:
        det_cache.write_text(json.dumps(det), encoding="utf-8")
    except Exception:
        pass
    return det


def grab_preview_frame(url: str, start: float, index: int, output_dir: str = "output", is_wide: bool = False) -> dict:
    """Grabs frame at `start` via cached stream HTTP seek or 2s yt-dlp section fallback, caching JPEG & vision boxes."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed or not on PATH.")

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    video_id = extract_video_id(url)
    frame_name = f"{video_id}_frame_{index}_{int(start)}.jpg"
    frame_path = out_path / frame_name

    if frame_path.exists() and frame_path.stat().st_size > 1024:
        return {"url": f"/output/{frame_name}", "detected": _cached_detect(frame_path, is_wide=is_wide)}

    for local_sec in list(out_path.glob(f"{video_id}_native_raw_{index}_*.mp4")) + [out_path / f"{video_id}_native_source.mp4"]:
        if local_sec.exists() and local_sec.stat().st_size > 10240:
            offset = (1.0 if start >= 1.0 else start) if "_native_raw_" in local_sec.name else start
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(offset), "-i", str(local_sec), "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(frame_path)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
            if frame_path.exists() and frame_path.stat().st_size > 1024:
                return {"url": f"/output/{frame_name}", "detected": _cached_detect(frame_path, is_wide=is_wide)}

    def _try_seek(stream_url: str, headers: dict) -> bool:
        hdrs = dict(headers or {})
        ua = hdrs.pop("User-Agent", None)
        hdr_str = "".join(f"{k}: {v}\r\n" for k, v in hdrs.items())
        cmd = ["ffmpeg", "-y", "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2"]
        if ua:
            cmd.extend(["-user_agent", ua])
        if hdr_str:
            cmd.extend(["-headers", hdr_str])
        cmd.extend(["-ss", f"{max(0.0, start):.2f}", "-i", stream_url, "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(frame_path)])
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
        return frame_path.exists() and frame_path.stat().st_size > 1024

    cached = _FRAME_STREAM_CACHE.get(video_id)
    if cached and _try_seek(cached[0], cached[1]):
        return {"url": f"/output/{frame_name}", "detected": _cached_detect(frame_path, is_wide=is_wide)}

    for _, auth_opts in _client_auth_candidates():
        try:
            info_opts = {
                **auth_opts,
                "format": "best[height<=480][ext=mp4]/bestvideo[height<=480]/best[height<=720]/best",
                "quiet": True,
                "no_warnings": True,
                "socket_timeout": 15,
            }
            with yt_dlp.YoutubeDL(info_opts) as ydl:
                info = ydl.extract_info(url, download=False) or {}

            stream_url = info.get("url")
            headers = dict(info.get("http_headers") or {})
            if not stream_url and info.get("requested_formats"):
                fmt0 = info["requested_formats"][0]
                stream_url = fmt0.get("url")
                headers.update(fmt0.get("http_headers") or {})

            if stream_url and _try_seek(stream_url, headers):
                _FRAME_STREAM_CACHE[video_id] = (stream_url, headers)
                return {"url": f"/output/{frame_name}", "detected": _cached_detect(frame_path, is_wide=is_wide)}
        except Exception:
            continue

    tmp_snip = out_path / f"{video_id}_snip_{index}_{int(start)}.mp4"
    try:
        run_yt_dlp(
            url,
            {
                "format": "best[height<=480][ext=mp4]/bestvideo[height<=480]/best",
                "outtmpl": str(tmp_snip),
                "download_ranges": download_range_func(None, [(max(0.0, start), max(0.0, start) + 2.0)]),
                "quiet": True,
                "no_warnings": True,
                "socket_timeout": 20,
            },
            download=True,
        )
        if tmp_snip.exists() and tmp_snip.stat().st_size > 0:
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(tmp_snip), "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4", str(frame_path)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
            )
    except Exception:
        pass
    finally:
        if tmp_snip.exists():
            tmp_snip.unlink(missing_ok=True)

    if not (frame_path.exists() and frame_path.stat().st_size > 1024):
        raise RuntimeError("Could not capture preview frame at this timestamp.")
    return {"url": f"/output/{frame_name}", "detected": _cached_detect(frame_path, is_wide=is_wide)}


def fetch_transcript(url: str, video_id: str, info: dict, cache_dir: Path) -> tuple[list[dict], str]:
    try:
        api = YouTubeTranscriptApi()
        chosen_lang = "en"
        if hasattr(api, "list"):
            t_list = list(api.list(video_id))
            chosen = next((t for t in t_list if t.language_code.startswith("en")), t_list[0] if t_list else None)
            if chosen:
                chosen_lang = chosen.language_code
                fetched = chosen.fetch()
                raw = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else list(fetched)
            else:
                raw = []
        elif hasattr(api, "fetch"):
            fetched = api.fetch(video_id)
            raw = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else list(fetched)
        else:
            raw = YouTubeTranscriptApi.get_transcript(video_id)

        segments = [
            {
                "text": clean_caption_text(item["text"] if isinstance(item, dict) else item.text),
                "start": float(item["start"] if isinstance(item, dict) else item.start),
                "duration": float(item["duration"] if isinstance(item, dict) else item.duration),
            }
            for item in raw
        ]
        segments = [s for s in segments if s["text"]]
        if segments:
            return segments, chosen_lang
    except Exception:
        pass

    avail = {}
    avail.update(info.get("automatic_captions") or {})
    avail.update(info.get("subtitles") or {})
    langs = [k for k in avail.keys() if k != "live_chat"]
    chosen_lang = next((k for k in langs if k == "en" or k.startswith("en-")), langs[0] if langs else "en")

    try:
        sub_opts = {
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": [chosen_lang, "en"],
            "subtitlesformat": "json3",
            "outtmpl": str(cache_dir / f"{video_id}.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 25,
            "retries": 3,
        }
        run_yt_dlp(url, sub_opts, download=True)

        json3_files = list(cache_dir.glob(f"{video_id}*.json3"))
        if json3_files:
            data = json.loads(json3_files[0].read_text(encoding="utf-8"))
            segments = []
            for event in data.get("events", []):
                segs = event.get("segs")
                if not segs or "tStartMs" not in event:
                    continue
                text = clean_caption_text("".join(s.get("utf8", "") for s in segs))
                if text:
                    segments.append({
                        "text": text,
                        "start": event["tStartMs"] / 1000.0,
                        "duration": event.get("dDurationMs", 2000) / 1000.0,
                    })
            if segments:
                return segments, chosen_lang
    except Exception:
        pass

    return [], ""


STATUS_TEXT = "Idle"


def set_status(msg: str) -> None:
    global STATUS_TEXT
    STATUS_TEXT = msg
    print(f"[Studio] {msg}", flush=True)


def get_status() -> str:
    return STATUS_TEXT


def list_available_models(api_key: str) -> list[str]:
    try:
        r = requests.get(f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}", timeout=12)
        if r.status_code == 200:
            blocked = ("embedding", "imagen", "veo", "tts", "aqa", "robotics", "pro")
            models = [
                m["name"].replace("models/", "")
                for m in r.json().get("models", [])
                if "generateContent" in m.get("supportedGenerationMethods", [])
                and "gemini" in m.get("name", "").lower()
                and not any(b in m["name"].lower() for b in blocked)
            ]
            return sorted(models, reverse=True)
    except Exception:
        pass
    return []


def condense_long_transcript(
    segments: list[dict],
    heatmap: list[dict],
    clip_duration: int,
    max_chars: int = 32000,
) -> str:
    full_lines = [f"[{s['start']:.1f}s] {s['text']}" for s in segments]
    joined = "\n".join(full_lines)
    if len(joined) <= max_chars:
        return joined

    total_end = segments[-1]["start"] + segments[-1]["duration"]
    step = max(25.0, float(clip_duration) * 0.75)
    windows = []
    idx = 0
    t = 0.0
    while t < total_end and idx < len(segments):
        while idx < len(segments) and segments[idx]["start"] < t:
            idx += 1
        if idx >= len(segments):
            break
        w_end = t + max(45.0, float(clip_duration))
        chunk = []
        j = idx
        while j < len(segments) and segments[j]["start"] < w_end:
            chunk.append(segments[j])
            j += 1
        if chunk:
            text = " ".join(x["text"] for x in chunk)
            hm = max(
                (
                    float(h.get("value", 0))
                    for h in heatmap
                    if float(h.get("end_time", 0)) >= t and float(h.get("start_time", 0)) <= w_end
                ),
                default=0.0,
            )
            punct = text.count("?") * 2 + text.count("!")
            score = (hm * 100.0) + (len(text.split()) / max(1.0, w_end - t)) * 5.0 + punct
            windows.append((score, t, chunk))
        t += step

    windows.sort(key=lambda x: x[0], reverse=True)
    picked = []
    used_chars = 0
    for _, start_t, chunk in windows:
        block = "\n".join(f"[{s['start']:.1f}s] {s['text']}" for s in chunk)
        if used_chars + len(block) + 12 > max_chars:
            continue
        picked.append((start_t, block))
        used_chars += len(block) + 12

    picked.sort(key=lambda x: x[0])
    return "\n---\n".join(b for _, b in picked)


def call_gemini(api_key: str, model: str, parts: list[dict], low_res_video: bool = False) -> tuple[dict, str]:
    base_gen_cfg = {
        "temperature": 0.2,
        "responseMimeType": "application/json",
    }
    if low_res_video:
        base_gen_cfg["mediaResolution"] = "MEDIA_RESOLUTION_LOW"

    candidates = [model] + [m for m in list_available_models(api_key) if "flash" in m]
    candidates = ["gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"] + [m for m in candidates if m not in ("gemini-3.8-flash", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite")]
    for backup in ("gemini-2.5-flash", "gemini-flash-lite-latest"):
        if backup not in candidates:
            candidates.append(backup)

    read_timeout = 45 if low_res_video else 28
    discovered = False
    last_err = ""

    for current_model in candidates[:6]:
        set_status(f"Asking {current_model} to identify & explain viral moments...")
        gen_cfg = dict(base_gen_cfg)
        if "2.5" in current_model or "3." in current_model:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": 0}
        payload = {"contents": [{"parts": parts}], "generationConfig": gen_cfg}
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{current_model}:generateContent?key={api_key}"
        try:
            resp = requests.post(endpoint, json=payload, timeout=(10, read_timeout))
        except requests.exceptions.Timeout as exc:
            last_err = f"Gemini timed out on {current_model} ({exc})."
            continue
        except requests.exceptions.RequestException as exc:
            last_err = f"Network error reaching Gemini API: {exc}"
            continue

        if resp.status_code == 200:
            data = resp.json()
            try:
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
            except (KeyError, IndexError) as exc:
                raise RuntimeError("Gemini returned an empty response.") from exc
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip())
            return json.loads(cleaned), current_model

        try:
            detail = resp.json().get("error", {}).get("message", resp.text)
        except Exception:
            detail = resp.text
        last_err = f"Gemini API error ({resp.status_code}): {detail}"

        if not discovered:
            discovered = True
            for m in list_available_models(api_key):
                if m not in candidates:
                    candidates.append(m)

    raise RuntimeError(last_err)


_WHISPER_MODEL = None


def get_whisper_model():
    global _WHISPER_MODEL
    if _WHISPER_MODEL is None:
        from faster_whisper import WhisperModel
        local_dir = PROJECT_DIR / 'models' / 'whisper-base'
        if not (local_dir / 'model.bin').is_file():
            raise FileNotFoundError('Local model not present')
        set_status('Loading local Whisper AI model...')
        _WHISPER_MODEL = WhisperModel(str(local_dir), device='cpu', compute_type='int8', local_files_only=True)
    return _WHISPER_MODEL


def fetch_audio_window_ffmpeg(audio_url: str, headers: dict, start: float, dur: float, mp3_path: Path, timeout_sec: int = 12) -> bool:
    cmd = ["ffmpeg", "-y", "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2"]
    hdrs = dict(headers or {})
    ua = hdrs.pop("User-Agent", None)
    if ua:
        cmd.extend(["-user_agent", ua])
    if hdrs:
        hdr_str = "".join(f"{k}: {v}\r\n" for k, v in hdrs.items())
        cmd.extend(["-headers", hdr_str])
    cmd.extend([
        "-ss", str(max(0.0, start)),
        "-t", str(max(1.0, dur)),
        "-i", audio_url,
        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k",
        str(mp3_path),
    ])
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout_sec, check=False)
    except Exception:
        return False
    return mp3_path.exists() and mp3_path.stat().st_size > 1024


def extract_clip_audio_slice(
    url: str,
    video_id: str,
    index: int,
    start: float,
    end: float,
    out_path: Path,
) -> Path:
    dur = max(1.0, end - start)
    mp3_path = out_path / f"{video_id}_audio_{index}_{int(start)}_{int(end)}.mp3"
    if mp3_path.exists() and mp3_path.stat().st_size > 1024:
        return mp3_path

    raw_clip = out_path / f"{video_id}_native_raw_{index}_{int(start)}_{int(end)}.mp4"
    if raw_clip.exists() and raw_clip.stat().st_size > 0:
        offset = 1.0 if start >= 1.0 else start
        subprocess.run(
            ["ffmpeg", "-y", "-ss", str(offset), "-t", str(dur), "-i", str(raw_clip), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(mp3_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return mp3_path

    try:
        info = run_yt_dlp(
            url,
            {"format": "bestaudio[ext=m4a]/bestaudio/best", "quiet": True, "no_warnings": True, "socket_timeout": 15},
            download=False,
        ) or {}
        audio_url = info.get("url")
        headers = dict(info.get("http_headers") or {})
        if audio_url and fetch_audio_window_ffmpeg(audio_url, headers, start, dur, mp3_path, timeout_sec=18):
            return mp3_path
    except Exception:
        pass

    tmp_m4a = out_path / f"{video_id}_slice_{index}_{int(start)}.m4a"
    try:
        run_yt_dlp(
            url,
            {
                "format": "bestaudio[ext=m4a]/bestaudio/best",
                "outtmpl": str(tmp_m4a),
                "download_ranges": download_range_func(None, [(max(0.0, start - 0.5), end + 0.5)]),
                "concurrent_fragment_downloads": 4,
                "quiet": True,
                "no_warnings": True,
                "socket_timeout": 15,
                "retries": 2,
            },
            download=True,
        )
        if tmp_m4a.exists() and tmp_m4a.stat().st_size > 0:
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(tmp_m4a), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(mp3_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=True,
            )
    finally:
        if tmp_m4a.exists():
            tmp_m4a.unlink(missing_ok=True)
    return mp3_path


def transcribe_mp3_file(
    mp3_path: Path,
    start: float,
    end: float,
    cache_json: Path,
    translate_to_english: bool = True,
    api_key: str = "",
) -> dict:
    if cache_json.is_file():
        return json.loads(cache_json.read_text(encoding="utf-8"))

    segments_out = []
    detected_lang = "auto"
    engine_used = "Whisper"

    try:
        model = get_whisper_model()
        task = "translate" if translate_to_english else "transcribe"
        raw_segs, info = model.transcribe(
            str(mp3_path),
            task=task,
            beam_size=1,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        detected_lang = getattr(info, "language", "auto")
        for seg in raw_segs:
            txt = seg.text.strip()
            if txt:
                segments_out.append({
                    "start": round(start + float(seg.start), 2),
                    "duration": round(max(0.25, float(seg.end - seg.start)), 2),
                    "text": txt,
                })
        engine_used = f"Whisper AI ({detected_lang} -> English)" if translate_to_english else f"Whisper AI ({detected_lang})"
    except Exception:
        key = (api_key or load_saved_api_key()).strip()
        if not key:
            raise RuntimeError("Install faster-whisper (python -m pip install faster-whisper) or enter a Gemini API key.")
        audio_b64 = base64.b64encode(mp3_path.read_bytes()).decode("ascii")
        dur = max(1.0, end - start)
        instruction = (
            f"Listen to this {dur:.1f}-second audio clip. Detect the spoken language, transcribe all speech, "
            f"and {'translate it accurately into natural English' if translate_to_english else 'keep the original language'}. "
            'Return ONLY valid JSON: {"language": "ur", "segments": [{"start_offset": 0.0, "end_offset": 3.5, "text": "..."}]}'
        )
        parsed, used_model = call_gemini(
            key,
            "gemini-3.8-flash",
            [
                {"inlineData": {"mimeType": "audio/mp3", "data": audio_b64}},
                {"text": instruction},
            ],
            low_res_video=False,
        )
        detected_lang = str(parsed.get("language", "auto"))
        for seg in parsed.get("segments") or []:
            s_off = max(0.0, float(seg.get("start_offset", 0)))
            e_off = min(dur, float(seg.get("end_offset", s_off + 2.0)))
            txt = str(seg.get("text", "")).strip()
            if txt:
                segments_out.append({
                    "start": round(start + s_off, 2),
                    "duration": round(max(0.25, e_off - s_off), 2),
                    "text": txt,
                })
        engine_used = f"Gemini Audio ({used_model}: {detected_lang} -> English)"

    full_text = " ".join(s["text"] for s in segments_out).strip()
    result = {
        "language": detected_lang,
        "engine": engine_used,
        "text": full_text,
        "segments": segments_out,
    }
    cache_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def transcribe_clip_audio(
    url: str,
    start: float,
    end: float,
    index: int = 1,
    translate_to_english: bool = True,
    api_key: str = "",
    output_dir: str = "output",
) -> dict:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed or not on PATH.")

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    video_id = extract_video_id(url)

    mode_tag = "en" if translate_to_english else "orig"
    cache_json = out_path / f"{video_id}_asr_{index}_{int(start)}_{int(end)}_{mode_tag}.json"
    if cache_json.is_file():
        return json.loads(cache_json.read_text(encoding="utf-8"))

    set_status(f"Extracting audio for Clip #{index} ({format_ts(start)} - {format_ts(end)})...")
    mp3_path = extract_clip_audio_slice(url, video_id, index, start, end, out_path)
    if not (mp3_path.exists() and mp3_path.stat().st_size > 1024):
        raise RuntimeError("Could not extract audio slice for this timestamp.")

    set_status(f"Whisper AI transcribing Clip #{index} to English...")
    return transcribe_mp3_file(mp3_path, start, end, cache_json, translate_to_english, api_key)


def sample_audio_segments_for_uncaptioned(
    url: str,
    duration: float,
    heatmap: list[dict],
    chapters: list[dict],
    clip_duration: int,
    num_clips: int,
    out_path: Path,
    api_key: str = "",
) -> list[dict]:
    """Fetches candidate 25s audio windows in parallel (with yt-dlp range fallback) so Gemini gets real speech."""
    total = max(60.0, float(duration or 3600.0))
    sample_count = max(num_clips * 2 + 2, 7)
    sample_dur = min(25.0, float(clip_duration))
    candidate_starts = []

    if heatmap:
        for h in sorted(heatmap, key=lambda x: float(x.get("value", 0)), reverse=True):
            s = max(0.0, float(h.get("start_time", 0)) - 3.0)
            if all(abs(s - existing) > clip_duration for existing in candidate_starts):
                candidate_starts.append(s)
            if len(candidate_starts) >= sample_count:
                break

    if len(candidate_starts) < sample_count and chapters:
        for ch in chapters:
            s = max(0.0, float(ch.get("start_time", 0)))
            if all(abs(s - existing) > clip_duration for existing in candidate_starts):
                candidate_starts.append(s)
            if len(candidate_starts) >= sample_count:
                break

    if len(candidate_starts) < sample_count:
        step = (total - 60.0) / (sample_count + 1)
        for i in range(sample_count):
            s = min(max(0.0, total - sample_dur), 30.0 + (i + 1) * step)
            if all(abs(s - existing) > clip_duration for existing in candidate_starts):
                candidate_starts.append(s)

    video_id = extract_video_id(url)
    windows = [(idx, s, min(total, s + sample_dur)) for idx, s in enumerate(sorted(candidate_starts)[:sample_count], start=1)]

    set_status("Resolving audio stream for multi-point hook scan...")
    audio_url = None
    headers = {}
    try:
        info = run_yt_dlp(
            url,
            {"format": "bestaudio[ext=m4a]/bestaudio/best", "quiet": True, "no_warnings": True, "socket_timeout": 15},
            download=False,
        ) or {}
        audio_url = info.get("url")
        headers = dict(info.get("http_headers") or {})
    except Exception:
        pass

    set_status(f"Fetching {len(windows)} audio windows in parallel...")

    def _dl_sample(item):
        idx, s, e = item
        mp3_p = out_path / f"{video_id}_scan6_{idx}_{int(s)}.mp3"
        if mp3_p.exists() and mp3_p.stat().st_size > 1024:
            return idx, s, e, mp3_p
        if audio_url and fetch_audio_window_ffmpeg(audio_url, headers, s, e - s, mp3_p, timeout_sec=14):
            return idx, s, e, mp3_p
        # Fallback to yt-dlp range download if direct FFmpeg stream seek was blocked
        try:
            extract_clip_audio_slice(url, video_id, 900 + idx, s, e, out_path)
            alt_p = out_path / f"{video_id}_audio_{900 + idx}_{int(s)}_{int(e)}.mp3"
            if alt_p.exists() and alt_p.stat().st_size > 1024:
                alt_p.replace(mp3_p)
        except Exception:
            pass
        return idx, s, e, mp3_p

    with ThreadPoolExecutor(max_workers=4) as pool:
        fetched = list(pool.map(_dl_sample, windows))

    collected = []
    deadline = time.monotonic() + 45.0
    for idx, s, e, mp3_p in fetched:
        if time.monotonic() > deadline:
            break
        if not (mp3_p.exists() and mp3_p.stat().st_size > 1024):
            continue
        cache_json = out_path / f"{video_id}_scan6_{idx}_{int(s)}_en.json"
        try:
            set_status(f"Transcribing audio window {idx}/{len(fetched)} ({format_ts(s)})...")
            asr = transcribe_mp3_file(mp3_p, s, e, cache_json, translate_to_english=True, api_key=api_key)
            collected.extend(asr.get("segments") or [])
        except Exception:
            continue

    return collected


def fallback_transcript_clips(
    segments: list[dict],
    heatmap: list[dict],
    clip_duration: int,
    num_clips: int,
) -> list[dict]:
    total_end = segments[-1]["start"] + segments[-1]["duration"]
    step = max(15.0, float(clip_duration) * 0.5)
    hook_words = (
        "why", "how", "what", "secret", "mistake", "never", "stop", "watch",
        "crazy", "insane", "wait", "bro", "literally", "actually", "truth", "best", "worst"
    )
    scored = []
    idx = 0
    t = 0.0
    while t < max(1.0, total_end - 10.0) and idx < len(segments):
        while idx < len(segments) and segments[idx]["start"] < t:
            idx += 1
        if idx >= len(segments):
            break
        s0 = segments[idx]["start"]
        e0 = min(total_end, s0 + float(clip_duration))
        chunk = []
        j = idx
        while j < len(segments) and segments[j]["start"] < e0:
            chunk.append(segments[j])
            j += 1
        words_list = [w for seg in chunk for w in seg["text"].split()]
        if chunk and (e0 - s0) >= 8.0 and len(words_list) >= 8:
            text = " ".join(words_list)
            lower = text.lower()
            hm = max(
                (
                    float(h.get("value", 0))
                    for h in heatmap
                    if float(h.get("end_time", 0)) >= s0 and float(h.get("start_time", 0)) <= e0
                ),
                default=0.0,
            )
            hooks = sum(1 for hw in hook_words if hw in lower)
            punct = text.count("?") * 3 + text.count("!") * 2
            wps = len(words_list) / max(1.0, e0 - s0)
            score = (hm * 120.0) + (wps * 6.0) + hooks * 2.5 + punct
            scored.append((score, s0, e0, text, hm, wps))
        t += step

    scored.sort(key=lambda x: x[0], reverse=True)
    chosen = []
    for item in scored:
        _, s0, e0, _, _, _ = item
        if all(e0 <= cs + 5.0 or s0 >= ce - 5.0 for _, cs, ce, _, _, _ in chosen):
            chosen.append(item)
        if len(chosen) >= num_clips:
            break

    results = []
    for rank, (sc, s0, e0, text, hm, wps) in enumerate(chosen, start=1):
        opener = " ".join(text.split()[:8]).strip(".,!?")
        replay_note = f"Backed by a {int(hm * 100)}% YouTube Most-Replayed audience spike and " if hm > 0.2 else "Driven by "
        results.append({
            "title": opener.upper() if opener else f"VIRAL MOMENT #{rank}",
            "start_seconds": s0,
            "end_seconds": e0,
            "viral_score": min(96, max(72, int(74 + min(22, sc / 5)))),
            "hook_type": "Replay & Banter Spike" if hm > 0.2 else "High-Tempo Spoken Hook",
            "why_viral": (
                f"{replay_note}rapid-fire delivery ({wps:.1f} words/sec) opening on: \"{opener}...\" "
                f"— high conversational energy keeps viewers locked in for the payoff."
            ),
            "recommended_style": "hormozi",
            "caption_text": text,
        })
    return results


def fallback_uncaptioned_clips(
    duration: float,
    heatmap: list[dict],
    chapters: list[dict],
    clip_duration: int,
    num_clips: int,
) -> tuple[list[dict], str]:
    total = int(duration or 0)
    if heatmap:
        scored = []
        step = 10 if total > 7200 else 5
        for s in range(0, max(1, total - clip_duration + 1), step):
            e = float(min(total, s + clip_duration))
            vals = [
                float(h.get("value", 0))
                for h in heatmap
                if float(h.get("end_time", 0)) >= s and float(h.get("start_time", 0)) <= e
            ]
            if vals:
                scored.append((max(vals) * 65 + (sum(vals) / len(vals)) * 35, float(s), e, max(vals)))
        scored.sort(reverse=True)
        chosen = []
        for item in scored:
            _, s, e, _ = item
            if all(e <= cs + 5 or s >= ce - 5 for _, cs, ce, _ in chosen):
                chosen.append(item)
            if len(chosen) >= num_clips:
                break
        if chosen:
            return (
                [
                    {
                        "title": f"REPLAY SPIKE #{i} • {int(pk * 100)}% PEAK",
                        "start_seconds": s,
                        "end_seconds": e,
                        "viral_score": min(99, max(70, int(sc))),
                        "hook_type": "Audience Replay Spike",
                        "why_viral": (
                            f"Viewers rewatched this {format_ts(s)}–{format_ts(e)} window {int(pk * 100)}% more than "
                            f"the rest of the stream, signaling a major reaction, clutch play, or comedic payoff."
                        ),
                        "recommended_style": "hormozi",
                        "caption_text": "",
                    }
                    for i, (sc, s, e, pk) in enumerate(chosen, start=1)
                ],
                "YouTube Most-Replayed Retention Graph",
            )

    if chapters:
        out = []
        for idx, ch in enumerate(chapters[:num_clips]):
            s = float(ch.get("start_time", 0))
            e = min(float(ch.get("end_time", s + clip_duration)), s + clip_duration, float(total or s + clip_duration))
            ch_title = ch.get("title") or f"Chapter #{idx + 1}"
            if e > s + 5:
                out.append({
                    "title": ch_title.upper()[:42],
                    "start_seconds": s,
                    "end_seconds": e,
                    "viral_score": max(68, 86 - idx * 4),
                    "hook_type": "Creator Chapter Highlight",
                    "why_viral": f"Marked by the creator as '{ch_title}' at {format_ts(s)} — structured segment openers hook viewers immediately.",
                    "recommended_style": "pill",
                    "caption_text": "",
                })
        if out:
            return out, "YouTube Stream Chapters"

    span = total if total > 0 else num_clips * clip_duration
    step = max(clip_duration, (span - 30) // max(1, num_clips))
    out = []
    for i in range(num_clips):
        s = float(min(max(0, span - clip_duration), 30 + i * step))
        e = float(min(span, s + clip_duration))
        out.append({
            "title": f"HIGHLIGHT #{i + 1} AT {format_ts(s)}",
            "start_seconds": s,
            "end_seconds": e,
            "viral_score": max(65, 80 - i * 5),
            "hook_type": "Timeline Checkpoint",
            "why_viral": f"Checkpoint at {format_ts(s)} — scrub +/-1s using the time buttons and click Auto-Caption to transcribe the exact joke or clutch moment.",
            "recommended_style": "hormozi",
            "caption_text": "",
        })
    return out, "Timeline Sampling (No Replay Graph Published)"


def analyze_with_gemini(
    url: str,
    api_key: str,
    model: str = "gemini-3.8-flash",
    num_clips: int = 3,
    clip_duration: int = 45,
    cache_dir: str = "output",
) -> dict:
    key = (api_key or load_saved_api_key()).strip()
    if not key:
        raise RuntimeError("Enter your Gemini API key from aistudio.google.com first.")
    save_api_key(key)

    out_path = Path(cache_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    set_status("Step 1/3: Fetching YouTube metadata & retention graph...")
    video_id = extract_video_id(url)
    info = run_yt_dlp(
        url,
        {"skip_download": True, "quiet": True, "no_warnings": True, "socket_timeout": 20},
        download=False,
    ) or {}

    video_title = info.get("title") or video_id
    video_desc = (info.get("description") or "")[:1500]
    duration = float(info.get("duration") or 0)
    heatmap = info.get("heatmap") or []
    chapters = info.get("chapters") or []

    set_status("Step 2/3: Checking YouTube subtitles...")
    segments, lang = fetch_transcript(url, video_id, info, out_path)
    source_tag = f"Transcript ({lang})"

    if not segments:
        segments = sample_audio_segments_for_uncaptioned(
            url, duration, heatmap, chapters, clip_duration, num_clips, out_path, api_key=key
        )
        source_tag = "Audio Scan (English)"

    if duration <= 0 and segments:
        duration = segments[-1]["start"] + segments[-1]["duration"]

    schema_instruction = f"""
You are an elite viral short-form video editor (TikTok, YouTube Shorts, Instagram Reels).
You MUST return EXACTLY {num_clips} distinct, non-overlapping viral clip moments (never fewer than {num_clips}), each around {clip_duration} seconds long (acceptable range: {max(15, clip_duration - 15)}s to {clip_duration + 15}s).
Rules:
1. Start each clip on a strong spoken hook, provocative question, bold claim, or high-energy reaction — never mid-sentence.
2. End each clip cleanly at a natural payoff or punchline.
3. Keep start_seconds and end_seconds strictly within 0 and {int(duration) if duration else 43200}.
4. "title" MUST be a punchy 4-7 word UPPERCASE on-screen hook headline (e.g., "HE ACTUALLY BET EVERYTHING ON THIS").
5. "why_viral" MUST specifically explain *why* this exact moment went/goes viral — reference the concrete joke, argument, plot twist, or reaction in the transcript/metadata AND the psychological trigger (e.g., Curiosity Gap, Instant Karma, Unfiltered Banter, High-Stakes Clutch). Never write generic filler.
6. Return ONLY valid JSON with this exact structure:
{{
  "clips": [
    {{
      "title": "PUNCHY 4-7 WORD HOOK HEADLINE",
      "start_seconds": 12.5,
      "end_seconds": 57.5,
      "viral_score": 92,
      "hook_type": "Curiosity Gap | Rage Payoff | Comedy Banter | Clutch Reaction",
      "why_viral": "Specific 2-sentence breakdown citing the exact moment, quote, and why viewers replay or share it.",
      "recommended_style": "hormozi | neon | pill | minimal",
      "caption_text": "Clean English transcript or punchy hook caption for this clip"
    }}
  ]
}}
"""

    top_peaks = sorted(heatmap, key=lambda h: float(h.get("value", 0)), reverse=True)[:10]
    peak_summary = ", ".join(
        f"{format_ts(p['start_time'])}-{format_ts(p['end_time'])} ({int(float(p['value']) * 100)}%)"
        for p in top_peaks
    ) or "None"

    chapter_summary = ", ".join(
        f"{format_ts(ch.get('start_time', 0))}: {ch.get('title', '')}"
        for ch in chapters[:20]
    ) or "None"

    if segments:
        set_status("Step 3/3: Gemini AI writing viral hook breakdowns...")
        transcript_blob = condense_long_transcript(segments, heatmap, clip_duration, max_chars=32000)

        prompt = (
            f"Video Title: {video_title}\n"
            f"Total Duration: {format_ts(duration)} ({int(duration)}s)\n"
            f"YouTube Most-Replayed Audience Spikes: {peak_summary}\n"
            f"Video Chapters: {chapter_summary}\n\n"
            f"{schema_instruction}\n\n"
            f"TIMESTAMPED TRANSCRIPT HIGHLIGHTS:\n{transcript_blob}"
        )
        try:
            parsed, used_model = call_gemini(key, model, [{"text": prompt}], low_res_video=False)
            mode = f"Gemini ({used_model}) + {source_tag}" + (" + Replay Heatmap" if heatmap else "")
        except Exception:
            parsed = {"clips": fallback_transcript_clips(segments, heatmap, clip_duration, num_clips)}
            mode = f"Local Hook Scorer + {source_tag}"
    else:
        # Even when no subtitles/speech exist, ask Gemini to analyze title, chapters, description & replay spikes
        set_status("Step 3/3: Gemini AI analyzing replay spikes & chapters...")
        meta_prompt = (
            f"Video Title: {video_title}\n"
            f"Total Duration: {format_ts(duration)} ({int(duration)}s)\n"
            f"YouTube Most-Replayed Audience Spikes: {peak_summary}\n"
            f"Video Chapters: {chapter_summary}\n"
            f"Description Excerpt: {video_desc}\n\n"
            f"{schema_instruction}"
        )
        try:
            parsed, used_model = call_gemini(key, model, [{"text": meta_prompt}], low_res_video=False)
            mode = f"Gemini ({used_model}) + Metadata & Replay Graph"
        except Exception as gem_err:
            fb_clips, mode = fallback_uncaptioned_clips(duration, heatmap, chapters, clip_duration, num_clips)
            mode = f"{mode} [Gemini Err: {str(gem_err)[:90]}]"
            parsed = {"clips": fb_clips}

    raw_clips = list(parsed.get("clips") or [])
    if len(raw_clips) < num_clips:
        extra = fallback_transcript_clips(segments, heatmap, clip_duration, num_clips * 2) if segments else []
        extra += fallback_uncaptioned_clips(duration, heatmap, chapters, clip_duration, num_clips * 2)[0]
        for cand in extra:
            if len(raw_clips) >= num_clips:
                break
            cs = float(cand.get("start_seconds", 0))
            ce = float(cand.get("end_seconds", cs + clip_duration))
            if all(ce <= float(x.get("start_seconds", 0)) + 5 or cs >= float(x.get("end_seconds", 0)) - 5 for x in raw_clips):
                raw_clips.append(cand)
    if not raw_clips:
        raise RuntimeError("No clip segments could be extracted for this video.")

    formatted = []
    for idx, c in enumerate(raw_clips[:num_clips], start=1):
        start_s = max(0.0, float(c.get("start_seconds", 0)))
        end_s = float(c.get("end_seconds", start_s + clip_duration))
        if duration > 0:
            end_s = min(duration, end_s)
        if end_s <= start_s + 5:
            end_s = start_s + min(clip_duration, 30)

        style_key = c.get("recommended_style", "hormozi")
        if style_key not in CAPTION_STYLES:
            style_key = "hormozi"

        cap_txt = clean_caption_text(c.get("caption_text") or "")
        if not cap_txt and segments:
            win = [s["text"] for s in segments if (s["start"] + s["duration"]) >= start_s and s["start"] <= end_s]
            cap_txt = clean_caption_text(" ".join(win))

        formatted.append({
            "index": idx,
            "title": str(c.get("title") or f"VIRAL CLIP #{idx}"),
            "start": round(start_s, 2),
            "end": round(end_s, 2),
            "start_fmt": format_ts(start_s),
            "end_fmt": format_ts(end_s),
            "score": int(c.get("viral_score", 85)),
            "hook_type": str(c.get("hook_type") or "Viral Hook"),
            "why_viral": str(c.get("why_viral") or ""),
            "recommended_style": style_key,
            "caption_text": cap_txt,
            "yt_link": f"https://youtu.be/{video_id}?t={int(start_s)}",
        })

    set_status("Idle")
    return {
        "video_id": video_id,
        "video_title": video_title,
        "duration_fmt": format_ts(duration),
        "analysis_mode": mode,
        "clips": formatted,
    }


def build_styled_ass(
    segments: list[dict],
    fallback_text: str,
    clip_start: float,
    clip_end: float,
    style_key: str,
    ass_path: Path,
    layout_mode: str = "split_bl",
    caption_size: int | None = None,
    hook_title: str = "",
    viral_polish: bool = True,
) -> None:
    cfg = CAPTION_STYLES.get(style_key, CAPTION_STYLES["hormozi"])
    subs = pysubs2.SSAFile()
    subs.info["PlayResX"] = "1080"
    subs.info["PlayResY"] = "1920"
    subs.info["WrapStyle"] = "2"
    subs.info["ScaledBorderAndShadow"] = "yes"

    is_split = layout_mode.startswith("split_")
    default_size = min(cfg["size"], 58) if is_split else cfg["size"]
    effective_size = max(28, min(130, int(caption_size))) if caption_size else default_size

    style = subs.styles["Default"]
    style.fontname = cfg["font"]
    style.fontsize = effective_size
    style.bold = cfg["bold"]
    style.primarycolor = pysubs2.Color(*cfg["primary"])
    style.outlinecolor = pysubs2.Color(*cfg["outline_color"])
    style.backcolor = pysubs2.Color(*cfg["back_color"])
    style.outline = min(cfg["outline"], 4) if cfg["border_style"] == 1 else cfg["outline"]
    style.shadow = cfg["shadow"]
    style.spacing = 0.8
    style.borderstyle = cfg["border_style"]
    style.alignment = 2
    style.marginl = 75
    style.marginr = 75
    style.marginv = 1255 if is_split else cfg["margin_v"]

    banner_style = style.copy()
    banner_style.fontname = "Arial Black"
    banner_style.fontsize = 36 if is_split else 42
    banner_style.bold = True
    banner_style.primarycolor = pysubs2.Color(255, 224, 102, 0)
    banner_style.outlinecolor = pysubs2.Color(10, 12, 18, 20)
    banner_style.backcolor = pysubs2.Color(10, 12, 18, 20)
    banner_style.outline = 14
    banner_style.shadow = 0
    banner_style.borderstyle = 3
    banner_style.alignment = 8
    banner_style.marginl = 80
    banner_style.marginr = 80
    banner_style.marginv = 58 if is_split else 115
    subs.styles["HookBanner"] = banner_style

    clip_dur = max(1.0, clip_end - clip_start)
    max_ms = int(clip_dur * 1000)

    clean_hook = clean_caption_text(hook_title)
    if False:
        banner_end = min(max_ms, 5000)
        anim_tag = r"{\fad(150,250)\fscx94\fscy94\t(0,110,\fscx100\fscy100)}"
        subs.events.append(
            pysubs2.SSAEvent(
                start=0,
                end=banner_end,
                style="HookBanner",
                text=f"{anim_tag}{clean_hook.upper()[:52]}",
            )
        )

    raw_segs = []
    for seg in segments:
        s0 = max(0.0, float(seg["start"]) - clip_start)
        s1 = min(clip_dur, (float(seg["start"]) + float(seg["duration"])) - clip_start)
        txt = clean_caption_text(seg.get("text", ""))
        if s1 > s0 + 0.05 and txt:
            raw_segs.append({"start": s0, "end": s1, "text": txt})

    raw_segs.sort(key=lambda x: x["start"])

    timed_segs = []
    for i, seg in enumerate(raw_segs):
        txt = seg["text"]
        if timed_segs:
            prev_words = timed_segs[-1]["text"].split()
            curr_words = txt.split()
            max_overlap = min(len(prev_words), len(curr_words), 5)
            for k in range(max_overlap, 1, -1):
                if [w.lower() for w in prev_words[-k:]] == [w.lower() for w in curr_words[:k]]:
                    txt = " ".join(curr_words[k:]).strip()
                    break
        if not txt:
            continue

        s0 = seg["start"]
        if timed_segs and s0 < timed_segs[-1]["end"]:
            timed_segs[-1]["end"] = s0

        s1 = seg["end"]
        if i + 1 < len(raw_segs) and raw_segs[i + 1]["start"] > s0:
            s1 = min(s1, raw_segs[i + 1]["start"])

        if s1 - s0 >= 0.18:
            timed_segs.append({"start": s0, "end": s1, "text": txt})

    timed_segs = [s for s in timed_segs if (s["end"] - s["start"]) >= 0.18]

    if not timed_segs:
        cleaned_fb = clean_caption_text(fallback_text)
        if cleaned_fb:
            timed_segs = [{"start": 0.0, "end": clip_dur, "text": cleaned_fb}]

    wpc = min(3, cfg["words_per_chunk"]) if cfg["border_style"] == 1 else min(4, cfg["words_per_chunk"])
    hl = cfg["highlight_bgr"]
    pop_prefix = r"{\fscx92\fscy92\t(0,65,\fscx103\fscy103)\t(65,120,\fscx100\fscy100)}" if viral_polish else ""

    cursor_ms = 0

    for seg in timed_segs:
        raw_words = seg["text"].split()
        if not raw_words:
            continue
        words = [w.upper() if cfg["uppercase"] else w for w in raw_words]
        chunks = [words[i:i + wpc] for i in range(0, len(words), wpc)]
        seg_start = max(seg["start"], cursor_ms / 1000.0)
        seg_end = seg["end"]
        if seg_end <= seg_start + 0.12:
            continue
        chunk_dur = (seg_end - seg_start) / len(chunks)

        for c_idx, chunk_words in enumerate(chunks):
            c_start = seg_start + c_idx * chunk_dur
            c_end = seg_start + (c_idx + 1) * chunk_dur

            if hl and len(chunk_words) > 1:
                word_dur = (c_end - c_start) / len(chunk_words)
                for w_idx in range(len(chunk_words)):
                    s_ms = max(cursor_ms, int(round((c_start + w_idx * word_dur) * 1000)))
                    e_ms = min(max_ms, int(round((c_start + (w_idx + 1) * word_dur) * 1000)))
                    if e_ms - s_ms < 70:
                        continue
                    styled_tokens = []
                    for k, tok in enumerate(chunk_words):
                        if k == w_idx:
                            styled_tokens.append(f"{{\\c{hl}\\fscx108\\fscy108}}{tok}{{\\r}}")
                        else:
                            styled_tokens.append(tok)
                    prefix = pop_prefix if w_idx == 0 else ""
                    subs.events.append(pysubs2.SSAEvent(start=s_ms, end=e_ms, text=prefix + " ".join(styled_tokens)))
                    cursor_ms = e_ms
            else:
                s_ms = max(cursor_ms, int(round(c_start * 1000)))
                e_ms = min(max_ms, int(round(c_end * 1000)))
                if e_ms - s_ms >= 80:
                    subs.events.append(pysubs2.SSAEvent(start=s_ms, end=e_ms, text=pop_prefix + " ".join(chunk_words)))
                    cursor_ms = e_ms

    subs.save(str(ass_path))


_ULTRA_ENCODER = None


def detect_ultra_video_encoder() -> list[str]:
    """Selects Ultra-HD high-bitrate hardware H.264 encoder or libx264 CRF 15."""
    global _ULTRA_ENCODER
    if _ULTRA_ENCODER is not None:
        return _ULTRA_ENCODER

    try:
        enc_list = subprocess.check_output(
            ["ffmpeg", "-hide_banner", "-encoders"],
            stderr=subprocess.DEVNULL,
            timeout=8,
        ).decode(errors="ignore")
    except Exception:
        enc_list = ""

    candidates = [
        ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p6", "-rc", "vbr", "-cq", "15", "-b:v", "14M", "-maxrate", "20M", "-bufsize", "28M"]),
        ("h264_qsv", ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "15"]),
        ("h264_amf", ["-c:v", "h264_amf", "-quality", "quality", "-rc", "cqp", "-qp_i", "15", "-qp_p", "15"]),
    ]

    for name, flags in candidates:
        if name in enc_list:
            test = subprocess.run(
                ["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1", *flags, "-f", "null", "-"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=8,
                check=False,
            )
            if test.returncode == 0:
                _ULTRA_ENCODER = flags
                return _ULTRA_ENCODER

    _ULTRA_ENCODER = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-threads", "0"]
    return _ULTRA_ENCODER


def probe_video_stream(path: Path) -> tuple[int, int, int]:
    """Returns (width, height, fps) of the local MP4 file."""
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,r_frame_rate",
                "-of", "csv=p=0", str(path),
            ],
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).decode().strip()
        parts = out.split(",")
        if len(parts) >= 3:
            w, h = int(parts[0]), int(parts[1])
            num, den = (parts[2].split("/") + ["1"])[:2]
            fps = int(round(float(num) / max(1.0, float(den))))
            return w, h, fps
    except Exception:
        pass
    return 0, 0, 30


def get_video_height(path: Path) -> int:
    return probe_video_stream(path)[1]


def compute_auto_game_box(cam_box: dict, is_wide: bool = False) -> dict:
    gw = 0.75 if is_wide else 0.4688
    cx = float(cam_box.get("x", 0.015))
    cw = float(cam_box.get("w", 0.28))
    cam_center = cx + (cw / 2.0)

    if cam_center < 0.45:
        gx = max(cx + cw + 0.01, 0.5 - (gw / 2.0))
    elif cam_center > 0.55:
        gx = min(cx - gw - 0.01, 0.5 - (gw / 2.0))
    else:
        gx = 0.5 - (gw / 2.0)

    gx = max(0.0, min(1.0 - gw, gx))
    return {"x": round(gx, 4), "y": 0.0, "w": gw, "h": 1.0}


def _ffmpeg_seek_from_info(info: dict, pad_start: float, slice_dur: float, section_file: Path) -> bool:
    """Seeks directly into resolved video+audio or muxed 1080p HLS URLs via FFmpeg."""
    req_fmts = info.get("requested_formats") or []
    if len(req_fmts) >= 2 and req_fmts[0].get("url") and req_fmts[1].get("url"):
        v_fmt, a_fmt = req_fmts[0], req_fmts[1]
        cmd = ["ffmpeg", "-y"]
        for fmt in (v_fmt, a_fmt):
            hdrs = dict(fmt.get("http_headers") or {})
            ua = hdrs.pop("User-Agent", None)
            cmd.extend(["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2"])
            if ua:
                cmd.extend(["-user_agent", ua])
            if hdrs:
                cmd.extend(["-headers", "".join(f"{k}: {v}\r\n" for k, v in hdrs.items())])
            cmd.extend(["-ss", f"{pad_start:.3f}", "-t", f"{slice_dur:.3f}", "-i", fmt["url"]])
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(section_file)])
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45, check=False)
        return section_file.exists() and section_file.stat().st_size > 10240

    single_url = info.get("url") or (req_fmts[0].get("url") if req_fmts else None)
    if single_url:
        hdrs = dict(info.get("http_headers") or {})
        if req_fmts:
            hdrs.update(req_fmts[0].get("http_headers") or {})
        cmd = ["ffmpeg", "-y", "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "2"]
        ua = hdrs.pop("User-Agent", None)
        if ua:
            cmd.extend(["-user_agent", ua])
        if hdrs:
            cmd.extend(["-headers", "".join(f"{k}: {v}\r\n" for k, v in hdrs.items())])
        cmd.extend(["-ss", f"{pad_start:.3f}", "-t", f"{slice_dur:.3f}", "-i", single_url, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(section_file)])
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45, check=False)
        return section_file.exists() and section_file.stat().st_size > 10240

    return False


def download_clip_section(url: str, video_id: str, index: int, start: float, end: float, out_path: Path) -> tuple[Path, bool, str]:
    """Downloads native 1080p/1440p/4K clip section (supports both DASH & muxed HLS livestream formats)."""
    native_format = "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
    format_sort = ["res", "fps", "vbr"]

    section_file = out_path / f"{video_id}_native_raw_{index}_{int(start)}_{int(end)}.mp4"
    if section_file.exists() and section_file.stat().st_size > 10240:
        w, h, fps = probe_video_stream(section_file)
        if h >= 720:
            return section_file, True, f"{w}x{h} @ {fps}fps"
        section_file.unlink(missing_ok=True)

    full_cache = out_path / f"{video_id}_native_source.mp4"
    if full_cache.exists() and full_cache.stat().st_size > 10240:
        w, h, fps = probe_video_stream(full_cache)
        if h >= 720:
            return full_cache, False, f"{w}x{h} @ {fps}fps"
        full_cache.unlink(missing_ok=True)

    pad_start = max(0.0, start - 1.0)
    pad_end = end + 1.0
    slice_dur = pad_end - pad_start
    last_err = ""

    # Stage 1: Direct FFmpeg HTTP Range Seek on resolved native 1080p stream URLs
    for label, auth_opts in _client_auth_candidates():
        section_file.unlink(missing_ok=True)
        set_status(f"Clip #{index}: Fast-seeking native 1080p slice via {label} ({format_ts(start)})...")
        info_opts = {
            **auth_opts,
            "format": native_format,
            "format_sort": format_sort,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 15,
        }
        try:
            with yt_dlp.YoutubeDL(info_opts) as ydl:
                info = ydl.extract_info(url, download=False) or {}
            if _ffmpeg_seek_from_info(info, pad_start, slice_dur, section_file):
                w, h, fps = probe_video_stream(section_file)
                if h >= 720:
                    return section_file, True, f"{w}x{h} @ {fps}fps"
        except Exception as exc:
            last_err = clean_error(exc)
        section_file.unlink(missing_ok=True)

    # Stage 2: Native yt-dlp range download
    for label, auth_opts in _client_auth_candidates():
        for leftover in out_path.glob(f"{section_file.stem}*"):
            leftover.unlink(missing_ok=True)

        set_status(f"Clip #{index}: Downloading 1080p slice via {label} ({format_ts(start)})...")
        range_opts = {
            **auth_opts,
            "format": native_format,
            "format_sort": format_sort,
            "merge_output_format": "mp4",
            "outtmpl": str(section_file),
            "download_ranges": download_range_func(None, [(pad_start, pad_end)]),
            "concurrent_fragment_downloads": 6,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 20,
            "retries": 3,
            "fragment_retries": 3,
        }
        try:
            with yt_dlp.YoutubeDL(range_opts) as ydl:
                ydl.extract_info(url, download=True)
            if section_file.exists() and section_file.stat().st_size > 10240:
                w, h, fps = probe_video_stream(section_file)
                if h >= 720:
                    return section_file, True, f"{w}x{h} @ {fps}fps"
        except Exception as exc:
            last_err = clean_error(exc)
            for leftover in out_path.glob(f"{section_file.stem}*"):
                leftover.unlink(missing_ok=True)

    # Stage 3: Full native Python yt-dlp download fallback with live % progress
    for label, auth_opts in _client_auth_candidates():
        for leftover in out_path.glob(f"{full_cache.stem}*"):
            leftover.unlink(missing_ok=True)

        def _prog(d, lbl=label):
            if d.get("status") == "downloading":
                pct = re.sub(r"(?:\x1b)?\[[0-9;]*m", "", str(d.get("_percent_str", ""))).strip()
                set_status(f"Clip #{index}: Downloading native 1080p stream via {lbl} {pct}...")

        full_opts = {
            **auth_opts,
            "format": native_format,
            "format_sort": format_sort,
            "merge_output_format": "mp4",
            "outtmpl": str(full_cache),
            "concurrent_fragment_downloads": 8,
            "progress_hooks": [_prog],
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 25,
            "retries": 4,
            "fragment_retries": 4,
        }
        try:
            with yt_dlp.YoutubeDL(full_opts) as ydl:
                ydl.extract_info(url, download=True)
            if full_cache.exists() and full_cache.stat().st_size > 10240:
                w, h, fps = probe_video_stream(full_cache)
                if h >= 720:
                    return full_cache, False, f"{w}x{h} @ {fps}fps"
        except Exception as exc:
            last_err = clean_error(exc)

    raise RuntimeError(
        f"{last_err} — If YouTube requires sign-in on this VOD, export cookies.txt via 'Get cookies.txt LOCALLY' into {PROJECT_DIR / 'cookies.txt'}."
    )


def render_viral_clip(
    url: str,
    start: float,
    end: float,
    index: int,
    style_key: str = "hormozi",
    layout_mode: str = "split_bl",
    cam_box: dict | None = None,
    game_box: dict | None = None,
    caption_text: str = "",
    caption_size: int | None = None,
    hook_title: str = "",
    viral_polish: bool = True,
    translate_english: bool = True,
    vertical: bool = True,
    burn_captions: bool = True,
    output_dir: str = "output",
) -> dict:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg is not installed or not on PATH. Run: winget install Gyan.FFmpeg")

    if layout_mode not in LAYOUT_MODES:
        layout_mode = "split_bl"

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    video_id = extract_video_id(url)

    media_path, is_trimmed_section, native_res_label = download_clip_section(url, video_id, index, start, end, out_path)
    dur = max(1.0, end - start)

    sz_tag = f"_sz{int(caption_size)}" if caption_size else ""
    ass_filename = f"clip_{index}_{layout_mode}_{style_key}{sz_tag}.ass"
    mp4_filename = f"viral_clip_{index}_{layout_mode}_{style_key}{sz_tag}.mp4"
    ass_path = out_path / ass_filename

    caption_text = clean_caption_text(caption_text)
    has_ass = False
    if burn_captions or (viral_polish and hook_title.strip()):
        window_segs = []
        if burn_captions:
            segments, _ = fetch_transcript(url, video_id, {}, out_path)
            window_segs = [s for s in segments if (s["start"] + s["duration"]) >= start and s["start"] <= end]

            if not window_segs:
                mp3_path = out_path / f"{video_id}_audio_{index}_{int(start)}_{int(end)}.mp3"
                if not (mp3_path.exists() and mp3_path.stat().st_size > 1024):
                    src_offset = (1.0 if start >= 1.0 else start) if is_trimmed_section else start
                    subprocess.run(
                        ["ffmpeg", "-y", "-ss", str(src_offset), "-t", str(dur), "-i", str(media_path), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(mp3_path)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                asr = transcribe_clip_audio(
                    url=url,
                    start=start,
                    end=end,
                    index=index,
                    translate_to_english=translate_english,
                    output_dir=str(out_path),
                )
                window_segs = asr.get("segments") or []
                if asr.get("text", "").strip():
                    caption_text = clean_caption_text(asr["text"])

        if window_segs or caption_text.strip() or (viral_polish and hook_title.strip()):
            build_styled_ass(
                window_segs,
                caption_text,
                start,
                end,
                style_key,
                ass_path,
                layout_mode=layout_mode,
                caption_size=caption_size,
                hook_title=hook_title,
                viral_polish=viral_polish,
            )
            has_ass = True

    enc_flags = detect_ultra_video_encoder()
    set_status(f"Clip #{index}: Rendering Native {native_res_label} -> 1080x1920 Ultra HD...")

    cmd = ["ffmpeg", "-y"]
    if is_trimmed_section:
        offset = 1.0 if start >= 1.0 else start
        cmd.extend(["-ss", str(offset), "-t", str(dur)])
    else:
        cmd.extend(["-ss", str(start), "-to", str(end)])

    cmd.extend(["-i", str(media_path.resolve())])

    grade_filter = ",eq=contrast=1.05:saturation=1.14:brightness=0.01" if viral_polish else ""
    divider_color = "0xF5C451@0.92" if viral_polish else "white@0.85"

    if vertical and layout_mode.startswith("split_"):
        if cam_box is None or game_box is None:
            auto_jpg = out_path / f"{video_id}_autodetect_{index}_{int(start)}.jpg"
            auto_jpg2 = out_path / f"{video_id}_autodetect2_{index}_{int(start)}.jpg"
            src_off = (1.0 if start >= 1.0 else start) if is_trimmed_section else start
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(src_off), "-i", str(media_path), "-frames:v", "1", "-q:v", "3", str(auto_jpg)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            subprocess.run(
                ["ffmpeg", "-y", "-ss", str(src_off + 1.5), "-i", str(media_path), "-frames:v", "1", "-q:v", "3", str(auto_jpg2)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if auto_jpg.exists() and auto_jpg.stat().st_size > 1024:
                f2 = auto_jpg2 if (auto_jpg2.exists() and auto_jpg2.stat().st_size > 1024) else None
                det = detect_webcam_and_gameplay(auto_jpg, f2, is_wide=(layout_mode == "split_wide"))
                if cam_box is None:
                    cam_box = det.get("cam_box")
                if game_box is None:
                    game_box = det.get("game_box")

        box = CAM_PRESETS.get(layout_mode, CAM_PRESETS["split_bl"]).copy()
        if isinstance(cam_box, dict):
            cw = max(0.06, min(1.0, float(cam_box.get("w", box["w"]))))
            ch = max(0.06, min(1.0, float(cam_box.get("h", box["h"]))))
            cx = max(0.0, min(1.0 - cw, float(cam_box.get("x", box["x"]))))
            cy = max(0.0, min(1.0 - ch, float(cam_box.get("y", box["y"]))))
            box = {"x": cx, "y": cy, "w": cw, "h": ch}

        is_wide = layout_mode == "split_wide"
        gbox = game_box if isinstance(game_box, dict) else compute_auto_game_box(box, is_wide=is_wide)
        gx = max(0.0, min(1.0, float(gbox.get("x", 0.26))))

        cam_crop = f"crop=iw*{box['w']:.4f}:ih*{box['h']:.4f}:iw*{box['x']:.4f}:ih*{box['y']:.4f}"

        if is_wide:
            chain = (
                f"[0:v]{cam_crop},scale=1080:624:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop=1080:624,cas=0.55{grade_filter},setsar=1[cam];"
                f"[0:v]crop=ih*1080/1296:ih:(iw-ih*1080/1296)/2:0,scale=1080:1296:flags=bilinear,"
                f"boxblur=24:4,eq=brightness=-0.12:saturation=0.90,setsar=1[gbg];"
                f"[0:v]crop=ih*4/3:ih:min(iw-ih*4/3\\,max(0\\,iw*{gx:.4f})):0,scale=1080:810:flags=lanczos,"
                f"unsharp=5:5:0.65:3:3:0.30{grade_filter},setsar=1[gfg];"
                f"[gbg][gfg]overlay=0:243[game];"
                f"[cam][game]vstack=inputs=2,drawbox=x=0:y=621:w=1080:h=6:color={divider_color}:t=fill"
            )
        else:
            chain = (
                f"[0:v]{cam_crop},scale=1080:624:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop=1080:624,cas=0.55{grade_filter},setsar=1[cam];"
                f"[0:v]crop=ih*1080/1296:ih:min(iw-ih*1080/1296\\,max(0\\,iw*{gx:.4f})):0,"
                f"scale=1080:1296:flags=lanczos,unsharp=5:5:0.65:3:3:0.30{grade_filter},setsar=1[game];"
                f"[cam][game]vstack=inputs=2,drawbox=x=0:y=621:w=1080:h=6:color={divider_color}:t=fill"
            )

        if has_ass:
            chain += f",ass={ass_filename}"
        chain += "[vout]"
        cmd.extend(["-filter_complex", chain, "-map", "[vout]", "-map", "0:a?"])
    else:
        filters = []
        if vertical:
            if isinstance(cam_box, dict) and "x" in cam_box:
                cx = max(0.0, min(1.0, float(cam_box["x"])))
                filters.append(f"crop=ih*9/16:ih:min(iw-ih*9/16\\,max(0\\,iw*{cx:.4f})):0,scale=1080:1920:flags=lanczos,unsharp=5:5:0.60:3:3:0.25{grade_filter},setsar=1")
            else:
                filters.append(f"crop=ih*9/16:ih,scale=1080:1920:flags=lanczos,unsharp=5:5:0.60:3:3:0.25{grade_filter},setsar=1")
        if has_ass:
            filters.append(f"ass={ass_filename}")
        if filters:
            cmd.extend(["-vf", ",".join(filters)])

    if viral_polish:
        cmd.extend(["-af", "dynaudnorm=f=150:g=15"])

    cmd.extend([
        *enc_flags,
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k",
        mp4_filename,
    ])
    subprocess.run(cmd, cwd=str(out_path), check=True)
    set_status("Idle")
    return {
        "file": mp4_filename,
        "url": f"/output/{mp4_filename}",
        "caption_text": caption_text,
        "native_res": native_res_label,
    }