import py_compile
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

a_path = Path("app.py")
code = a_path.read_text(encoding="utf-8-sig")

# 2. Restore exact original header (with GitHub button + Theme switch) from git HEAD
git_exe = shutil.which("git") or (r"D:\Git\bin\git.exe" if Path(r"D:\Git\bin\git.exe").is_file() else None)
if git_exe:
    res = subprocess.run([git_exe, "show", "HEAD:app.py"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode == 0 and res.stdout:
        hm = re.search(r"<header\b[^>]*>.*?</header>", res.stdout, flags=re.DOTALL)
        if hm:
            orig_hdr = re.sub(r"\s*<p\b[^>]*>.*?</p>", "", hm.group(0), flags=re.DOTALL)
            if re.search(r"<header\b[^>]*>.*?</header>", code, flags=re.DOTALL):
                code = re.sub(r"<header\b[^>]*>.*?</header>", lambda _: orig_hdr, code, count=1, flags=re.DOTALL)
            else:
                code = re.sub(
                    r'<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:22px;.*?</div>\s*</div>\s*</div>',
                    lambda _: orig_hdr,
                    code,
                    count=1,
                    flags=re.DOTALL,
                )

# 3. Clean title & strip ONLY parenthetical over-explanations
code = re.sub(r"<title>.*?</title>", "<title>Viral Clipper</title>", code, count=1, flags=re.DOTALL)

clean_replacements = [
    ("HD 1080×1920 Vertical Export (CRF 18)", "HD 1080×1920 Vertical Export"),
    ("HD 1080x1920 Vertical Export (CRF 18)", "HD 1080×1920 Vertical Export"),
    ("GEMINI API KEY (GOOGLE AI STUDIO)", "GEMINI API KEY"),
    ("GEMINI API KEY (Google AI Studio)", "GEMINI API KEY"),
    ("START TIME (HH:MM:SS)", "START TIME"),
    ("END TIME (HH:MM:SS)", "END TIME"),
    ("CAPTION SIZE (PX)", "CAPTION SIZE"),
    ("ON-SCREEN HOOK HEADLINE (FIRST 5.5S BANNER &bull; EDITABLE)", "ON-SCREEN HOOK HEADLINE"),
    ("ON-SCREEN HOOK HEADLINE (FIRST 5.5S BANNER • EDITABLE)", "ON-SCREEN HOOK HEADLINE"),
    ("SPOKEN HOOK &amp; CAPTIONS (EDITABLE)", "SPOKEN HOOK &amp; CAPTIONS"),
    ("SPOKEN HOOK & CAPTIONS (EDITABLE)", "SPOKEN HOOK & CAPTIONS"),
    ("Viral Polish (Hook Banner + Color &amp; Loudness Boost)", "Viral Polish"),
    ("Viral Polish (Hook Banner + Color & Loudness Boost)", "Viral Polish"),
    ("Streamer Split — Wide Gameplay (Full HUD)", "Streamer Split — Wide Gameplay"),
    ("Streamer Split &mdash; Wide Gameplay (Full HUD)", "Streamer Split — Wide Gameplay"),
    ("(Free Tier • Recommended)", ""),
    ("(Free Tier &bull; Recommended)", ""),
    ("(0 MB video downloaded)", ""),
    ("Ultra HD CRF 15", "1080×1920"),
    ("(CRF 18)", ""),
    ("(CRF 15)", ""),
]
for old, new in clean_replacements:
    code = code.replace(old, new)

a_path.write_text(code, encoding="utf-8")
py_compile.compile("app.py", doraise=True)

# 4. Launch app.py briefly to verify http://127.0.0.1:8501 returns HTTP 200 OK
proc = subprocess.Popen([sys.executable, "app.py"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
ok = False
last_err = ""
for _ in range(25):
    time.sleep(0.4)
    if proc.poll() is not None:
        last_err = proc.stdout.read()
        break
    try:
        resp = urllib.request.urlopen("http://127.0.0.1:8501/", timeout=2)
        if resp.status == 200 and len(resp.read()) > 500:
            ok = True
            break
    except Exception as e:
        last_err = str(e)

proc.terminate()
try:
    proc.wait(timeout=3)
except Exception:
    proc.kill()

if not ok:
    print("SERVER OUTPUT / ERROR:\n", last_err)
    sys.exit(1)

print("VERIFIED: http://127.0.0.1:8501/ RETURNS HTTP 200 OK")
