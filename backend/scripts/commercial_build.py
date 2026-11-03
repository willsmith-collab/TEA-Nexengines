"""One-time build of the Exchange Alliance 2-minute commercial soundtrack: fal music + SFX, OpenAI voiceover, ffmpeg mix.
Writes frontend/public/commercial/soundtrack.mp3 and vo_timing.json. Run: python -m scripts.commercial_build [music|sfx|vo|mix|all]"""
import asyncio
import json
import re
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
OUT = Path("/app/frontend/public/commercial")
WORK = Path("/app/backend/scripts/_commercial")
WORK.mkdir(parents=True, exist_ok=True)
KEY = os.environ["EMERGENT_LLM_KEY"]
# Fal Universal Key supports queue inference through Emergent proxy, not Platform APIs.
CONTROL = os.environ.get("INTEGRATION_PROXY_URL", "https://integrations.emergentagent.com").rstrip("/") + "/api/v1/fal"
QUEUE = CONTROL + "/queue/"


def _h(extra=None):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
    return {**h, **(extra or {})}


def fal(endpoint: str, payload: dict, timeout: int = 900) -> dict:
    r = requests.post(f"{CONTROL}/proxy", headers=_h({"X-Fal-Target-Url": f"https://queue.fal.run/{endpoint}"}), json=payload, timeout=60)
    if r.status_code == 402:
        raise RuntimeError("Insufficient Universal Key credits")
    r.raise_for_status()
    sub = r.json()
    for u in (sub["status_url"], sub["response_url"]):
        assert u.startswith(QUEUE) and not urlparse(u).fragment, "untrusted queue url"
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for i in range(5):
            try:
                s = requests.get(sub["status_url"], headers=_h(), timeout=30)
                break
            except (requests.ConnectTimeout, requests.ReadTimeout, requests.ConnectionError):
                time.sleep(2 ** i)
        s.raise_for_status()
        st = (s.json().get("status") or "").upper()
        if st in ("COMPLETED", "OK"):
            res = requests.get(sub["response_url"], headers=_h(), timeout=60)
            res.raise_for_status()
            return res.json()
        if st in ("FAILED", "CANCELLED", "CANCELED", "ERROR"):
            raise RuntimeError(f"fal failed: {st}")
        time.sleep(3)
    raise RuntimeError("fal timeout")


def save(url: str, path: Path) -> None:
    path.write_bytes(requests.get(url, timeout=120).content)


STYLE = ["hip-hop", "R&B", "heavy 808 bass", "punchy trap drums", "cinematic", "high energy", "instrumental"]
SECTIONS = [  # music starts at 0:05
    ("The Gap", 15000, ["bass-heavy urgent hip-hop beat drops hard", "dark minor keys", "relentless hi-hats", "full stop silence in the final second"]),
    ("The Disruption", 15000, ["beat comes back harder", "huge 808s", "rising brass stabs", "confident swagger"]),
    ("The Three Pillars", 30000, ["driving fast hip-hop groove", "R&B chords", "punchy claps", "heavy beat drop at the end"]),
    ("The Proof", 20000, ["pulled back slightly", "steady head-nod groove", "warm R&B keys", "space for voiceover"]),
    ("The Transformation", 20000, ["music swells", "soulful R&B vocal chops without words", "energy peaks", "triumphant"]),
    ("The Call", 15000, ["slow powerful deliberate beat", "big cinematic build", "final huge hit", "ends in silence"]),
]

SFX = {
    "city": ("city street ambience at night, traffic passing, distant horn, then a heavy door closing with a thud", 4.5),
    "stamp": ("loud punchy rubber stamp slam hit, cinematic impact", 0.8),
    "door_open": ("apartment door unlocking and swinging open, warm", 1.6),
    "keys": ("set of keys jingling being handed over", 1.2),
    "lock": ("door lock clicking shut, crisp", 0.7),
    "handshake": ("firm handshake clap with cloth rustle, cinematic hit", 0.9),
    "badge": ("plastic id badge clip snapping on a lanyard", 0.7),
    "clockin": ("electronic time clock punch in beep and stamp", 1.0),
    "church": ("large wooden church doors creaking open, then a crowd cheering and coming alive", 4.0),
    "hit": ("deep cinematic bass boom impact hit with whoosh", 1.2),
    "whoosh": ("fast transition whoosh swipe", 0.6),
    "crowd": ("excited crowd energy rising and cheering", 5.0),
    "final": ("massive cinematic bass drop impact, then silence", 2.5),
}

VO = [  # (key, text, start seconds)
    ("cracks", "Every year, thousands of people fall through the cracks.", 1.0),
    ("shelter", "A shelter bed, but no plan.", 4.8),
    ("rejected", "A job application, rejected.", 8.3),
    ("foodline", "A food line that never ends.", 11.3),
    ("unanswered", "Calls that go unanswered.", 14.8),
    ("alone", "Every system, working alone.", 17.8),
    ("disrupt", "What if one secure bridge changed all of that? Not a program. Not a charity. Infrastructure.", 20.8),
    ("housing", "Stable housing, coordinated in real time.", 39.5),
    ("work", "Workforce readiness, connected directly to employers who are hiring.", 49.5),
    ("community", "Community support, coordinated across every partner in the network.", 59.5),
    ("proof", "Case managers, employers, landlords, churches. All connected. All moving together. For the first time.", 74.0),
    ("transform", "This is what comes after the gap. This is what no one built. Until now.", 84.0),
    ("call1", "If you fund systems, fund the one that works.", 105.2),
    ("call2", "If you hire people, hire from people who are ready.", 108.6),
    ("call3", "If you serve communities, serve alongside us.", 112.0),
    ("close", "The Exchange Alliance. The infrastructure of human restoration.", 115.0),
]

SFX_AT = [("city", 0.0), ("stamp", 8.0), ("stamp", 11.0), ("stamp", 14.5), ("stamp", 17.5), ("hit", 20.0), ("whoosh", 30.5), ("hit", 32.0),
          ("door_open", 37.2), ("keys", 38.6), ("lock", 43.2), ("handshake", 47.0), ("badge", 48.2), ("clockin", 56.0),
          ("church", 57.0), ("hit", 66.6), ("stamp", 67.2), ("stamp", 69.4), ("stamp", 71.6), ("whoosh", 81.0), ("crowd", 97.5),
          ("hit", 104.6), ("final", 119.0)]


def build_music():
    plan = {"positive_global_styles": STYLE, "negative_global_styles": ["vocals with lyrics", "corporate", "soft acoustic", "lo-fi"],
            "sections": [{"section_name": n, "duration_ms": d, "lines": [], "positive_local_styles": s, "negative_local_styles": []} for n, d, s in SECTIONS]}
    res = fal("fal-ai/elevenlabs/music", {"composition_plan": plan, "respect_sections_durations": True, "output_format": "mp3_44100_192"})
    save(res["audio"]["url"], WORK / "music.mp3")


def build_sfx():
    for k, (text, dur) in SFX.items():
        if (WORK / f"sfx_{k}.mp3").exists():
            continue
        res = fal("fal-ai/elevenlabs/sound-effects/v2", {"text": text, "duration_seconds": dur, "prompt_influence": 0.6})
        save(res["audio"]["url"], WORK / f"sfx_{k}.mp3")


async def _vo(voice: str = "onyx", vo_dir: Path = WORK, only_missing: bool = False):
    from emergentintegrations.llm.openai import OpenAITextToSpeech  # noqa: PLC0415
    tts = OpenAITextToSpeech(api_key=KEY)
    for k, text, _ in VO:
        if only_missing and (vo_dir / f"vo_{k}.mp3").exists():
            continue
        audio = await tts.generate_speech(text=text, model="tts-1-hd", voice=voice, speed=1.08, response_format="mp3")
        (vo_dir / f"vo_{k}.mp3").write_bytes(audio)


def dur(p: Path) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)]).strip())


VOICE_LUFS = -16.0        # narration target
MUSIC_UNDER_VOICE = -40.0  # music while someone speaks: ~24 dB under the voice, barely there
MUSIC_BETWEEN = -33.0      # music between lines: still a quiet bed, never competing
AMBIENCE_LUFS = -36.0      # city / crowd / church beds
SFX_LUFS = -27.0           # short hits, stamps, whooshes
PAD = 0.35                 # music drops this long before a line starts and stays down this long after


# music plays from the first second with no gaps: skip the track's silent lead-in and slow fade, stretch it (pitch kept) to cover the full 2 minutes
MUSIC_CHAIN = "atrim=start=2.5,asetpts=PTS-STARTPTS,atempo=0.95,afade=t=in:d=0.3"


def duck_expr(vo_dir: Path) -> str:
    return "+".join(f"between(t,{s - PAD:.2f},{s + dur(vo_dir / f'vo_{k}.mp3') + PAD:.2f})" for k, _, s in VO)


def lufs(p: Path) -> float:
    out = subprocess.run(["ffmpeg", "-nostdin", "-i", str(p), "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", out)[-1])


def gain(target: float, measured: float) -> float:
    return round(10 ** ((target - measured) / 20), 5)


def mix(vo_dir: Path = WORK, out: Path = OUT / "soundtrack.mp3", timing_file: bool = True):
    """Levels are set from each file's measured loudness, so the voice always sits far above the music."""
    inputs, filt, labels = ["-i", str(WORK / "music.mp3")], [], []
    m = lufs(WORK / "music.mp3")
    filt.append(f"[0:a]{MUSIC_CHAIN},volume='if({duck_expr(vo_dir)},{gain(MUSIC_UNDER_VOICE, m)},{gain(MUSIC_BETWEEN, m)})':eval=frame[m]")
    labels.append("[m]")
    i = 1
    timing = []
    for k, _, s in VO:
        inputs += ["-i", str(vo_dir / f"vo_{k}.mp3")]
        ms = int(s * 1000)
        filt.append(f"[{i}:a]volume={gain(VOICE_LUFS, lufs(vo_dir / f'vo_{k}.mp3'))},adelay={ms}|{ms}[v{i}]")
        labels.append(f"[v{i}]")
        timing.append({"key": k, "start": s, "end": round(s + dur(vo_dir / f"vo_{k}.mp3"), 2)})
        i += 1
    for k, s in SFX_AT:
        inputs += ["-i", str(WORK / f"sfx_{k}.mp3")]
        ms = int(s * 1000)
        filt.append(f"[{i}:a]volume={gain(AMBIENCE_LUFS if k in ('city', 'crowd', 'church') else SFX_LUFS, lufs(WORK / f'sfx_{k}.mp3'))},adelay={ms}|{ms}[s{i}]")
        labels.append(f"[s{i}]")
        i += 1
    filt.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.95,atrim=0:120.5,afade=t=out:st=119.6:d=0.9[out]")
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt), "-map", "[out]", "-ac", "2", "-b:a", "160k",
                    str(out)], check=True)
    if timing_file:
        (OUT / "vo_timing.json").write_text(json.dumps(timing, indent=1))


async def render_voice(voice: str) -> bytes:
    """Same script, music and sound effects — only the voiceover is re-recorded in `voice`."""
    import tempfile  # noqa: PLC0415
    with tempfile.TemporaryDirectory() as d:
        await _vo(voice, Path(d))
        out = Path(d) / "soundtrack.mp3"
        await asyncio.to_thread(mix, Path(d), out, False)
        return out.read_bytes()


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    if step in ("music", "all") and not (WORK / "music.mp3").exists():
        build_music()
    if step in ("sfx", "all"):
        build_sfx()
    if step in ("vo", "all"):
        asyncio.run(_vo())
    if step in ("mix", "all"):
        mix()
    print("done", step)
