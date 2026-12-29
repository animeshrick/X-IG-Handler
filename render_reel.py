"""
Make a vertical Instagram reel (1080x1920 MP4) from a script.
Only free and open-source tools are used. No API key is needed.

Steps:
  1. Kokoro (open-source text to speech) reads each scene and saves a WAV file.
  2. Pillow draws one caption slide (PNG image) for each scene.
  3. FFmpeg joins each slide with its voice, then joins all scenes into one MP4.

Usage:
  python render_reel.py <script.json> <models_folder> <output_folder>

Script format:
  {
    "voice": "af_heart",
    "scenes": [
      {"text": "words the voice says", "caption": "words shown on the slide"}
    ]
  }
  "caption" is optional. When it is missing, "text" is shown on the slide.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import soundfile
from kokoro_onnx import Kokoro
from PIL import Image, ImageDraw, ImageFont

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
FRAMES_PER_SECOND = 30
PAUSE_AFTER_SCENE_SECONDS = 0.35
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# The caption is drawn with the biggest font size that still fits on the slide.
CAPTION_FONT_SIZES = [84, 72, 62, 54]
CAPTION_MAXIMUM_WIDTH = VIDEO_WIDTH - 180
CAPTION_MAXIMUM_HEIGHT = 1100

# One background colour pair (top colour, bottom colour) per scene, used in turn.
BACKGROUND_COLOUR_PAIRS = [
    ((18, 24, 58), (64, 34, 110)),
    ((10, 48, 66), (16, 96, 104)),
    ((58, 20, 40), (120, 44, 60)),
    ((24, 30, 36), (60, 72, 88)),
]


def create_voice_file(kokoro_engine, spoken_text, voice_name, wav_path):
    """Turn the scene text into speech and return the length in seconds."""
    audio_samples, sample_rate = kokoro_engine.create(
        spoken_text, voice=voice_name, speed=1.0, lang="en-us"
    )
    soundfile.write(wav_path, audio_samples, sample_rate)
    return len(audio_samples) / sample_rate


def wrap_text_to_width(draw, text, font, maximum_width):
    """Break the text into lines that fit inside the slide width."""
    lines = []
    current_line = ""
    for word in text.split():
        candidate_line = (current_line + " " + word).strip()
        if draw.textlength(candidate_line, font=font) <= maximum_width:
            current_line = candidate_line
        else:
            if current_line:
                lines.append(current_line)
            current_line = word
    if current_line:
        lines.append(current_line)
    return lines


def choose_caption_layout(draw, caption_text):
    """Pick the biggest font size whose wrapped text fits in the caption area."""
    for font_size in CAPTION_FONT_SIZES:
        caption_font = ImageFont.truetype(FONT_PATH, font_size)
        line_height = round(font_size * 1.33)
        text_lines = wrap_text_to_width(draw, caption_text, caption_font, CAPTION_MAXIMUM_WIDTH)
        if line_height * len(text_lines) <= CAPTION_MAXIMUM_HEIGHT:
            break
    # If nothing fits, the smallest size from the last loop round is used.
    return caption_font, line_height, text_lines


def create_slide_image(caption_text, scene_number, total_scenes, image_path):
    """Draw one caption slide: gradient background, big text, progress dots."""
    top_colour, bottom_colour = BACKGROUND_COLOUR_PAIRS[
        (scene_number - 1) % len(BACKGROUND_COLOUR_PAIRS)
    ]

    # Vertical gradient: draw a 1 pixel wide strip, then stretch it sideways.
    gradient_strip = Image.new("RGB", (1, VIDEO_HEIGHT))
    for y_position in range(VIDEO_HEIGHT):
        blend = y_position / (VIDEO_HEIGHT - 1)
        pixel_colour = tuple(
            round(top_colour[channel] + (bottom_colour[channel] - top_colour[channel]) * blend)
            for channel in range(3)
        )
        gradient_strip.putpixel((0, y_position), pixel_colour)
    slide = gradient_strip.resize((VIDEO_WIDTH, VIDEO_HEIGHT))
    draw = ImageDraw.Draw(slide)

    # Caption text, centred on the slide.
    caption_font, line_height, text_lines = choose_caption_layout(draw, caption_text)
    text_block_height = line_height * len(text_lines)
    y_position = (VIDEO_HEIGHT - text_block_height) // 2
    for line in text_lines:
        line_width = draw.textlength(line, font=caption_font)
        x_position = (VIDEO_WIDTH - line_width) // 2
        # A dark copy slightly offset works as a simple shadow.
        draw.text((x_position + 4, y_position + 4), line, font=caption_font, fill=(0, 0, 0))
        draw.text((x_position, y_position), line, font=caption_font, fill=(255, 255, 255))
        y_position += line_height

    # Progress dots near the bottom show which scene we are on.
    dot_radius = 14
    dot_gap = 56
    dots_total_width = dot_gap * (total_scenes - 1)
    first_dot_x = (VIDEO_WIDTH - dots_total_width) // 2
    for dot_index in range(total_scenes):
        dot_x = first_dot_x + dot_index * dot_gap
        dot_colour = (255, 255, 255) if dot_index + 1 == scene_number else (150, 150, 170)
        draw.ellipse(
            (dot_x - dot_radius, 1640 - dot_radius, dot_x + dot_radius, 1640 + dot_radius),
            fill=dot_colour,
        )

    slide.save(image_path)


def create_scene_clip(image_path, wav_path, scene_seconds, clip_path):
    """Join one slide image with its voice into a short MP4 clip."""
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-loop", "1", "-framerate", str(FRAMES_PER_SECOND), "-i", str(image_path),
            "-i", str(wav_path),
            "-t", f"{scene_seconds:.2f}",
            # apad adds silence so the short pause after the voice is not cut off.
            "-af", "apad",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
            str(clip_path),
        ],
        check=True,
    )


def join_scene_clips(clip_paths, work_folder, final_video_path):
    """Join all scene clips into the final reel."""
    list_file_path = work_folder / "clips.txt"
    list_file_path.write_text(
        "".join(f"file '{clip_path.resolve()}'\n" for clip_path in clip_paths)
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "concat", "-safe", "0", "-i", str(list_file_path),
            "-c", "copy", "-movflags", "+faststart",
            str(final_video_path),
        ],
        check=True,
    )


def main():
    script_path = Path(sys.argv[1])
    models_folder = Path(sys.argv[2])
    output_folder = Path(sys.argv[3])
    work_folder = output_folder / "work"
    work_folder.mkdir(parents=True, exist_ok=True)

    reel_script = json.loads(script_path.read_text(encoding="utf-8"))
    scenes = reel_script["scenes"]
    voice_name = reel_script.get("voice", "af_heart")
    if not scenes:
        raise ValueError("The script has no scenes.")

    start_time = time.time()
    kokoro_engine = Kokoro(
        str(models_folder / "kokoro-v1.0.int8.onnx"),
        str(models_folder / "voices-v1.0.bin"),
    )

    clip_paths = []
    for scene_index, scene in enumerate(scenes, start=1):
        spoken_text = scene["text"]
        caption_text = scene.get("caption") or spoken_text

        wav_path = work_folder / f"scene_{scene_index}.wav"
        image_path = work_folder / f"scene_{scene_index}.png"
        clip_path = work_folder / f"scene_{scene_index}.mp4"

        voice_seconds = create_voice_file(kokoro_engine, spoken_text, voice_name, wav_path)
        create_slide_image(caption_text, scene_index, len(scenes), image_path)
        create_scene_clip(
            image_path, wav_path, voice_seconds + PAUSE_AFTER_SCENE_SECONDS, clip_path
        )
        clip_paths.append(clip_path)
        print(f"scene {scene_index}: {voice_seconds:.1f} seconds of voice")

    final_video_path = output_folder / "reel.mp4"
    join_scene_clips(clip_paths, work_folder, final_video_path)
    print(f"done in {time.time() - start_time:.0f} seconds: {final_video_path}")


if __name__ == "__main__":
    main()
