"""
Step 3: record the animated page and add the sound.

1. Make the sound effects (they are generated here with maths, so no
   downloads and no licences), and mix them over the voice.
2. Open page.html in headless Chrome. For every video frame, move all
   CSS animations (and the icons and flying letters of the page script)
   to that exact time and take a picture.
3. FFmpeg joins the pictures and the sound into an MP4 for Reels.

Usage:
    python step3_video.py <work_folder> <output.mp4> [chrome_path]
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import numpy
import soundfile
from playwright.sync_api import sync_playwright

VIDEO_WIDTH, VIDEO_HEIGHT, FRAMES_PER_SECOND = 1080, 1920, 30
SOUND_VOLUMES = {"pop": 0.30, "tick": 0.22, "ding": 0.20, "thud": 0.34, "buzz": 0.16, "whoosh": 0.22, "typing": 0.10, "scribble": 0.20}


# ---------------------------------------------------------------- sound effects

def make_sound(name, sample_rate, duration=None, random_generator=None):
    """Return one sound effect as a numpy array (values between -1 and 1)."""
    if name == "pop":          # short falling blip
        times = numpy.arange(int(0.09 * sample_rate)) / sample_rate
        frequency = 620 * numpy.exp(-times * 14)
        return numpy.sin(2 * numpy.pi * numpy.cumsum(frequency) / sample_rate) * numpy.exp(-times * 45)
    if name == "tick":         # clock tick
        times = numpy.arange(int(0.05 * sample_rate)) / sample_rate
        return numpy.sin(2 * numpy.pi * 1700 * times) * numpy.exp(-times * 90)
    if name == "ding":         # soft bell
        times = numpy.arange(int(0.8 * sample_rate)) / sample_rate
        bell = numpy.sin(2 * numpy.pi * 1318.5 * times) + 0.5 * numpy.sin(2 * numpy.pi * 1975.5 * times) + 0.25 * numpy.sin(2 * numpy.pi * 2637 * times)
        return bell / 1.75 * numpy.exp(-times * 6)
    if name == "thud":         # low hit
        times = numpy.arange(int(0.35 * sample_rate)) / sample_rate
        frequency = 110 * numpy.exp(-times * 9) + 40
        return numpy.sin(2 * numpy.pi * numpy.cumsum(frequency) / sample_rate) * numpy.exp(-times * 12)
    if name == "buzz":         # short "wrong" tone
        times = numpy.arange(int(0.28 * sample_rate)) / sample_rate
        return numpy.sign(numpy.sin(2 * numpy.pi * 150 * times)) * numpy.exp(-times * 9) * 0.6
    if name == "whoosh":       # air swish for scene changes
        sample_count = int(0.4 * sample_rate)
        noise = random_generator.standard_normal(sample_count)
        smooth_noise = numpy.convolve(noise, numpy.ones(24) / 24, mode="same")
        envelope = numpy.sin(numpy.linspace(0, numpy.pi, sample_count)) ** 2
        return smooth_noise * envelope * 2.2
    if name == "typing":       # many tiny key clicks
        sample_count = int(duration * sample_rate)
        clicks = numpy.zeros(sample_count)
        click_length = int(0.012 * sample_rate)
        position = 0
        while position + click_length < sample_count:
            click = random_generator.standard_normal(click_length) * numpy.exp(-numpy.arange(click_length) / (click_length / 5))
            clicks[position:position + click_length] += click * random_generator.uniform(0.6, 1.0)
            position += int(random_generator.uniform(0.05, 0.10) * sample_rate)
        return clicks
    if name == "scribble":     # a pen drawing a quick mark: three short strokes of soft noise
        sample_count = int(0.5 * sample_rate)
        noise = random_generator.standard_normal(sample_count)
        soft_noise = numpy.convolve(noise, numpy.ones(10) / 10, mode="same")
        strokes = numpy.abs(numpy.sin(numpy.linspace(0, 3 * numpy.pi, sample_count))) ** 0.7
        fade = numpy.linspace(1.0, 0.5, sample_count)
        return soft_noise * strokes * fade * 1.6
    raise ValueError(f"Unknown sound: {name}")


def mix_audio(work_folder):
    """Voice + sound effects -> final_audio.wav"""
    voice, sample_rate = soundfile.read(str(work_folder / "voice.wav"), dtype="float32")
    sound_cues = json.loads((work_folder / "sound_cues.json").read_text(encoding="utf-8"))
    random_generator = numpy.random.default_rng(7)
    mixed = voice.copy()

    for cue in sound_cues:
        effect = make_sound(cue["name"], sample_rate, cue.get("duration"), random_generator) * SOUND_VOLUMES[cue["name"]]
        start_sample = max(int(cue["time"] * sample_rate), 0)
        end_sample = min(start_sample + len(effect), len(mixed))
        if end_sample > start_sample:
            mixed[start_sample:end_sample] += effect[: end_sample - start_sample].astype("float32")

    mixed = mixed / max(numpy.abs(mixed).max(), 1e-6) * 0.92
    audio_path = work_folder / "final_audio.wav"
    soundfile.write(str(audio_path), mixed, sample_rate)
    return audio_path


# ---------------------------------------------------------------- recording

def record_video(work_folder, audio_path, output_path, chrome_path):
    timeline = json.loads((work_folder / "timeline.json").read_text(encoding="utf-8"))
    frame_count = int(timeline["total_seconds"] * FRAMES_PER_SECOND)

    # FFmpeg reads the pictures from its standard input, one JPEG per frame.
    ffmpeg_process = subprocess.Popen(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "image2pipe", "-framerate", str(FRAMES_PER_SECOND), "-c:v", "mjpeg", "-i", "-",
            "-i", str(audio_path),
            # JPEG pictures use the full colour range. Phones expect the normal
            # video range, so convert it here or colours can look washed out.
            "-vf", "scale=in_range=full:out_range=limited,format=yuv420p",
            "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-color_range", "tv",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k",
            "-shortest", "-movflags", "+faststart", str(output_path),
        ],
        stdin=subprocess.PIPE,
    )

    with sync_playwright() as playwright:
        launch_options = {"args": ["--no-sandbox", "--force-color-profile=srgb", "--hide-scrollbars"]}
        if chrome_path:
            launch_options["executable_path"] = chrome_path
        browser = playwright.chromium.launch(**launch_options)
        page = browser.new_page(viewport={"width": VIDEO_WIDTH, "height": VIDEO_HEIGHT})
        page.goto((work_folder / "page.html").resolve().as_uri())
        # The page script loads the fonts, draws the hand-drawn marks and
        # prepares the icons and flying letters. Wait until it has finished.
        page.evaluate("window.pageReady")

        # Stop the clock: pause every animation, then we move them by hand.
        page.evaluate(
            """() => {
                window.allAnimations = document.getAnimations();
                window.allAnimations.forEach(animation => animation.pause());
                window.showTime = milliseconds => {
                    for (const animation of window.allAnimations) animation.currentTime = milliseconds;
                    window.seekExtras(milliseconds);
                };
            }"""
        )

        started = time.time()
        for frame_number in range(frame_count):
            page.evaluate("milliseconds => window.showTime(milliseconds)", frame_number * 1000 / FRAMES_PER_SECOND)
            ffmpeg_process.stdin.write(page.screenshot(type="jpeg", quality=95))
        browser.close()
        print(f"{frame_count} frames recorded in {time.time() - started:.0f} s")

    ffmpeg_process.stdin.close()
    ffmpeg_process.wait()


def main():
    work_folder, output_path = Path(sys.argv[1]), Path(sys.argv[2])
    chrome_path = sys.argv[3] if len(sys.argv) > 3 else None
    audio_path = mix_audio(work_folder)
    record_video(work_folder, audio_path, output_path, chrome_path)
    print(f"done: {output_path}")


if __name__ == "__main__":
    main()
