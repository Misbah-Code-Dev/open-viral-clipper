# Open Viral Clipper

An open-source, local-first AI studio that turns long-form YouTube videos and gaming streams into ready-to-post **9:16 vertical Shorts/Reels** with automated webcam/gameplay framing, Gemini viral hook extraction, and burned-in animated captions.

## Features
- **AI Viral Discovery:** Extracts top viral moments with virality scores, hook breakdowns, and spoken scripts via Google Gemini.
- **Smart Webcam & Gameplay Framing:** Automatically detects picture-in-picture streamer webcams and gameplay action zones, complete with an interactive drag-and-resize 16:9 cropper.
- **Dynamic Burned-In Captions:** Generates styled .ass subtitles (Viral Pop, Cyber Neon, Editorial Box, Cinema Minimal) and renders 1080x1920 MP4s via FFmpeg.
- **Zero-Framework Local UI:** Lightweight Python HTTP studio with Black & Gold and Navy & Cream themes.

## Quick Start
1. **Install FFmpeg** and ensure fmpeg is available on your system PATH.
2. **Clone & install dependencies:**
   `ash
   git clone [https://github.com/Misbah-Code-Dev/open-viral-clipper.git](https://github.com/Misbah-Code-Dev/open-viral-clipper.git)
   cd open-viral-clipper
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   `
3. **Run the Studio:**
   `ash
   python app.py
   `
4. Open http://127.0.0.1:8501, paste your Gemini API key in the top bar (saved locally to .env), and paste any YouTube URL.
