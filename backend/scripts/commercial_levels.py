"""Check the Mission soundtrack levels: in every voiceover line, how far the voice sits above the music (and ambience)."""
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/app/backend/scripts")
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
import commercial_build as c  # noqa: E402

W, T = c.WORK, Path("/tmp/levels")
T.mkdir(exist_ok=True)


def run(inputs, filt, out):
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filt), "-map", "[out]", "-ac", "2", str(out)], check=True)


def rms(p, a, b):
    o = subprocess.run(["ffmpeg", "-nostdin", "-ss", str(a), "-t", str(b - a), "-i", str(p), "-af", "astats=measure_overall=RMS_level:measure_perchannel=none", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    v = re.findall(r"RMS level dB:\s+(-?[\d.]+|-inf)", o)
    return float(v[-1]) if v and v[-1] != "-inf" else -120.0


m = c.lufs(W / "music.mp3")
run(["-i", str(W / "music.mp3")], [f"[0:a]{c.MUSIC_CHAIN},volume='if({c.duck_expr(W)},{c.gain(c.MUSIC_UNDER_VOICE, m)},{c.gain(c.MUSIC_BETWEEN, m)})':eval=frame,atrim=0:120.5[out]"], T / "music.wav")
ins, f, lab = [], [], []
for i, (k, _, s) in enumerate(c.VO):
    ins += ["-i", str(W / f"vo_{k}.mp3")]
    f.append(f"[{i}:a]volume={c.gain(c.VOICE_LUFS, c.lufs(W / f'vo_{k}.mp3'))},adelay={int(s * 1000)}|{int(s * 1000)}[v{i}]")
    lab.append(f"[v{i}]")
f.append(f"{''.join(lab)}amix=inputs={len(lab)}:normalize=0,atrim=0:120.5[out]")
run(ins, f, T / "voice.wav")
ins, f, lab = [], [], []
for i, (k, s) in enumerate(c.SFX_AT):
    ins += ["-i", str(W / f"sfx_{k}.mp3")]
    f.append(f"[{i}:a]volume={c.gain(c.AMBIENCE_LUFS if k in ('city', 'crowd', 'church') else c.SFX_LUFS, c.lufs(W / f'sfx_{k}.mp3'))},adelay={int(s * 1000)}|{int(s * 1000)}[s{i}]")
    lab.append(f"[s{i}]")
f.append(f"{''.join(lab)}amix=inputs={len(lab)}:normalize=0,atrim=0:120.5[out]")
run(ins, f, T / "sfx.wav")

worst = 99
print(f"{'line':<10}{'voice dB':>9}{'music dB':>9}{'gap':>6}{'sfx dB':>8}")
for k, _, s in c.VO:
    e = s + c.dur(W / f"vo_{k}.mp3")
    v, mu, fx = rms(T / "voice.wav", s, e), rms(T / "music.wav", s, e), rms(T / "sfx.wav", s, e)
    worst = min(worst, v - mu)
    print(f"{k:<10}{v:>9.1f}{mu:>9.1f}{v - mu:>6.1f}{fx:>8.1f}")
print(f"music between lines (0:30-0:37): {rms(T / 'music.wav', 30, 37):.1f} dB · worst voice-over-music gap {worst:.1f} dB")
sil = subprocess.run(["ffmpeg", "-nostdin", "-i", str(T / "music.wav"), "-af", "silencedetect=n=-60dB:d=0.2", "-f", "null", "-"], capture_output=True, text=True).stderr
print("music gaps (silence > 0.2 s) start at:", re.findall(r"silence_start: ([\d.]+)", sil) or "none")
print(f"music 0.3-1 s: {rms(T / 'music.wav', 0.3, 1.0):.1f} dB · 14-16 s: {rms(T / 'music.wav', 14, 16):.1f} dB · 18-21 s: {rms(T / 'music.wav', 18, 21):.1f} dB")
print(f"final mix integrated loudness: {c.lufs(c.OUT / 'soundtrack.mp3'):.1f} LUFS")
