"""
Step 1: make the voice-over and the timeline.

Every "beat" in the storyboard is one short spoken sentence.
We make one voice clip per beat, so we know exactly when each beat
starts and ends. The pictures are later timed from these numbers,
which is what keeps voice, captions and animation in sync.

Usage:
    python step1_voice.py storyboard.json <models_folder> <work_folder>

Writes:
    <work_folder>/voice.wav       all beats joined, with short pauses
    <work_folder>/timeline.json   start and end time of every beat and word
"""

import json
import sys
from pathlib import Path

import numpy
import soundfile
from kokoro_onnx import Kokoro

PAUSE_BETWEEN_BEATS_SECONDS = 0.16
PAUSE_BETWEEN_SCENES_SECONDS = 0.38
LEAD_IN_SECONDS = 0.1
END_HOLD_SECONDS = 0.9
SILENCE_LEVEL = 0.012


def trim_silence(samples, sample_rate):
    """Cut the quiet part before and after the speech, keep a tiny margin."""
    loud_positions = numpy.where(numpy.abs(samples) > SILENCE_LEVEL)[0]
    if len(loud_positions) == 0:
        return samples
    margin = int(0.03 * sample_rate)
    first_loud = max(loud_positions[0] - margin, 0)
    last_loud = min(loud_positions[-1] + margin, len(samples))
    return samples[first_loud:last_loud]


def estimate_word_times(text, beat_start, beat_end):
    """
    Spread the words of one beat over the time of that beat.

    Longer words get more time, and a word that ends with punctuation
    gets a little extra for the natural pause after it.
    This is an estimate, but inside one short sentence it stays close.
    """
    words = text.split()
    weights = []
    for word in words:
        weight = len(word) + 1.5
        if word[-1] in ",.?!:;":
            weight += 3.0
        weights.append(weight)

    total_weight = sum(weights)
    beat_duration = beat_end - beat_start
    word_times = []
    current_time = beat_start
    for word, weight in zip(words, weights):
        word_duration = beat_duration * weight / total_weight
        word_times.append(
            {"text": word, "start": round(current_time, 3), "end": round(current_time + word_duration, 3)}
        )
        current_time += word_duration
    return word_times


def main():
    storyboard_path, models_folder, work_folder = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    work_folder.mkdir(parents=True, exist_ok=True)
    storyboard = json.loads(Path(storyboard_path).read_text(encoding="utf-8"))

    voice_engine = Kokoro(
        str(models_folder / "kokoro-v1.0.int8.onnx"),
        str(models_folder / "voices-v1.0.bin"),
    )

    sample_rate = 24000
    audio_parts = [numpy.zeros(int(LEAD_IN_SECONDS * sample_rate), dtype=numpy.float32)]
    current_time = LEAD_IN_SECONDS
    timeline_scenes = []

    for scene in storyboard["scenes"]:
        scene_start = current_time
        timeline_beats = []

        for beat in scene["beats"]:
            samples, sample_rate = voice_engine.create(
                beat["say"],
                voice=storyboard["voice"],
                speed=storyboard["voice_speed"],
                lang="en-us",
            )
            samples = trim_silence(samples.astype(numpy.float32), sample_rate)
            beat_duration = len(samples) / sample_rate
            beat_start = current_time
            beat_end = beat_start + beat_duration

            # The caption can be spelled differently from the spoken text
            # (for example "FastAPI" on screen, "Fast API" for the voice).
            caption_text = beat.get("caption", beat["say"])
            pause_after = PAUSE_BETWEEN_BEATS_SECONDS + beat.get("pause_after", 0.0)

            timeline_beats.append(
                {
                    "start": round(beat_start, 3),
                    "end": round(beat_end, 3),
                    "pause_after": pause_after,
                    "words": estimate_word_times(caption_text, beat_start, beat_end),
                }
            )
            audio_parts.append(samples)
            audio_parts.append(numpy.zeros(int(pause_after * sample_rate), dtype=numpy.float32))
            current_time = beat_end + pause_after

        audio_parts.append(numpy.zeros(int(PAUSE_BETWEEN_SCENES_SECONDS * sample_rate), dtype=numpy.float32))
        current_time += PAUSE_BETWEEN_SCENES_SECONDS
        timeline_scenes.append({"start": round(scene_start, 3), "end": round(current_time, 3), "beats": timeline_beats})

    audio_parts.append(numpy.zeros(int(END_HOLD_SECONDS * sample_rate), dtype=numpy.float32))
    total_seconds = current_time + END_HOLD_SECONDS
    timeline_scenes[-1]["end"] = round(total_seconds, 3)

    soundfile.write(str(work_folder / "voice.wav"), numpy.concatenate(audio_parts), sample_rate)
    timeline = {"sample_rate": sample_rate, "total_seconds": round(total_seconds, 3), "scenes": timeline_scenes}
    (work_folder / "timeline.json").write_text(json.dumps(timeline, indent=2), encoding="utf-8")

    for scene, timeline_scene in zip(storyboard["scenes"], timeline_scenes):
        print(f'{scene["type"]:8s} {timeline_scene["start"]:6.2f} -> {timeline_scene["end"]:6.2f}')
    print(f"total {total_seconds:.2f} s")


if __name__ == "__main__":
    main()
