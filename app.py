import html
import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from clipper import (
    CAPTION_STYLES,
    analyze_with_gemini,
    get_status,
    grab_preview_frame,
    load_saved_api_key,
    render_viral_clip,
    save_api_key,
    transcribe_clip_audio,
)

HOST = "127.0.0.1"
PORT = 8501
OUTPUT_DIR = Path("output").resolve()

HTML_PAGE = r"""<!doctype html>
<html lang="en" data-theme="gold">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Viral Clipper</title>
<style>
  :root, [data-theme="gold"] {
    --bg: #070709;
    --bg-grad: radial-gradient(circle at 15% 0%, rgba(212, 175, 55, 0.11), transparent 42%),
               radial-gradient(circle at 88% 12%, rgba(212, 175, 55, 0.06), transparent 38%);
    --surface: #101015;
    --surface-2: #17171f;
    --surface-3: #1f1f29;
    --text: #faf7f0;
    --muted: #9e988b;
    --accent: #d4af37;
    --accent-bright: #f4d061;
    --accent-soft: rgba(212, 175, 55, 0.14);
    --accent-ink: #070709;
    --border: rgba(212, 175, 55, 0.24);
    --border-subtle: rgba(255, 255, 255, 0.08);
    --shadow: 0 18px 45px rgba(0, 0, 0, 0.55);
    --success: #34d399;
    --danger: #f87171;
  }

  [data-theme="navy"] {
    --bg: #081222;
    --bg-grad: radial-gradient(circle at 12% 0%, rgba(243, 234, 211, 0.12), transparent 45%),
               radial-gradient(circle at 90% 10%, rgba(56, 189, 248, 0.08), transparent 40%);
    --surface: #0e1d36;
    --surface-2: #14284a;
    --surface-3: #1b345e;
    --text: #f7f2e6;
    --muted: #b4c2d6;
    --accent: #f3ead3;
    --accent-bright: #fffdf7;
    --accent-soft: rgba(243, 234, 211, 0.14);
    --accent-ink: #081222;
    --border: rgba(243, 234, 211, 0.28);
    --border-subtle: rgba(243, 234, 211, 0.1);
    --shadow: 0 18px 45px rgba(3, 9, 20, 0.65);
    --success: #4ade80;
    --danger: #fda4af;
  }

  *, *::before, *::after { box-sizing: border-box; }
  body {
    font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
    background-color: var(--bg);
    background-image: var(--bg-grad);
    color: var(--text);
    margin: 0;
    min-height: 100vh;
    transition: background-color 0.25s ease, color 0.25s ease;
  }

  .mono { font-family: "Cascadia Code", "JetBrains Mono", Consolas, monospace; }

  .navbar {
    position: sticky;
    top: 0;
    z-index: 40;
    backdrop-filter: blur(14px);
    background: rgba(10, 12, 18, 0.78);
    border-bottom: 1px solid var(--border);
  }
  .nav-inner {
    max-width: 1180px;
    margin: 0 auto;
    padding: 14px 24px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
    flex-wrap: wrap;
  }
  .brand { display: flex; align-items: center; gap: 12px; }
  .brand-mark {
    width: 40px;
    height: 40px;
    border-radius: 11px;
    background: linear-gradient(135deg, var(--accent), var(--accent-bright));
    color: var(--accent-ink);
    display: grid;
    place-items: center;
    box-shadow: 0 6px 20px var(--accent-soft);
    flex-shrink: 0;
  }
  .brand-title { font-size: 18px; font-weight: 800; letter-spacing: -0.3px; }
  .brand-sub { font-size: 12px; color: var(--muted); }
  .nav-right { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
  .gh-badge {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 7px 12px;
    border-radius: 999px;
    background: var(--surface-2);
    border: 1px solid var(--border);
    color: var(--accent-bright);
    text-decoration: none;
    font-size: 12px;
    font-weight: 700;
    transition: transform 0.15s, border-color 0.15s;
  }
  .gh-badge:hover { transform: translateY(-1px); border-color: var(--accent-bright); }

  .theme-switch {
    display: inline-flex;
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 3px;
    gap: 3px;
  }
  .theme-btn {
    border: none;
    background: transparent;
    color: var(--muted);
    padding: 6px 12px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    transition: 0.18s;
  }
  .theme-btn.active { background: var(--accent); color: var(--accent-ink); }
  .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }

  .container { max-width: 1180px; margin: 0 auto; padding: 28px 24px 64px; }
  .studio-grid {
    display: grid;
    grid-template-columns: 1.45fr 0.95fr;
    gap: 22px;
    align-items: start;
  }
  @media (max-width: 920px) { .studio-grid { grid-template-columns: 1fr; } }

  .panel {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 22px;
    box-shadow: var(--shadow);
  }
  .panel-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 18px;
    padding-bottom: 12px;
    border-bottom: 1px solid var(--border-subtle);
  }
  .panel-title {
    font-size: 14px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.8px;
    color: var(--accent-bright);
  }
  .status-pill {
    font-size: 11px;
    font-weight: 700;
    padding: 4px 10px;
    border-radius: 999px;
    background: var(--accent-soft);
    color: var(--accent-bright);
    border: 1px solid var(--border);
  }

  label {
    display: block;
    font-size: 11px;
    font-weight: 700;
    color: var(--muted);
    margin-bottom: 6px;
    text-transform: uppercase;
    letter-spacing: 0.6px;
  }
  .input-group { position: relative; }
  input[type="text"], input[type="password"], select, textarea {
    width: 100%;
    padding: 11px 13px;
    border-radius: 10px;
    border: 1px solid var(--border-subtle);
    background: var(--surface-2);
    color: var(--text);
    font-size: 14px;
    outline: none;
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  input:focus, select:focus, textarea:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-soft);
  }
  textarea { resize: vertical; min-height: 74px; line-height: 1.5; font-family: inherit; }

  .eye-btn {
    position: absolute;
    right: 8px;
    top: 50%;
    transform: translateY(-50%);
    background: var(--surface-3);
    border: 1px solid var(--border-subtle);
    color: var(--muted);
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 11px;
    cursor: pointer;
  }

  .row-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; margin-bottom: 14px; }
  @media (max-width: 600px) { .row-2 { grid-template-columns: 1fr; } }

  .seg-group {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 6px;
    background: var(--surface-2);
    padding: 4px;
    border-radius: 10px;
    border: 1px solid var(--border-subtle);
  }
  .seg-btn {
    border: none;
    background: transparent;
    color: var(--muted);
    padding: 7px 6px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    transition: 0.15s;
    white-space: nowrap;
  }
  .seg-btn.active { background: var(--accent); color: var(--accent-ink); }

  .toggles {
    display: flex;
    gap: 18px;
    flex-wrap: wrap;
    margin-top: 14px;
    padding: 12px 14px;
    border-radius: 10px;
    background: var(--surface-2);
    border: 1px solid var(--border-subtle);
  }
  .toggle-item {
    display: inline-flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    font-weight: 600;
    color: var(--text);
    cursor: pointer;
    text-transform: none;
    margin: 0;
  }
  .toggle-item input { accent-color: var(--accent); width: 16px; height: 16px; cursor: pointer; }

  .btn-cta {
    margin-top: 18px;
    width: 100%;
    padding: 14px 20px;
    border: none;
    border-radius: 11px;
    background: linear-gradient(135deg, var(--accent), var(--accent-bright));
    color: var(--accent-ink);
    font-size: 15px;
    font-weight: 800;
    letter-spacing: 0.2px;
    cursor: pointer;
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 9px;
    box-shadow: 0 10px 25px var(--accent-soft);
    transition: transform 0.15s, filter 0.15s;
  }
  .btn-cta:hover:not(:disabled) { transform: translateY(-1px); filter: brightness(1.05); }
  .btn-cta:disabled { opacity: 0.55; cursor: wait; }

  .progress-wrap {
    display: none;
    margin-top: 14px;
    padding: 12px 14px;
    border-radius: 10px;
    background: var(--surface-2);
    border: 1px solid var(--border);
  }
  .progress-track {
    height: 6px;
    border-radius: 999px;
    background: var(--surface-3);
    overflow: hidden;
    margin-bottom: 8px;
  }
  .progress-fill {
    height: 100%;
    width: 15%;
    background: linear-gradient(90deg, var(--accent), var(--accent-bright));
    transition: width 0.5s ease;
  }
  .progress-text { font-size: 12px; color: var(--accent-bright); font-weight: 600; }

  /* Interactive 9:16 Live Stage */
  .stage-wrap { display: flex; flex-direction: column; align-items: center; gap: 14px; }
  .phone-frame {
    width: 224px;
    height: 380px;
    border-radius: 22px;
    border: 2px solid var(--border);
    background: #0d1017;
    position: relative;
    overflow: hidden;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    box-shadow: 0 16px 36px rgba(0,0,0,0.6);
  }
  .zone-webcam {
    height: 32.5%;
    background: linear-gradient(135deg, #2d3548, #192030);
    border-bottom: 2px solid rgba(255,255,255,0.85);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    font-size: 11px;
    font-weight: 700;
    color: rgba(255,255,255,0.85);
    transition: 0.2s;
  }
  .zone-gameplay {
    flex: 1;
    background: radial-gradient(circle at 50% 45%, #232c40 0%, #090c12 85%);
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: flex-end;
    padding-bottom: 16px;
    font-size: 11px;
    font-weight: 700;
    color: rgba(255,255,255,0.5);
  }
  .phone-frame.mode-center .zone-webcam { display: none; }
  .phone-frame.mode-center .zone-gameplay {
    height: 100%;
    background: radial-gradient(circle at 50% 32%, #2b354a 0%, #0d1017 75%);
  }
  .phone-top {
    position: absolute;
    top: 10px;
    left: 10px;
    right: 10px;
    display: flex;
    justify-content: space-between;
    font-size: 10px;
    font-weight: 700;
    color: rgba(255,255,255,0.8);
    z-index: 5;
  }
  .phone-badge {
    background: rgba(0,0,0,0.6);
    border: 1px solid rgba(255,255,255,0.18);
    padding: 3px 7px;
    border-radius: 999px;
  }
  .caption-stage {
    position: absolute;
    left: 8px;
    right: 8px;
    top: 32.5%;
    transform: translateY(-50%);
    text-align: center;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 4px;
    z-index: 6;
    transition: top 0.2s, bottom 0.2s, transform 0.2s;
  }
  .phone-frame.mode-center .caption-stage {
    top: auto;
    bottom: 36px;
    transform: none;
  }

  .st-hormozi {
    font-family: "Arial Black", Impact, sans-serif;
    font-weight: 900;
    font-size: 16px;
    line-height: 1.2;
    color: #ffffff;
    text-transform: uppercase;
    text-shadow: 0 3px 0 #000, -1.5px -1.5px 0 #000, 1.5px -1.5px 0 #000, -1.5px 1.5px 0 #000, 1.5px 1.5px 0 #000;
  }
  .st-hormozi .hl { color: #facc15; transform: scale(1.08); display: inline-block; }

  .st-neon {
    font-family: "Arial Black", sans-serif;
    font-weight: 900;
    font-size: 15px;
    line-height: 1.2;
    color: #22d3ee;
    text-transform: uppercase;
    text-shadow: 0 0 10px rgba(34,211,238,0.75), 0 2px 2px #000;
  }
  .st-neon .hl { color: #f472b6; text-shadow: 0 0 12px rgba(244,114,182,0.85); }

  .st-pill {
    background: rgba(15, 23, 42, 0.94);
    border: 1px solid rgba(255,255,255,0.2);
    color: #ffffff;
    padding: 6px 11px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 700;
    line-height: 1.3;
  }
  .st-pill .hl { color: #4ade80; }

  .st-minimal {
    color: #f8fafc;
    font-size: 13px;
    font-weight: 600;
    line-height: 1.35;
    text-shadow: 0 2px 6px rgba(0,0,0,0.95);
  }

  .style-pills { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; width: 100%; }
  .style-opt {
    padding: 9px 10px;
    border-radius: 9px;
    border: 1px solid var(--border-subtle);
    background: var(--surface-2);
    color: var(--text);
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    text-align: left;
    transition: 0.15s;
  }
  .style-opt.active {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent-bright);
  }
  .sim-row { display: flex; gap: 8px; width: 100%; }
  .btn-ghost {
    background: var(--surface-2);
    border: 1px solid var(--border);
    color: var(--accent-bright);
    padding: 8px 12px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
    white-space: nowrap;
  }

  /* Results Section */
  .results-bar {
    margin-top: 28px;
    margin-bottom: 16px;
    padding: 14px 18px;
    border-radius: 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
  }
  .meta-chips { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .chip {
    background: var(--surface-2);
    border: 1px solid var(--border-subtle);
    padding: 5px 11px;
    border-radius: 999px;
    font-size: 12px;
  }
  .chip strong { color: var(--accent-bright); }

  .clip-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 20px;
    margin-bottom: 18px;
    box-shadow: var(--shadow);
    transition: border-color 0.2s;
  }
  .clip-card:hover { border-color: var(--accent); }
  .clip-top { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }
  .badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .score-badge {
    background: var(--accent);
    color: var(--accent-ink);
    padding: 4px 11px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 800;
  }
  .type-badge {
    background: var(--surface-2);
    border: 1px solid var(--border);
    color: var(--accent-bright);
    padding: 4px 10px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 700;
  }
  .dur-badge {
    background: var(--surface-3);
    color: var(--muted);
    padding: 4px 10px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 600;
  }
  .clip-title { margin: 12px 0 6px; font-size: 18px; font-weight: 800; }
  .why-box {
    font-size: 13px;
    color: var(--success);
    background: rgba(52, 211, 153, 0.08);
    border-left: 3px solid var(--success);
    padding: 8px 12px;
    border-radius: 0 8px 8px 0;
    margin-bottom: 14px;
  }

  .controls-grid-5 {
    display: grid;
    grid-template-columns: 1fr 1fr 1.25fr 1.1fr 0.85fr;
    gap: 11px;
    margin-bottom: 12px;
  }
  @media (max-width: 960px) { .controls-grid-5 { grid-template-columns: 1fr 1fr; } }
  @media (max-width: 560px) { .controls-grid-5 { grid-template-columns: 1fr; } }

  .size-box {
    width: 100%;
    padding: 10px 12px;
    border-radius: 10px;
    background: var(--surface-2);
    border: 1px solid var(--border-subtle);
  }
  .size-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 8px;
    font-size: 11px;
    font-weight: 700;
    color: var(--muted);
  }
  input[type="range"] {
    width: 100%;
    accent-color: var(--accent);
    cursor: pointer;
    margin: 4px 0 8px;
  }
  .size-presets {
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 6px;
  }

  .nudge-box { display: flex; gap: 5px; align-items: center; }
  .nudge-btn {
    background: var(--surface-3);
    border: 1px solid var(--border-subtle);
    color: var(--text);
    padding: 10px 9px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 700;
    cursor: pointer;
  }
  .nudge-btn:hover { border-color: var(--accent); color: var(--accent-bright); }

  /* Interactive Visual Cam Box Cropper */
  .cam-editor {
    display: none;
    margin: 12px 0 14px;
    padding: 14px;
    border-radius: 12px;
    background: var(--surface-2);
    border: 1px solid var(--border);
  }
  .cam-editor-top {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 10px;
  }
  .cam-canvas {
    position: relative;
    width: 100%;
    max-width: 560px;
    aspect-ratio: 16 / 9;
    border-radius: 10px;
    overflow: hidden;
    border: 1px solid var(--border);
    background:
      linear-gradient(to right, rgba(255,255,255,0.06) 1px, transparent 1px) 0 0 / 10% 10%,
      linear-gradient(to bottom, rgba(255,255,255,0.06) 1px, transparent 1px) 0 0 / 10% 10%,
      #090c12;
    user-select: none;
    touch-action: none;
  }
  .cam-canvas img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
    pointer-events: none;
  }
  .cam-selector {
    position: absolute;
    border: 2.5px solid var(--accent-bright);
    background: rgba(212, 175, 55, 0.22);
    box-shadow: 0 0 0 9999px rgba(0, 0, 0, 0.52);
    cursor: move;
    z-index: 5;
  }
  .cam-tag {
    position: absolute;
    top: 4px;
    left: 4px;
    background: var(--accent);
    color: var(--accent-ink);
    font-size: 10px;
    font-weight: 800;
    padding: 2px 6px;
    border-radius: 4px;
    pointer-events: none;
  }
  .cam-handle {
    position: absolute;
    right: -7px;
    bottom: -7px;
    width: 16px;
    height: 16px;
    border-radius: 4px;
    background: var(--accent-bright);
    border: 2px solid #000;
    cursor: nwse-resize;
  }

  .card-actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 14px; align-items: center; }
  .btn-render {
    background: linear-gradient(135deg, var(--accent), var(--accent-bright));
    color: var(--accent-ink);
    border: none;
    padding: 10px 16px;
    border-radius: 9px;
    font-size: 13px;
    font-weight: 800;
    cursor: pointer;
  }
  .btn-render:disabled { opacity: 0.55; cursor: wait; }
  .btn-secondary {
    background: var(--surface-2);
    color: var(--text);
    text-decoration: none;
    border: 1px solid var(--border);
    padding: 9px 14px;
    border-radius: 9px;
    font-size: 13px;
    font-weight: 700;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  .btn-secondary:hover:not(:disabled) { border-color: var(--accent-bright); color: var(--accent-bright); }
  .btn-secondary:disabled { opacity: 0.55; cursor: wait; }

  .video-output {
    margin-top: 16px;
    padding-top: 16px;
    border-top: 1px solid var(--border-subtle);
    display: flex;
    gap: 18px;
    align-items: flex-start;
    flex-wrap: wrap;
  }
  video {
    width: 260px;
    border-radius: 12px;
    background: #000;
    border: 2px solid var(--accent);
    box-shadow: 0 12px 30px rgba(0,0,0,0.55);
  }

  .footer {
    max-width: 1180px;
    margin: 40px auto 0;
    padding: 18px 24px;
    border-top: 1px solid var(--border-subtle);
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
    font-size: 12px;
    color: var(--muted);
  }
  .footer a { color: var(--accent-bright); text-decoration: none; font-weight: 700; }

  .toast {
    position: fixed;
    bottom: 22px;
    right: 22px;
    background: var(--surface-2);
    color: var(--text);
    border: 1px solid var(--accent);
    padding: 11px 16px;
    border-radius: 10px;
    font-size: 13px;
    font-weight: 600;
    box-shadow: var(--shadow);
    opacity: 0;
    transform: translateY(10px);
    pointer-events: none;
    transition: 0.22s ease;
    z-index: 99;
  }
  .toast.show { opacity: 1; transform: translateY(0); }

  .game-selector {
    position: absolute;
    border: 2px dashed #38bdf8;
    background: rgba(56, 189, 248, 0.12);
    border-radius: 6px;
    cursor: ew-resize;
    z-index: 4;
    box-sizing: border-box;
  }
  .game-tag {
    position: absolute;
    bottom: 6px;
    right: 6px;
    background: #38bdf8;
    color: #06121e;
    font-size: 9px;
    font-weight: 800;
    padding: 2px 6px;
    border-radius: 4px;
    letter-spacing: 0.4px;
    pointer-events: none;
  }
</style>
</head>
<body>

<nav class="navbar">
  <div class="nav-inner">
    <div class="brand">
      <div class="brand-mark" aria-hidden="true">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
          <rect x="5" y="2.5" width="14" height="19" rx="3.2" stroke="currentColor" stroke-width="2.2"/>
          <path d="M10.3 8.8L15.2 12L10.3 15.2V8.8Z" fill="currentColor"/>
          <path d="M19.5 4.2L20.2 5.8L21.8 6.5L20.2 7.2L19.5 8.8L18.8 7.2L17.2 6.5L18.8 5.8L19.5 4.2Z" fill="currentColor"/>
        </svg>
      </div>
      <div>
        <div class="brand-title">Viral Clipper</div>
        <div class="brand-sub">made for fun and crafted with love</div>
      </div>
    </div>

    <div class="nav-right">
      <a class="gh-badge" href="https://github.com/Misbah-Code-Dev" target="_blank" rel="noopener">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
          <path d="M12 0C5.37 0 0 5.37 0 12c0 5.31 3.435 9.795 8.205 11.385.6.105.825-.255.825-.57 0-.285-.015-1.23-.015-2.235-3.015.555-3.795-.735-4.035-1.41-.135-.345-.72-1.41-1.23-1.695-.42-.225-1.02-.78-.015-.795.945-.015 1.62.87 1.845 1.23 1.08 1.815 2.805 1.305 3.495.99.105-.78.42-1.305.765-1.605-2.67-.3-5.46-1.335-5.46-5.925 0-1.305.465-2.385 1.23-3.225-.12-.3-.54-1.53.12-3.18 0 0 1.005-.315 3.3 1.23.96-.27 1.98-.405 3-.405s2.04.135 3 .405c2.295-1.56 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18.765.84 1.23 1.905 1.23 3.225 0 4.605-2.805 5.625-5.475 5.925.435.375.81 1.095.81 2.22 0 1.605-.015 2.895-.015 3.3 0 .315.225.69.825.57A12.02 12.02 0 0 0 24 12c0-6.63-5.37-12-12-12z"/>
        </svg>
        <span>Misbah-Code-Dev</span>
      </a>

      <div class="theme-switch" role="group" aria-label="Theme Switcher">
        <button type="button" class="theme-btn" id="th-gold" onclick="setTheme('gold')">
          <span class="dot" style="background:#d4af37;"></span>Black &amp; Gold
        </button>
        <button type="button" class="theme-btn" id="th-navy" onclick="setTheme('navy')">
          <span class="dot" style="background:#f3ead3;border:1px solid #081222;"></span>Navy &amp; Cream
        </button>
      </div>
    </div>
  </div>
</nav>

<main class="container">
  <div class="studio-grid">
    <!-- Left Column: Gemini & Video Configuration -->
    <section class="panel">
      <div class="panel-header">
        <span class="panel-title">1. Video &amp; Gemini Director</span>
        <span id="key-status" class="status-pill">API Ready</span>
      </div>

      <div class="row-2">
        <div>
          <label for="api_key">Gemini API Key</label>
          <div class="input-group">
            <input id="api_key" type="password" placeholder="AIzaSy..." value="__SAVED_KEY__" oninput="updateKeyBadge()">
            <button type="button" class="eye-btn" onclick="toggleKeyVisibility()">Show</button>
          </div>
        </div>
        <div>
          <label for="model">Reasoning Model</label>
          <select id="model">
            <option value="gemini-3.8-flash" selected>gemini-3.8-flash</option>
            <option value="gemini-3.8-pro">gemini-3.8-pro</option>
          </select>
        </div>
      </div>

      <div class="row-2">
        <div>
          <label for="url">YouTube Video URL</label>
          <div style="display:flex;gap:8px;">
            <input id="url" type="text" placeholder="https://www.youtube.com/watch?v=... or https://youtu.be/...">
            <button type="button" class="btn-ghost" onclick="pasteUrl()">Paste</button>
          </div>
        </div>
        <div>
          <label for="layout_mode">Default Frame &amp; Webcam Layout</label>
          <select id="layout_mode" onchange="setLayoutMode(this.value)">
            <option value="split_bl" selected>Streamer Split — Webcam Bottom-Left (Auto-Detect)</option>
            <option value="split_br">Streamer Split — Webcam Bottom-Right</option>
            <option value="split_tl">Streamer Split — Webcam Top-Left</option>
            <option value="split_tr">Streamer Split — Webcam Top-Right</option>
            <option value="split_wide">Streamer Split — Wide Gameplay (Full HUD)</option>
            <option value="center">9:16 Center Crop</option>
          </select>
        </div>
      </div>

      <div class="row-2" style="margin-bottom:0;">
        <div>
          <label>Clips to Extract</label>
          <div class="seg-group" id="clips-seg">
            <button type="button" class="seg-btn" data-val="2" onclick="pickSeg('clips', 2)">2 Clips</button>
            <button type="button" class="seg-btn active" data-val="3" onclick="pickSeg('clips', 3)">3 Clips</button>
            <button type="button" class="seg-btn" data-val="5" onclick="pickSeg('clips', 5)">5 Clips</button>
          </div>
        </div>
        <div>
          <label>Target Clip Duration</label>
          <div class="seg-group" id="dur-seg">
            <button type="button" class="seg-btn" data-val="30" onclick="pickSeg('dur', 30)">30 sec</button>
            <button type="button" class="seg-btn active" data-val="45" onclick="pickSeg('dur', 45)">45 sec</button>
            <button type="button" class="seg-btn" data-val="60" onclick="pickSeg('dur', 60)">60 sec</button>
          </div>
        </div>
      </div>

      <div class="toggles">
        <label class="toggle-item">
          <input id="vertical" type="checkbox" checked> HD 1080&times;1920 Vertical Export
        </label>
        <label class="toggle-item">
          <input id="burn_captions" type="checkbox" checked> Burn Animated Captions
        </label>
        <label class="toggle-item">
          <input id="viral_polish" type="checkbox" checked> Viral Polish
        </label>
      </div>

      <button id="analyze-btn" class="btn-cta" onclick="analyze()">
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
        Analyze Video &amp; Extract Viral Hooks
      </button>

      <div id="progress-wrap" class="progress-wrap">
        <div class="progress-track"><div id="progress-fill" class="progress-fill"></div></div>
        <div id="progress-text" class="progress-text">Connecting to YouTube &amp; Gemini...</div>
      </div>
      <div id="error-box" style="margin-top:12px;font-size:13px;color:var(--danger);font-weight:600;"></div>
    </section>

    <!-- Right Column: Interactive 9:16 Live Stage -->
    <aside class="panel">
      <div class="panel-header">
        <span class="panel-title">2. Live Layout &amp; Caption Stage</span>
        <span id="stage-badge" class="status-pill">Split 33 / 67</span>
      </div>

      <div class="stage-wrap">
        <div id="phone-frame" class="phone-frame">
          <div class="phone-top mono">
            <span class="phone-badge">1080&times;1920 HQ</span>
            <span class="phone-badge">CRF 15</span>
          </div>
          <div id="zone-webcam" class="zone-webcam">
            <div>STREAMER WEBCAM</div>
            <div id="cam-corner-label" style="font-size:9px;opacity:0.75;margin-top:2px;">Auto-Detected or Corner</div>
          </div>
          <div class="caption-stage">
            <div id="live-caption" class="st-hormozi">STOP MAKING <span class="hl">THIS</span> MISTAKE</div>
          </div>
          <div class="zone-gameplay">
            <span id="gameplay-label">GAMEPLAY FEED (67%)</span>
          </div>
        </div>

        <div class="style-pills">
          <button type="button" class="style-opt active" data-style="hormozi" onclick="selectStyle('hormozi')">Viral Pop</button>
          <button type="button" class="style-opt" data-style="neon" onclick="selectStyle('neon')">Cyber Neon</button>
          <button type="button" class="style-opt" data-style="pill" onclick="selectStyle('pill')">Editorial Box</button>
          <button type="button" class="style-opt" data-style="minimal" onclick="selectStyle('minimal')">Cinema Minimal</button>
        </div>

        <div class="size-box">
          <div class="size-head">
            <span>CAPTION SIZE</span>
            <span id="stage-size-val" class="mono" style="color:var(--accent-bright);">64 px</span>
          </div>
          <input id="stage-size-slider" type="range" min="36" max="110" step="2" value="64" oninput="setCaptionSize(this.value)">
          <div class="size-presets">
            <button type="button" class="nudge-btn mono" onclick="setCaptionSize(48)">S &bull; 48</button>
            <button type="button" class="nudge-btn mono" onclick="setCaptionSize(64)">M &bull; 64</button>
            <button type="button" class="nudge-btn mono" onclick="setCaptionSize(82)">L &bull; 82</button>
            <button type="button" class="nudge-btn mono" onclick="setCaptionSize(98)">XL &bull; 98</button>
          </div>
        </div>

        <div class="sim-row">
          <input id="sim-input" type="text" value="Stop making this mistake" placeholder="Type sample caption..." oninput="renderStage()">
          <button type="button" class="btn-ghost" onclick="simulatePop()">Animate</button>
        </div>
      </div>
    </aside>
  </div>

  <!-- Analyzed Results Header & Cards -->
  <div id="results-header" style="display:none;" class="results-bar">
    <div id="meta-chips" class="meta-chips"></div>
    <div style="display:flex;gap:8px;align-items:center;">
      <span style="font-size:12px;color:var(--muted);font-weight:700;">SORT:</span>
      <button type="button" class="btn-ghost" onclick="sortCards('score')">Highest Viral Score</button>
      <button type="button" class="btn-ghost" onclick="sortCards('time')">Timeline Order</button>
    </div>
  </div>

  <div id="results"></div>
</main>

<footer class="footer">
  <div>Open-Viral-Clipper Studio &bull; Local FFmpeg HQ + Gemini API Pipeline</div>
  <div>Crafted by <a class="mono" href="https://github.com/Misbah-Code-Dev" target="_blank" rel="noopener">@Misbah-Code-Dev</a></div>
</footer>

<div id="toast" class="toast"></div>

<script>
const CAM_PRESETS = {
  split_bl:   { x: 0.015, y: 0.69, w: 0.28, h: 0.29 },
  split_br:   { x: 0.705, y: 0.69, w: 0.28, h: 0.29 },
  split_tl:   { x: 0.015, y: 0.02, w: 0.28, h: 0.29 },
  split_tr:   { x: 0.705, y: 0.02, w: 0.28, h: 0.29 },
  split_wide: { x: 0.015, y: 0.69, w: 0.28, h: 0.29 },
  center:     { x: 0.3418, y: 0.0, w: 0.3164, h: 1.0 }
};

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

let state = {
  theme: localStorage.getItem("ovc_theme") || "gold",
  style: "hormozi",
  captionSize: 64,
  layout: "split_bl",
  numClips: 3,
  duration: 45,
  currentUrl: "",
  videoId: "",
  clips: [],
  camBoxes: {},
  gameBoxes: {},
  manualCamBox: {},
  manualGameBox: {},
  simTimer: null
};

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.remove("show"), 2600);
}

function setTheme(theme) {
  state.theme = theme;
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("ovc_theme", theme);
  document.getElementById("th-gold").classList.toggle("active", theme === "gold");
  document.getElementById("th-navy").classList.toggle("active", theme === "navy");
}
setTheme(state.theme);

function setLayoutMode(mode) {
  state.layout = mode;
  const frame = document.getElementById("phone-frame");
  const badge = document.getElementById("stage-badge");
  const cornerLabel = document.getElementById("cam-corner-label");
  const gameLabel = document.getElementById("gameplay-label");

  const labels = {
    split_bl: "Auto-Detected or Bottom-Left",
    split_br: "Cropped from Bottom-Right",
    split_tl: "Cropped from Top-Left",
    split_tr: "Cropped from Top-Right",
    split_wide: "Wide 4:3 HUD Gameplay",
  };

  if (mode === "center") {
    frame.classList.add("mode-center");
    badge.textContent = "9:16 Center";
    gameLabel.textContent = "FULL-SCREEN 9:16 CROP";
  } else {
    frame.classList.remove("mode-center");
    badge.textContent = mode === "split_wide" ? "Split Wide HUD" : "Split 33 / 67";
    cornerLabel.textContent = labels[mode] || "Webcam Top";
    gameLabel.textContent = mode === "split_wide" ? "WIDE GAMEPLAY (FULL HUD)" : "GAMEPLAY FEED (67%)";
  }

  document.querySelectorAll("select[id^='layout-']").forEach(sel => {
    const idx = Number(sel.id.split("-")[1]);
    sel.value = mode;
    if (CAM_PRESETS[mode]) {
      state.camBoxes[idx] = { ...CAM_PRESETS[mode] };
      state.manualCamBox[idx] = mode !== "split_bl";
      state.manualGameBox[idx] = false;
      syncCamSelectorUI(idx);
    }
  });
}

function updateKeyBadge() {
  const inp = document.getElementById("api_key");
  const val = inp.value.trim();
  const pill = document.getElementById("key-status");
  pill.textContent = val ? "Key Loaded" : "Key Required";
  if (val) {
    localStorage.setItem("ovc_gemini_key", val);
    clearTimeout(inp._saveT);
    inp._saveT = setTimeout(() => {
      fetch("/api/save-key", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: val })
      }).catch(() => {});
    }, 400);
  }
}

(function initKey() {
  const inp = document.getElementById("api_key");
  const savedLocal = localStorage.getItem("ovc_gemini_key") || "";
  if (!inp.value.trim() && savedLocal) {
    inp.value = savedLocal;
  }
  updateKeyBadge();
})();

function toggleKeyVisibility() {
  const inp = document.getElementById("api_key");
  const btn = inp.nextElementSibling;
  const hidden = inp.type === "password";
  inp.type = hidden ? "text" : "password";
  btn.textContent = hidden ? "Hide" : "Show";
}

async function pasteUrl() {
  try {
    const txt = await navigator.clipboard.readText();
    if (txt) {
      document.getElementById("url").value = txt.trim();
      toast("Pasted URL from clipboard");
    }
  } catch {
    toast("Press Ctrl+V inside the URL box");
  }
}

function pickSeg(type, val) {
  if (type === "clips") {
    state.numClips = val;
    document.querySelectorAll("#clips-seg .seg-btn").forEach(b => b.classList.toggle("active", Number(b.dataset.val) === val));
  } else {
    state.duration = val;
    document.querySelectorAll("#dur-seg .seg-btn").forEach(b => b.classList.toggle("active", Number(b.dataset.val) === val));
  }
}

function selectStyle(styleKey) {
  state.style = styleKey;
  document.querySelectorAll(".style-opt").forEach(b => b.classList.toggle("active", b.dataset.style === styleKey));
  document.querySelectorAll("select[id^='style-']").forEach(sel => sel.value = styleKey);
  renderStage();
}

function setCaptionSize(val) {
  const clean = Math.max(28, Math.min(140, parseInt(val, 10) || 64));
  state.captionSize = clean;
  const slider = document.getElementById("stage-size-slider");
  const label = document.getElementById("stage-size-val");
  if (slider) slider.value = clean;
  if (label) label.textContent = `${clean} px`;
  document.querySelectorAll("input[id^='size-']").forEach(inp => inp.value = clean);
  renderStage();
}

function nudgeSize(index, delta) {
  const inp = document.getElementById(`size-${index}`);
  const next = Math.max(28, Math.min(140, (parseInt(inp.value, 10) || state.captionSize) + delta));
  inp.value = next;
}

function renderStage(highlightIndex = -1) {
  const box = document.getElementById("live-caption");
  const raw = document.getElementById("sim-input").value.trim() || "Stop making this mistake";
  const upper = state.style === "hormozi" || state.style === "neon";
  const words = (upper ? raw.toUpperCase() : raw).split(/\s+/);
  const activeIdx = highlightIndex >= 0 ? highlightIndex : Math.min(2, words.length - 1);

  box.className = "st-" + state.style;
  box.style.fontSize = `${Math.max(8, +(state.captionSize * (224 / 1080)).toFixed(1))}px`;
  if (state.style === "minimal") {
    box.textContent = words.join(" ");
  } else {
    box.innerHTML = words.map((w, i) => i === activeIdx ? `<span class="hl">${escapeHtml(w)}</span>` : escapeHtml(w)).join(" ");
  }
}

function simulatePop() {
  clearInterval(state.simTimer);
  const words = (document.getElementById("sim-input").value.trim() || "Stop making this mistake").split(/\s+/);
  let idx = 0;
  renderStage(0);
  state.simTimer = setInterval(() => {
    idx++;
    if (idx >= words.length) {
      clearInterval(state.simTimer);
      renderStage();
      return;
    }
    renderStage(idx);
  }, 360);
}

function fmtHMS(sec) {
  const clean = Math.max(0, Number(sec) || 0);
  const whole = Math.floor(clean);
  const frac = +(clean - whole).toFixed(1);
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = whole % 60;
  const base = `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return frac > 0 ? `${base}${String(frac).slice(1)}` : base;
}

function parseHMS(val) {
  const raw = String(val || "").trim();
  if (!raw) return 0;
  if (!raw.includes(":")) {
    const n = parseFloat(raw);
    return Number.isFinite(n) ? Math.max(0, n) : 0;
  }
  const parts = raw.split(":").map(p => parseFloat(p.trim()));
  if (parts.some(p => !Number.isFinite(p) || p < 0)) return 0;
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  return parts[0] || 0;
}

function nudgeTime(index, field, delta) {
  const inp = document.getElementById(`${field}-${index}`);
  const next = Math.max(0, +(parseHMS(inp.value) + delta).toFixed(1));
  inp.value = fmtHMS(next);
  updateDurLabel(index);
}

function normalizeTimeInput(index, field) {
  const inp = document.getElementById(`${field}-${index}`);
  inp.value = fmtHMS(parseHMS(inp.value));
  updateDurLabel(index);
}

function updateDurLabel(index) {
  const s = parseHMS(document.getElementById(`start-${index}`).value);
  const e = parseHMS(document.getElementById(`end-${index}`).value);
  const badge = document.getElementById(`dur-badge-${index}`);
  if (badge) badge.textContent = `${Math.max(0, (e - s)).toFixed(1)}s clip`;
  const ytBtn = document.getElementById(`yt-btn-${index}`);
  if (ytBtn) {
    ytBtn.textContent = `Open at ${fmtHMS(s)} ↗`;
    if (state.videoId) ytBtn.href = `https://youtu.be/${state.videoId}?t=${Math.floor(s)}`;
  }
}

function copyText(text, label) {
  navigator.clipboard.writeText(text);
  toast(`Copied ${label}`);
}

function onCardLayoutChange(index, mode) {
  if (CAM_PRESETS[mode]) {
    state.camBoxes[index] = { ...CAM_PRESETS[mode] };
    state.manualCamBox[index] = mode !== "split_bl";
    state.manualGameBox[index] = false;
    syncCamSelectorUI(index);
  }
}

function snapCamPreset(index, presetKey) {
  state.camBoxes[index] = { ...CAM_PRESETS[presetKey] };
  state.manualCamBox[index] = true;
  state.manualGameBox[index] = false;
  const sel = document.getElementById(`layout-${index}`);
  if (sel) sel.value = presetKey;
  syncCamSelectorUI(index);
}

function computeAutoGameBox(camBox, isWide) {
  const gw = isWide ? 0.75 : 0.4688;
  const cx = Number(camBox?.x ?? 0.015);
  const cw = Number(camBox?.w ?? 0.28);
  const camCenter = cx + cw / 2;
  let gx = 0.5 - gw / 2;
  if (camCenter < 0.45) {
    gx = Math.max(cx + cw + 0.01, 0.5 - gw / 2);
  } else if (camCenter > 0.55) {
    gx = Math.min(cx - gw - 0.01, 0.5 - gw / 2);
  }
  gx = Math.max(0, Math.min(1 - gw, gx));
  return { x: gx, y: 0, w: gw, h: 1 };
}

function syncCamSelectorUI(index) {
  const layoutVal = document.getElementById(`layout-${index}`)?.value || state.layout;
  const isCenter = layoutVal === "center";
  const isWide = layoutVal === "split_wide";
  const box = state.camBoxes[index] || (isCenter ? CAM_PRESETS.center : CAM_PRESETS.split_bl);
  const el = document.getElementById(`cam-sel-${index}`);
  const gEl = document.getElementById(`game-sel-${index}`);
  const coords = document.getElementById(`cam-coords-${index}`);
  const tagText = isCenter ? "9:16 CENTER" : "WEBCAM";

  if (!isCenter && !state.manualGameBox?.[index]) {
    state.gameBoxes[index] = computeAutoGameBox(box, isWide);
  }
  const gBox = state.gameBoxes[index] || computeAutoGameBox(box, isWide);

  const coordStr = isCenter
    ? `X:${Math.round(box.x * 100)}% W:${Math.round(box.w * 100)}%`
    : `Cam X:${Math.round(box.x * 100)}% Y:${Math.round(box.y * 100)}% • Game X:${Math.round(gBox.x * 100)}%`;

  if (el) {
    el.style.left = `${(box.x * 100).toFixed(2)}%`;
    el.style.top = `${(box.y * 100).toFixed(2)}%`;
    el.style.width = `${(box.w * 100).toFixed(2)}%`;
    el.style.height = `${(box.h * 100).toFixed(2)}%`;
    const tag = el.querySelector(".cam-tag");
    if (tag) tag.textContent = tagText;
  }
  if (gEl) {
    if (isCenter) {
      gEl.style.display = "none";
    } else {
      gEl.style.display = "block";
      gEl.style.left = `${(gBox.x * 100).toFixed(2)}%`;
      gEl.style.top = "0%";
      gEl.style.width = `${(gBox.w * 100).toFixed(2)}%`;
      gEl.style.height = "100%";
    }
  }
  if (coords) coords.textContent = coordStr;
}

function setupCamDrag(index) {
  const canvas = document.getElementById(`cam-canvas-${index}`);
  const sel = document.getElementById(`cam-sel-${index}`);
  const handle = document.getElementById(`cam-handle-${index}`);
  if (!canvas || !sel || !handle || canvas._wired) return;
  canvas._wired = true;

  const gSel = document.getElementById(`game-sel-${index}`);
  if (gSel && !gSel._wired) {
    gSel._wired = true;
    let gDrag = false, gStartX = 0, gOrigX = 0;
    const gPt = (ev) => (ev.touches ? ev.touches[0].clientX : ev.clientX);
    const gBegin = (ev) => {
      ev.stopPropagation();
      ev.preventDefault();
      gDrag = true;
      gStartX = gPt(ev);
      const layoutVal = document.getElementById(`layout-${index}`)?.value || state.layout;
      const cur = state.gameBoxes[index] || computeAutoGameBox(state.camBoxes[index] || CAM_PRESETS.split_bl, layoutVal === "split_wide");
      gOrigX = cur.x;
    };
    gSel.addEventListener("mousedown", gBegin);
    gSel.addEventListener("touchstart", gBegin, { passive: false });
    window.addEventListener("mousemove", (ev) => {
      if (!gDrag) return;
      const rect = canvas.getBoundingClientRect();
      const dx = (gPt(ev) - gStartX) / rect.width;
      const layoutVal = document.getElementById(`layout-${index}`)?.value || state.layout;
      const gw = layoutVal === "split_wide" ? 0.75 : 0.4688;
      state.manualGameBox[index] = true;
      state.gameBoxes[index] = { x: Math.max(0, Math.min(1 - gw, gOrigX + dx)), y: 0, w: gw, h: 1 };
      syncCamSelectorUI(index);
    });
    window.addEventListener("mouseup", () => { gDrag = false; });
    window.addEventListener("touchend", () => { gDrag = false; });
  }

  let dragMode = null;
  let startMouse = { x: 0, y: 0 };
  let startBox = null;

  const getPoint = (ev) => {
    const t = ev.touches ? ev.touches[0] : ev;
    return { x: t.clientX, y: t.clientY };
  };

  const begin = (mode, ev) => {
    ev.stopPropagation();
    ev.preventDefault();
    dragMode = mode;
    startMouse = getPoint(ev);
    startBox = { ...(state.camBoxes[index] || CAM_PRESETS.split_bl) };
  };

  sel.addEventListener("mousedown", (e) => begin("move", e));
  sel.addEventListener("touchstart", (e) => begin("move", e), { passive: false });
  handle.addEventListener("mousedown", (e) => begin("resize", e));
  handle.addEventListener("touchstart", (e) => begin("resize", e), { passive: false });

  const move = (ev) => {
    if (!dragMode || !startBox) return;
    const pt = getPoint(ev);
    const rect = canvas.getBoundingClientRect();
    const dx = (pt.x - startMouse.x) / rect.width;
    const dy = (pt.y - startMouse.y) / rect.height;

    const layoutSel = document.getElementById(`layout-${index}`);
    const isCenter = layoutSel && layoutSel.value === "center";
    const b = { ...startBox };
    if (isCenter) {
      b.w = CAM_PRESETS.center.w;
      b.h = 1.0;
      b.y = 0.0;
      b.x = Math.max(0, Math.min(1 - b.w, startBox.x + dx));
    } else if (dragMode === "move") {
      b.x = Math.max(0, Math.min(1 - b.w, startBox.x + dx));
      b.y = Math.max(0, Math.min(1 - b.h, startBox.y + dy));
      if (layoutSel && layoutSel.value !== "split_wide") layoutSel.value = "split_custom";
    } else {
      b.w = Math.max(0.06, Math.min(1 - startBox.x, startBox.w + dx));
      b.h = Math.max(0.06, Math.min(1 - startBox.y, startBox.h + dy));
      if (layoutSel && layoutSel.value !== "split_wide") layoutSel.value = "split_custom";
    }
    state.manualCamBox[index] = true;
    state.manualGameBox[index] = false;
    state.camBoxes[index] = b;
    syncCamSelectorUI(index);
  };

  const end = () => { dragMode = null; };
  window.addEventListener("mousemove", move);
  window.addEventListener("touchmove", move, { passive: false });
  window.addEventListener("mouseup", end);
  window.addEventListener("touchend", end);
}


async function prefetchAllFrames(list) {
  state.prefetchedFrames = {};
  for (const c of list) {
    try {
      const layoutVal = document.getElementById(`layout-${c.index}`)?.value || state.layout;
      const res = await fetch("/api/frame", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: state.currentUrl,
          start: c.start,
          index: c.index,
          is_wide: layoutVal === "split_wide"
        })
      });
      if (!res.ok) continue;
      const data = await res.json();
      state.prefetchedFrames[c.index] = data;
      if (data.detected && !state.manualCamBox?.[c.index]) {
        const det = data.detected;
        if (det.cam_box) {
          state.camBoxes[c.index] = { ...det.cam_box };
          state.manualCamBox[c.index] = true;
        }
        if (det.game_box) {
          state.gameBoxes[c.index] = { ...det.game_box };
          state.manualGameBox[c.index] = true;
        }
        const layoutSel = document.getElementById(`layout-${c.index}`);
        if (layoutSel && det.layout && layoutSel.value !== "split_wide") {
          layoutSel.value = det.layout;
        }
      }
    } catch {}
  }
}

async function autoDetectBoxes(btn, index) {
  state.manualCamBox[index] = false;
  state.manualGameBox[index] = false;
  await openCamAdjuster(btn, index, true);
}

async function openCamAdjuster(btn, index, forceAuto = false) {
  const editor = document.getElementById(`cam-editor-${index}`);
  const img = document.getElementById(`cam-img-${index}`);
  const status = document.getElementById(`cam-status-${index}`);

  editor.style.display = "block";
  if (!state.camBoxes[index]) {
    const mode = document.getElementById(`layout-${index}`).value;
    state.camBoxes[index] = { ...(CAM_PRESETS[mode] || CAM_PRESETS.split_bl) };
  }
  syncCamSelectorUI(index);
  setupCamDrag(index);

  const startSec = parseHMS(document.getElementById(`start-${index}`).value);
  const pre = state.prefetchedFrames?.[index];
  if (pre && Math.abs(startSec - (state.clips.find(x => x.index === index)?.start ?? startSec)) < 0.5) {
    img.src = `${pre.url}?t=${Date.now()}`;
    img.style.display = "block";
    syncCamSelectorUI(index);
    status.textContent = pre.detected?.found_cam
      ? "Auto-detected webcam & gameplay ? drag gold or cyan box to fine-tune"
      : "Auto-centered gameplay action ? drag gold webcam box if needed.";
    return;
  }

  if (btn) { btn.disabled = true; btn.textContent = "Detecting..."; }
  status.textContent = "Grabbing frame & detecting webcam + gameplay action...";

  try {
    const startSec = parseHMS(document.getElementById(`start-${index}`).value);
    const layoutVal = document.getElementById(`layout-${index}`)?.value || state.layout;
    const res = await fetch("/api/frame", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: state.currentUrl,
        start: startSec,
        index,
        is_wide: layoutVal === "split_wide"
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Could not grab frame");
    img.src = `${data.url}?t=${Date.now()}`;
    img.style.display = "block";
    if (data.detected && (forceAuto || !state.manualCamBox?.[index])) {
      const det = data.detected;
      if (det.cam_box) {
        state.camBoxes[index] = { ...det.cam_box };
        state.manualCamBox[index] = true;
      }
      if (det.game_box) {
        state.gameBoxes[index] = { ...det.game_box };
        state.manualGameBox[index] = true;
      }
      const layoutSel = document.getElementById(`layout-${index}`);
      if (layoutSel && det.layout && layoutSel.value !== "split_wide") {
        layoutSel.value = det.layout;
      }
      syncCamSelectorUI(index);
      status.textContent = det.found_cam
        ? "Auto-detected webcam & gameplay — drag gold or cyan box to fine-tune"
        : "Auto-centered gameplay action — drag gold webcam box if needed.";
    } else {
      status.textContent = "Drag gold box for webcam • Cyan box for gameplay";
    }
  } catch (err) {
    status.textContent = `Frame preview unavailable (${err.message}) — drag boxes manually on the 16:9 grid.`;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "Grab Frame & Adjust Cam"; }
  }
}

async function autoCaption(btn, index) {
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Transcribing...";
  try {
    const res = await fetch("/api/transcribe", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: state.currentUrl,
        start: parseHMS(document.getElementById(`start-${index}`).value),
        end: parseHMS(document.getElementById(`end-${index}`).value),
        index,
        api_key: document.getElementById("api_key").value.trim()
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Transcription failed");
    const box = document.getElementById(`cap-${index}`);
    if (box) box.value = data.text || "";
    toast(`Transcribed (${data.engine || "Whisper"})`);
  } catch (err) {
    toast("Error: " + err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

function renderCards(list) {
  const results = document.getElementById("results");
  results.innerHTML = "";

  for (const c of list) {
    if (!state.camBoxes[c.index]) {
      state.camBoxes[c.index] = { ...(CAM_PRESETS[state.layout] || CAM_PRESETS.split_bl) };
    }
    const dur = Math.max(0, c.end - c.start).toFixed(1);
    const card = document.createElement("article");
    card.className = "clip-card";
    card.id = `card-${c.index}`;
    card.innerHTML = `
      <div class="clip-top">
        <div class="badges">
          <span class="score-badge">VIRAL SCORE ${escapeHtml(c.score)}/100</span>
          <span class="type-badge">${escapeHtml(c.hook_type)}</span>
          <span id="dur-badge-${c.index}" class="dur-badge mono">${dur}s clip</span>
        </div>
        <span class="mono" style="font-size:12px;color:var(--muted);">AI Style Pick: <strong style="color:var(--accent-bright);">${escapeHtml(c.recommended_style)}</strong></span>
      </div>

      <h3 class="clip-title">#${c.index} &mdash; ${escapeHtml(c.title)}</h3>
      <div class="why-box"><strong>Why it hooks:</strong> ${escapeHtml(c.why_viral)}</div>

      <div class="controls-grid-5">
        <div>
          <label for="start-${c.index}">Start Time</label>
          <div class="nudge-box">
            <button type="button" class="nudge-btn mono" onclick="nudgeTime(${c.index}, 'start', -1)">-1s</button>
            <input id="start-${c.index}" class="mono" type="text" value="${fmtHMS(c.start)}" onchange="normalizeTimeInput(${c.index}, 'start')" oninput="updateDurLabel(${c.index})">
            <button type="button" class="nudge-btn mono" onclick="nudgeTime(${c.index}, 'start', 1)">+1s</button>
          </div>
        </div>
        <div>
          <label for="end-${c.index}">End Time</label>
          <div class="nudge-box">
            <button type="button" class="nudge-btn mono" onclick="nudgeTime(${c.index}, 'end', -1)">-1s</button>
            <input id="end-${c.index}" class="mono" type="text" value="${fmtHMS(c.end)}" onchange="normalizeTimeInput(${c.index}, 'end')" oninput="updateDurLabel(${c.index})">
            <button type="button" class="nudge-btn mono" onclick="nudgeTime(${c.index}, 'end', 1)">+1s</button>
          </div>
        </div>
        <div>
          <label for="layout-${c.index}">Webcam &amp; Frame Layout</label>
          <select id="layout-${c.index}" onchange="onCardLayoutChange(${c.index}, this.value)">
            <option value="split_bl" ${state.layout === "split_bl" ? "selected" : ""}>Split: Auto-Detect / Bottom-Left</option>
            <option value="split_br" ${state.layout === "split_br" ? "selected" : ""}>Split: Webcam Bottom-Right</option>
            <option value="split_tl" ${state.layout === "split_tl" ? "selected" : ""}>Split: Webcam Top-Left</option>
            <option value="split_tr" ${state.layout === "split_tr" ? "selected" : ""}>Split: Webcam Top-Right</option>
            <option value="split_wide" ${state.layout === "split_wide" ? "selected" : ""}>Split: Wide Gameplay (Full HUD)</option>
            <option value="split_custom">Split: Custom Dragged Box</option>
            <option value="center" ${state.layout === "center" ? "selected" : ""}>9:16 Center Crop</option>
          </select>
        </div>
        <div>
          <label for="style-${c.index}">Caption Design</label>
          <select id="style-${c.index}">
            <option value="hormozi" ${state.style === "hormozi" ? "selected" : ""}>Viral Pop (Hormozi)</option>
            <option value="neon" ${state.style === "neon" ? "selected" : ""}>Cyber Neon</option>
            <option value="pill" ${state.style === "pill" ? "selected" : ""}>Editorial Box</option>
            <option value="minimal" ${state.style === "minimal" ? "selected" : ""}>Cinema Minimal</option>
          </select>
        </div>
        <div>
          <label for="size-${c.index}">Caption Size (px)</label>
          <div class="nudge-box">
            <button type="button" class="nudge-btn mono" onclick="nudgeSize(${c.index}, -4)">-4</button>
            <input id="size-${c.index}" class="mono" type="text" value="${state.captionSize}" style="text-align:center;">
            <button type="button" class="nudge-btn mono" onclick="nudgeSize(${c.index}, 4)">+4</button>
          </div>
        </div>
      </div>

      <!-- Visual Webcam Box Adjuster -->
      <div id="cam-editor-${c.index}" class="cam-editor">
        <div class="cam-editor-top">
          <span id="cam-status-${c.index}" style="font-size:12px;color:var(--accent-bright);font-weight:700;">Drag gold box over webcam</span>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <span id="cam-coords-${c.index}" class="mono" style="font-size:11px;color:var(--muted);margin-right:4px;"></span>
            <button type="button" class="nudge-btn" onclick="snapCamPreset(${c.index}, 'split_bl')">BL</button>
            <button type="button" class="nudge-btn" onclick="snapCamPreset(${c.index}, 'split_br')">BR</button>
            <button type="button" class="nudge-btn" onclick="snapCamPreset(${c.index}, 'split_tl')">TL</button>
            <button type="button" class="nudge-btn" onclick="snapCamPreset(${c.index}, 'split_tr')">TR</button>
            <button type="button" class="nudge-btn" onclick="snapCamPreset(${c.index}, 'split_wide')">Wide</button>
            <button type="button" class="nudge-btn" onclick="snapCamPreset(${c.index}, 'center')">Center</button>
            <button type="button" class="nudge-btn" style="border-color:var(--accent);color:var(--accent-bright);" onclick="autoDetectBoxes(this, ${c.index})">Auto-Detect</button>
            <button type="button" class="nudge-btn" onclick="document.getElementById('cam-editor-${c.index}').style.display='none'">Hide</button>
          </div>
        </div>
        <div id="cam-canvas-${c.index}" class="cam-canvas">
          <img id="cam-img-${c.index}" style="display:none;" alt="Clip frame preview">
          <div id="game-sel-${c.index}" class="game-selector"><span class="game-tag">GAMEPLAY</span></div>
          <div id="cam-sel-${c.index}" class="cam-selector">
            <span class="cam-tag">WEBCAM</span>
            <div id="cam-handle-${c.index}" class="cam-handle" title="Drag to resize"></div>
          </div>
        </div>
      </div>
      <label for="cap-${c.index}">Spoken Hook &amp; Captions</label>
      <textarea id="cap-${c.index}">${escapeHtml(c.caption_text)}</textarea>

      <div class="card-actions">
        <button type="button" class="btn-render" onclick="renderClip(this, ${c.index})">Render HD 9:16 Viral MP4</button>
        <button type="button" class="btn-secondary" onclick="openCamAdjuster(this, ${c.index}, true)">Grab Frame &amp; Auto-Detect Cam</button>
        <button type="button" class="btn-secondary" onclick="autoCaption(this, ${c.index})">Auto-Caption</button>
        <a id="yt-btn-${c.index}" class="btn-secondary" href="${escapeHtml(c.yt_link)}" target="_blank" rel="noopener">Open at ${fmtHMS(c.start)} ↗</a>
        <button type="button" class="btn-secondary" onclick="copyText(document.getElementById('cap-${c.index}').value, 'caption text')">Copy Script</button>
      </div>

      <div id="out-${c.index}"></div>
    `;
    results.appendChild(card);
  }
}

function sortCards(mode) {
  if (!state.clips.length) return;
  const sorted = [...state.clips].sort((a, b) => mode === "score" ? b.score - a.score : a.start - b.start);
  renderCards(sorted);
  toast(mode === "score" ? "Sorted by Viral Score" : "Sorted by Timeline");
}

async function analyze() {
  const btn = document.getElementById("analyze-btn");
  const errBox = document.getElementById("error-box");
  const pWrap = document.getElementById("progress-wrap");
  const pFill = document.getElementById("progress-fill");
  const pText = document.getElementById("progress-text");
  const url = document.getElementById("url").value.trim();
  const apiKey = document.getElementById("api_key").value.trim();

  errBox.textContent = "";
  if (!apiKey) { errBox.textContent = "Please enter your Gemini API key from aistudio.google.com."; return; }
  if (!url) { errBox.textContent = "Please paste a YouTube video URL first."; return; }

  state.currentUrl = url;
  state.camBoxes = {};
  state.gameBoxes = {};
  state.manualCamBox = {};
  state.manualGameBox = {};
  btn.disabled = true;
  pWrap.style.display = "block";
  pFill.style.width = "22%";
  pText.textContent = "Step 1/3: Fetching YouTube metadata & audience replay spikes...";

  const statusPoller = setInterval(async () => {
    try {
      const sr = await fetch("/api/status");
      if (sr.ok) {
        const sj = await sr.json();
        if (sj.status && sj.status !== "Idle") {
          pText.textContent = sj.status;
          if (sj.status.includes("Step 2/3") || sj.status.includes("audio") || sj.status.includes("Whisper")) {
            pFill.style.width = "58%";
          } else if (sj.status.includes("Step 3/3") || sj.status.includes("Gemini")) {
            pFill.style.width = "86%";
          }
        }
      }
    } catch {}
  }, 700);

  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url,
        api_key: apiKey,
        model: document.getElementById("model").value,
        num_clips: state.numClips,
        clip_duration: state.duration
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Analysis failed");

    pFill.style.width = "100%";
    pText.textContent = `Done! Extracted ${data.clips.length} viral opportunities.`;
    state.clips = data.clips;
    state.videoId = data.video_id || "";

    document.getElementById("results-header").style.display = "flex";
    document.getElementById("meta-chips").innerHTML = `
      <span class="chip"><strong>Video:</strong> ${escapeHtml(data.video_title)}</span>
      <span class="chip mono"><strong>Length:</strong> ${escapeHtml(data.duration_fmt)}</span>
      <span class="chip"><strong>Engine:</strong> ${escapeHtml(data.analysis_mode)}</span>
    `;
    renderCards(state.clips);
    prefetchAllFrames(state.clips);
    toast(`Found ${data.clips.length} viral hooks!`);
  } catch (err) {
    errBox.textContent = "Error: " + err.message;
    pWrap.style.display = "none";
  } finally {
    clearInterval(statusPoller);
    btn.disabled = false;
  }
}

async function renderClip(btn, index) {
  const out = document.getElementById(`out-${index}`);
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Downloading 1080p section & rendering split...";
  out.innerHTML = "";

  const layoutMode = document.getElementById(`layout-${index}`).value;
  // Pass null unless user manually adjusted/detected boxes so backend auto-detects webcam & gameplay
  const camBox = state.manualCamBox[index] ? (state.camBoxes[index] || null) : null;
  const gameBox = state.manualGameBox[index] ? (state.gameBoxes[index] || null) : null;

  try {
    const res = await fetch("/api/render", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        url: state.currentUrl,
        index,
        start: parseHMS(document.getElementById(`start-${index}`).value),
        end: parseHMS(document.getElementById(`end-${index}`).value),
        layout_mode: layoutMode,
        cam_box: camBox,
        game_box: gameBox,
        style_key: document.getElementById(`style-${index}`).value,
        caption_size: parseInt(document.getElementById(`size-${index}`).value, 10) || state.captionSize,
        hook_title: "",
        viral_polish: document.getElementById("viral_polish")?.checked ?? true,
        caption_text: document.getElementById(`cap-${index}`).value,
        vertical: document.getElementById("vertical").checked,
        burn_captions: document.getElementById("burn_captions").checked
      })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Render failed");

    if (data.caption_text) {
      const capEl = document.getElementById(`cap-${index}`);
      if (capEl && !capEl.value.trim()) capEl.value = data.caption_text;
    }

    const bustUrl = `${data.url}?v=${Date.now()}`;
    out.innerHTML = `
      <div class="video-output">
        <video controls src="${escapeHtml(bustUrl)}"></video>
        <div>
          <div style="font-weight:800;font-size:14px;color:var(--accent-bright);margin-bottom:6px;">Ready for Shorts / Reels (1080&times;1920 Ultra HD)</div>
          <div style="font-size:12px;color:var(--muted);margin-bottom:12px;">Saved in D:\\PROJECTS\\open-viral-clipper\\output\\${escapeHtml(data.file)}</div>
          <a class="btn-render" style="text-decoration:none;display:inline-block;" href="${escapeHtml(data.url)}" download="${escapeHtml(data.file)}">Download ${escapeHtml(data.file)}</a>
        </div>
      </div>
    `;
    btn.textContent = "Re-Render HD 9:16 Viral MP4";
    toast(`Rendered ${data.file}`);
  } catch (err) {
    out.innerHTML = `<div style="color:var(--danger);font-size:13px;margin-top:10px;font-weight:600;">Error: ${escapeHtml(err.message)}</div>`;
    btn.textContent = orig;
  } finally {
    btn.disabled = false;
  }
}
</script>
</body>
</html>
"""


class ClipperHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def address_string(self):
        return self.client_address[0]

    def _send_json(self, code: int, payload: dict):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        clean_path = self.path.split("?", 1)[0]
        if clean_path == "/api/status":
            self._send_json(200, {"status": get_status()})
            return

        if clean_path == "/":
            saved_key = html.escape(load_saved_api_key(), quote=True)
            page = HTML_PAGE.replace("__SAVED_KEY__", saved_key)
            body = page.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if clean_path.startswith("/output/"):
            rel_name = Path(unquote(clean_path[len("/output/"):])).name
            file_path = OUTPUT_DIR / rel_name
            if file_path.is_file():
                data = file_path.read_bytes()
                mime, _ = mimetypes.guess_type(str(file_path))
                self.send_response(200)
                self.send_header("Content-Type", mime or "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        self.send_error(404)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))

            if self.path == "/api/save-key":
                save_api_key(payload.get("api_key", ""))
                self._send_json(200, {"ok": True})
                return

            if self.path == "/api/frame":
                frame = grab_preview_frame(
                    url=payload["url"],
                    start=float(payload.get("start", 0)),
                    index=int(payload.get("index", 1)),
                    output_dir=str(OUTPUT_DIR),
                    is_wide=bool(payload.get("is_wide", False)),
                )
                self._send_json(200, frame)
                return

            if self.path == "/api/transcribe":
                asr = transcribe_clip_audio(
                    url=payload["url"],
                    start=float(payload["start"]),
                    end=float(payload["end"]),
                    index=int(payload.get("index", 1)),
                    api_key=payload.get("api_key", ""),
                    output_dir=str(OUTPUT_DIR),
                )
                self._send_json(200, asr)
                return

            if self.path == "/api/analyze":
                result = analyze_with_gemini(
                    url=payload["url"],
                    api_key=payload.get("api_key", ""),
                    model=payload.get("model", "gemini-3.8-flash"),
                    num_clips=int(payload.get("num_clips", 3)),
                    clip_duration=int(payload.get("clip_duration", 45)),
                    cache_dir=str(OUTPUT_DIR),
                )
                self._send_json(200, result)
                return

            if self.path == "/api/render":
                rendered = render_viral_clip(
                    url=payload["url"],
                    start=float(payload["start"]),
                    end=float(payload["end"]),
                    index=int(payload.get("index", 1)),
                    style_key=payload.get("style_key", "hormozi"),
                    layout_mode=payload.get("layout_mode", "split_bl"),
                    cam_box=payload.get("cam_box"),
                    game_box=payload.get("game_box"),
                    caption_text=payload.get("caption_text", ""),
                    caption_size=payload.get("caption_size"),
                    hook_title=payload.get("hook_title", ""),
                    viral_polish=bool(payload.get("viral_polish", True)),
                    vertical=bool(payload.get("vertical", True)),
                    burn_captions=bool(payload.get("burn_captions", True)),
                    output_dir=str(OUTPUT_DIR),
                )
                self._send_json(200, rendered)
                return

            self.send_error(404)
        except Exception as exc:
            self._send_json(400, {"error": str(exc)})


if __name__ == "__main__":
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((HOST, PORT), ClipperHandler)
    url = f"http://{HOST}:{PORT}"
    print(f"Open-Viral-Clipper Studio (Misbah-Code-Dev) running at {url}")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")