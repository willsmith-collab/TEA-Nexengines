"""One-time generation of The Exchange Alliance music bed, swooshes and outro swell (ElevenLabs)."""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from elevenlabs import ElevenLabs

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
OUT = ROOT / "static" / "audio"
client = ElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"])
SLUG = "exchange-alliance"


def save(name, chunks):
    data = b"".join(chunks)
    (OUT / f"{SLUG}-{name}.mp3").write_bytes(data)
    print(name, len(data), flush=True)


def sfx(name, text, secs, loop=False):
    save(name, client.text_to_sound_effects.convert(
        text=text, duration_seconds=secs, prompt_influence=0.6, loop=loop, output_format="mp3_44100_128"))


def music_bed():
    prompt = ("Soft, warm, inspirational instrumental background music: gentle felt piano melody over sustained "
              "string pads, hopeful and reverent, slow tempo around 70 BPM, no drums, no vocals, calm and steady "
              "dynamics suitable to sit quietly under a voice-over, seamless loop-friendly ending.")
    try:
        save("music-bed", client.music.compose(prompt=prompt, music_length_ms=120000, force_instrumental=True,
                                               output_format="mp3_44100_128"))
    except Exception as e:
        print("music API failed, falling back to SFX pad:", e, flush=True)
        sfx("music-bed", "Soft warm ambient pad, gentle piano notes and airy strings, calm inspirational, no drums", 30, loop=True)


which = sys.argv[1:] or ["bed", "swoosh", "outro"]
if "bed" in which:
    music_bed()
if "swoosh" in which:
    sfx("swoosh-out", "Soft airy cinematic whoosh swoosh passing by, smooth and subtle, no impact", 1.0)
    sfx("swoosh-in", "Soft gentle reverse whoosh swelling in with a light shimmer, subtle and elegant", 1.0)
if "outro" in which:
    sfx("outro-swell", "Epic cinematic finale: rising orchestral strings swell, choir pad, huge deep boom impact hit, "
                       "then a long bright golden shimmering tail fading out. Triumphant brand logo ending.", 9)
