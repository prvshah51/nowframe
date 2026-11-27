#!/usr/bin/env python3
"""
Spotify "now playing" page for a Raspberry Pi desktop browser.

- Polls your Spotify account for the current track (PKCE login, no client secret)
- Serves a small local web page showing album art, title, artist, progress bar
- Shows lyrics from LRCLIB (https://lrclib.net), time-synced when available
- Opens the page in Chromium (optionally fullscreen kiosk, on a chosen screen)
- Tap / click the page to hide or show lyrics

Run as your normal user (NOT sudo):
    python3 albumart_web.py YOUR_CLIENT_ID
    python3 albumart_web.py YOUR_CLIENT_ID --kiosk
    python3 albumart_web.py YOUR_CLIENT_ID --kiosk --pos 1920,0   # 2nd screen

Spotify app redirect URI must be exactly: http://127.0.0.1:8888/callback
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests
import spotipy
from spotipy.oauth2 import SpotifyPKCE

REDIRECT_URI = "http://127.0.0.1:8888/callback"
SCOPE = "user-read-currently-playing user-read-playback-state"
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".spotify_token")
HEADERS = {"User-Agent": "albumart-pi/1.0 (personal now-playing display)"}

STATE = {
    "id": None,
    "playing": False,
    "name": "",
    "artists": "",
    "album": "",
    "art": None,
    "progress_ms": 0,
    "duration_ms": 0,
    "fetched_at": 0.0,
    "lyrics": None,
    "lyrics_loading": False,
}
LOCK = threading.Lock()

# ----------------------------------------------------------------- lyrics ---
LRC_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


def parse_lrc(text):
    out = []
    for line in text.splitlines():
        stamps = LRC_RE.findall(line)
        if not stamps:
            continue
        lyric = LRC_RE.sub("", line).strip()
        for m, s in stamps:
            out.append([int((int(m) * 60 + float(s)) * 1000), lyric])
    out.sort(key=lambda x: x[0])
    return out


def fetch_lyrics(name, artist, album, duration_s):
    try:
        r = requests.get(
            "https://lrclib.net/api/get",
            params={
                "track_name": name,
                "artist_name": artist,
                "album_name": album,
                "duration": duration_s,
            },
            headers=HEADERS,
            timeout=10,
        )
        data = r.json() if r.status_code == 200 else None
        if not data:
            r = requests.get(
                "https://lrclib.net/api/search",
                params={"track_name": name, "artist_name": artist},
                headers=HEADERS,
                timeout=10,
            )
            results = r.json() if r.status_code == 200 else []
            # prefer a result that has synced lyrics
            data = next((x for x in results if x.get("syncedLyrics")), None) or (
                results[0] if results else None
            )
        if not data:
            return None
        if data.get("syncedLyrics"):
            return {"synced": parse_lrc(data["syncedLyrics"])}
        if data.get("plainLyrics"):
            return {"plain": data["plainLyrics"]}
    except Exception as e:
        print(f"Lyrics lookup failed: {e}")
    return None


def lyrics_worker(tid, name, artist, album, duration_s):
    result = fetch_lyrics(name, artist, album, duration_s)
    with LOCK:
        if STATE["id"] == tid:  # still the same song
            STATE["lyrics"] = result
            STATE["lyrics_loading"] = False


# ---------------------------------------------------------------- spotify ---
def poll_loop(sp):
    while True:
        try:
            cur = sp.current_user_playing_track()
            item = cur.get("item") if cur else None
            now = time.time()
            if not item:
                with LOCK:
                    STATE.update(
                        id=None, playing=False, name="", artists="", album="",
                        art=None, lyrics=None, lyrics_loading=False,
                    )
            else:
                album_obj = item.get("album") or {}
                images = album_obj.get("images") or item.get("images") or []
                art = images[0]["url"] if images else None
                artist_list = [a["name"] for a in item.get("artists", [])]
                show = item.get("show") or {}
                artists = ", ".join(artist_list) or show.get("publisher", "")
                album = album_obj.get("name") or show.get("name", "")
                tid = item.get("id")
                is_track = item.get("type") == "track"
                with LOCK:
                    changed = STATE["id"] != tid
                    STATE.update(
                        id=tid,
                        playing=bool(cur.get("is_playing")),
                        name=item.get("name", ""),
                        artists=artists,
                        album=album,
                        art=art,
                        progress_ms=cur.get("progress_ms") or 0,
                        duration_ms=item.get("duration_ms") or 0,
                        fetched_at=now,
                    )
                    if changed:
                        STATE.update(lyrics=None, lyrics_loading=is_track)
                if changed:
                    print(f"Now playing: {item.get('name')} - {artists}")
                    if is_track:
                        threading.Thread(
                            target=lyrics_worker,
                            args=(
                                tid,
                                item.get("name", ""),
                                artist_list[0] if artist_list else "",
                                album,
                                int((item.get("duration_ms") or 0) / 1000),
                            ),
                            daemon=True,
                        ).start()
        except Exception as e:
            print(f"Spotify error: {e} (retrying in 10s)")
            time.sleep(10)
            continue
        time.sleep(2)


# ------------------------------------------------------------------- web ---
PAGE = r"""<!doctype html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Now Playing</title>
<style>
*{box-sizing:border-box;margin:0}
html,body{height:100%;background:#000;color:#fff;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;overflow:hidden;cursor:none}
#bg{position:fixed;inset:-10%;background-size:cover;background-position:center;filter:blur(50px) brightness(.4) saturate(1.3);transition:background-image .6s}
#wrap{position:relative;height:100%;display:flex;align-items:center;justify-content:center;gap:5vmin;padding:5vmin}
#art{flex:none;width:min(80vh,44vw);height:min(80vh,44vw);background:#111 center/cover no-repeat;border-radius:2vmin;box-shadow:0 2vmin 6vmin rgba(0,0,0,.6)}
#info{flex:1;min-width:0;max-width:50vw}
#title{font-size:clamp(20px,5vmin,64px);font-weight:700;line-height:1.15}
#artist{font-size:clamp(14px,3vmin,36px);opacity:.75;margin-top:1vmin}
#prog{height:.7vmin;min-height:3px;background:rgba(255,255,255,.2);border-radius:99px;margin-top:3vmin;overflow:hidden}
#bar{height:100%;width:0;background:#fff}
#lyrics{margin-top:3vmin;max-height:48vh;overflow:auto;font-size:clamp(14px,3.2vmin,38px);line-height:1.4;scrollbar-width:none}
#lyrics::-webkit-scrollbar{display:none}
.cur{font-size:1.45em;font-weight:700;margin:.3em 0}
.dim{opacity:.45}
.plain{opacity:.85}
@media (max-aspect-ratio:1/1){
 #wrap{flex-direction:column;gap:3vmin}
 #art{width:min(60vw,42vh);height:min(60vw,42vh)}
 #info{max-width:100%;width:100%;text-align:center}
 #lyrics{max-height:30vh}
}
</style></head>
<body>
<div id="bg"></div>
<div id="wrap">
  <div id="art"></div>
  <div id="info">
    <div id="title">Nothing playing</div>
    <div id="artist"></div>
    <div id="prog"><div id="bar"></div></div>
    <div id="lyrics"></div>
  </div>
</div>
<script>
const $=id=>document.getElementById(id);
let S=null, recvAt=0, lastId=null, lastKey='', showLyrics=true;
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}

async function poll(){
  try{
    const r=await fetch('/api/now',{cache:'no-store'});
    S=await r.json(); recvAt=performance.now(); onData();
  }catch(e){}
  setTimeout(poll,1000);
}

function onData(){
  if(!S||!S.id){
    if(lastId!==null){
      lastId=null; lastKey='';
      $('title').textContent='Nothing playing'; $('artist').textContent='';
      $('art').style.backgroundImage='none'; $('bg').style.backgroundImage='none';
      $('lyrics').innerHTML=''; $('bar').style.width='0';
    }
    return;
  }
  if(S.id!==lastId){
    lastId=S.id; lastKey='';
    $('title').textContent=S.name; $('artist').textContent=S.artists;
    document.title=S.name+' - '+S.artists;
    const u=S.art?'url("'+S.art+'")':'none';
    $('art').style.backgroundImage=u; $('bg').style.backgroundImage=u;
  }
}

function renderLyrics(pos){
  const box=$('lyrics');
  if(!showLyrics){box.style.display='none';return}
  box.style.display='block';
  const L=S.lyrics;
  if(!L){
    const msg=S.lyrics_loading?'Loading lyrics\u2026':'No lyrics found';
    const key='m:'+msg; if(key!==lastKey){box.innerHTML='<div class="dim">'+msg+'</div>';lastKey=key}
    return;
  }
  if(L.synced&&L.synced.length){
    let idx=-1; const t=pos+300;
    for(let i=0;i<L.synced.length;i++){ if(L.synced[i][0]<=t) idx=i; else break; }
    const key='s:'+S.id+':'+idx; if(key===lastKey) return; lastKey=key;
    const get=i=>(i>=0&&i<L.synced.length)?(L.synced[i][1]||'\u266A'):'';
    box.innerHTML=[-1,0,1,2].map(d=>'<div class="'+(d===0?'cur':'dim')+'">'+esc(get(idx+d))+'</div>').join('');
  } else if(L.plain){
    const key='p:'+S.id; if(key!==lastKey){
      box.innerHTML='<div class="plain">'+esc(L.plain).replace(/\n/g,'<br>')+'</div>'; lastKey=key;
    }
  }
}

function tick(){
  if(S&&S.id){
    const pos=S.progress_ms+(S.playing?performance.now()-recvAt:0);
    $('bar').style.width=(S.duration_ms?Math.min(100,pos/S.duration_ms*100):0)+'%';
    renderLyrics(pos);
  }
  setTimeout(tick,250);
}

document.addEventListener('click',()=>{showLyrics=!showLyrics;lastKey='';});
poll(); tick();
</script>
</body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/now":
            with LOCK:
                s = dict(STATE)
            if s["playing"]:
                s["progress_ms"] += int((time.time() - s["fetched_at"]) * 1000)
            if s["duration_ms"]:
                s["progress_ms"] = min(s["progress_ms"], s["duration_ms"])
            s.pop("fetched_at", None)
            self._send(200, json.dumps(s).encode(), "application/json")
        elif path in ("/", "/index.html"):
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        else:
            self._send(404, b"not found", "text/plain")


# --------------------------------------------------------------- browser ---
def open_browser(url, kiosk, pos):
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    exe = (
        shutil.which("chromium-browser")
        or shutil.which("chromium")
        or shutil.which("google-chrome")
    )
    if not exe:
        print("Chromium not found, using default browser.")
        webbrowser.open(url)
        return
    # separate profile dir => a fresh window that honors --kiosk / --window-position
    args = [exe, "--user-data-dir=/tmp/albumart-browser", "--noerrdialogs",
            "--disable-infobars", "--no-first-run"]
    if kiosk:
        args.append("--kiosk")
    if pos:
        args.append(f"--window-position={pos}")
    args.append(url)
    subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("client_id", nargs="?", default=os.environ.get("SPOTIPY_CLIENT_ID", ""))
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--kiosk", action="store_true", help="fullscreen browser")
    ap.add_argument("--pos", default="", help="window position X,Y (pick which screen)")
    ap.add_argument("--no-browser", action="store_true", help="don't launch a browser")
    a = ap.parse_args()

    cid = a.client_id.strip().strip('"').strip("'")
    if len(cid) != 32:
        sys.exit(f"Client ID looks wrong (length {len(cid)}, expected 32 characters).")

    auth = SpotifyPKCE(
        client_id=cid,
        redirect_uri=REDIRECT_URI,
        scope=SCOPE,
        cache_path=CACHE,
        open_browser=False,
    )
    sp = spotipy.Spotify(auth_manager=auth)
    sp.current_user_playing_track()  # first call triggers login if needed

    threading.Thread(target=poll_loop, args=(sp,), daemon=True).start()

    url = f"http://127.0.0.1:{a.port}/"
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"Serving on {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        open_browser(url, a.kiosk, a.pos)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
