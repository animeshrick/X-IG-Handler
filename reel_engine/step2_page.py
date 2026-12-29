"""
Step 2: turn the storyboard and the timeline into one animated web page.

The page is plain HTML and CSS. Every moving thing is a CSS animation whose
start time (animation-delay) is the exact second it must happen in the video.
Step 3 then opens this page in headless Chrome and takes one picture per frame.

Usage:
    python step2_page.py storyboard.json <work_folder>

Reads:   <work_folder>/timeline.json   (made by step 1)
Writes:  <work_folder>/page.html
         <work_folder>/sound_cues.json  (when each sound effect must play)
"""

import html
import json
import sys
from pathlib import Path

from pygments import lex
from pygments.lexers import PythonLexer
from pygments.token import Token

EASE_POP = "cubic-bezier(.2,1.3,.4,1)"      # small overshoot, feels snappy
EASE_OUT = "cubic-bezier(.16,.84,.3,1)"     # fast start, soft landing
SCENE_ENTRANCES = ["sceneInZoom", "sceneInLeft", "sceneInUp"]

# Extra keyframes that are made while building (one per counting number).
extra_keyframes = []
# Sound effects to mix in later: {"time": seconds, "name": "pop", ...}
sound_cues = []


# ---------------------------------------------------------------- helpers

def animation(name, start, duration, easing=EASE_OUT, fill="both", repeat=1):
    """One CSS animation value. 'start' is the second in the video."""
    return f"{name} {duration:.3f}s {easing} {start:.3f}s {repeat} {fill}"


def style(*animations, extra=""):
    """Build a style="..." attribute from a list of animations."""
    return f'style="animation:{",".join(animations)};{extra}"'


def add_sound(name, time, duration=None):
    cue = {"name": name, "time": round(time, 3)}
    if duration is not None:
        cue["duration"] = round(duration, 3)
    sound_cues.append(cue)


def counting_number(target_number, start, duration, easing="linear"):
    """A number that counts from 0 up to target_number."""
    keyframes_name = f"count{len(extra_keyframes)}"
    extra_keyframes.append(
        f"@keyframes {keyframes_name} {{ from {{ --value: 0 }} to {{ --value: {int(target_number)} }} }}"
    )
    return f'<span class="counter" {style(animation(keyframes_name, start, duration, easing))}></span>'


def highlighted_text(text, sweep_start):
    """Turn 'a *b* c' into 'a <highlight>b</highlight> c' with a colour sweep."""
    pieces = text.split("*")
    result = ""
    for piece_index, piece in enumerate(pieces):
        if piece_index % 2 == 1:
            result += f'<span class="highlight" {style(animation("sweep", sweep_start, 0.45))}>{html.escape(piece)}</span>'
        else:
            result += html.escape(piece)
    return result


def slam_words(text, start, gap=0.07):
    """Each word flies in one after another."""
    result = ""
    for word_index, word in enumerate(text.split()):
        word_start = start + word_index * gap
        result += f'<span class="slam-word" {style(animation("slamIn", word_start, 0.32))}>{html.escape(word)}</span> '
    return result


def hex_to_rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return ",".join(str(int(hex_color[position:position + 2], 16)) for position in (0, 2, 4))


# ---------------------------------------------------------------- scenes

def build_hook_scene(scene, scene_timeline):
    first_beat, second_beat = scene_timeline["beats"][0], scene_timeline["beats"][1]
    parts_html = ""

    for part in scene["parts"]:
        word_index = min(part.get("at_word", 0), len(first_beat["words"]) - 1)
        part_start = first_beat["words"][word_index]["start"]
        if word_index == 0:
            part_start = -0.6   # already in place on the very first frame

        if "number" in part:
            count_duration = 0.75
            parts_html += (
                f'<div class="hook-number" {style(animation("slamIn", part_start, 0.3), animation("shake", part_start + count_duration, 0.4, "linear", "none"))}>'
                f'{counting_number(part["number"], part_start, count_duration, EASE_OUT)}'
                f'<span class="hook-unit">{html.escape(part["unit"])}</span></div>'
                f'<div class="hook-waiting" {style(animation("fadeUp", part_start + 0.15, 0.3))}>'
                f'<span class="spinner" {style(animation("spin", part_start, 6.0, "linear"))}></span>still waiting...</div>'
            )
            add_sound("thud", part_start + count_duration)
        else:
            parts_html += f'<div class="hook-line">{slam_words(part["text"], part_start)}</div>'
            add_sound("pop", part_start)

    payoff_start = second_beat["start"] - 0.05
    add_sound("whoosh", payoff_start - 0.1)
    add_sound("ding", payoff_start + 0.3)

    return (
        f'<div class="hook-problem" {style(animation("hookOut", payoff_start - 0.2, 0.25, "ease-in", "forwards"))}>{parts_html}</div>'
        f'<div class="hook-payoff" {style(animation("slamIn", payoff_start, 0.35))}>'
        f'{highlighted_text(scene["payoff"], payoff_start + 0.3)}</div>'
    )


def build_flow_scene(scene, scene_timeline):
    beats = scene_timeline["beats"]
    steps = scene["steps"]
    card_height, card_gap, first_card_top = 156, 78, 150

    # 1. Work out when every step appears. A "stall" step is the slow one:
    #    it shows a timer, and the steps after it wait until the timer is done.
    appear_times = {}
    stall_window = None
    for beat_index, beat in enumerate(beats):
        steps_in_beat = [index for index, step in enumerate(steps) if step["beat"] == beat_index]
        beat_duration = beat["end"] - beat["start"]
        stall_position = next((position for position, index in enumerate(steps_in_beat) if steps[index].get("stall")), None)

        for position, step_index in enumerate(steps_in_beat):
            if stall_position is None:
                appear_times[step_index] = beat["start"] + beat_duration * 0.8 * position / len(steps_in_beat)
            elif position < stall_position:
                appear_times[step_index] = beat["start"] + beat_duration * 0.15 * position / stall_position
            elif position == stall_position:
                appear_times[step_index] = beat["start"] + (beat_duration * 0.15 if stall_position > 0 else 0.0)
                stall_window = (appear_times[step_index] + 0.35, beat["end"] - 0.85)
            else:
                appear_times[step_index] = stall_window[1] + 0.12 * (position - stall_position)

    # 2. Draw the cards, the round markers and the rail that joins them.
    result = '<div class="flow">'
    for step_index, step in enumerate(steps):
        card_top = first_card_top + step_index * (card_height + card_gap)
        appear = appear_times[step_index]
        tone = step.get("tone", "plain")
        add_sound("pop", appear)

        note_html = html.escape(step.get("note", ""))
        timer_html = ""
        card_animations = [animation("popIn", appear, 0.4, EASE_POP)]

        if step.get("stall"):
            stall_start, stall_end = stall_window
            stall_duration = stall_end - stall_start
            note_html = f'{counting_number(step["number"], stall_start, stall_duration)} {html.escape(step["unit"])}'
            timer_html = f'<div class="flow-timer"><div class="flow-timer-fill" {style(animation("growX", stall_start, stall_duration, "linear"))}></div></div>'
            card_animations.append(animation("pulseBad", stall_start, 0.6, "ease-in-out", "none", repeat=max(int(stall_duration / 0.6), 1)))
            add_sound("buzz", stall_start)
            tick_time = stall_start + 0.45
            while tick_time < stall_end - 0.2:
                add_sound("tick", tick_time)
                tick_time += 0.45

        result += (
            f'<div class="flow-marker tone-{tone}" {style(animation("popIn", appear, 0.35, EASE_POP), extra=f"top:{card_top + card_height // 2 - 20}px")}></div>'
            f'<div class="flow-card tone-{tone}" {style(*card_animations, extra=f"top:{card_top}px;height:{card_height}px")}>'
            f'<div class="flow-label">{html.escape(step["label"])}</div>'
            f'<div class="flow-note">{note_html}</div>{timer_html}</div>'
        )

        # Rail piece from this marker down to the next one.
        if step_index + 1 < len(steps):
            next_appear = appear_times[step_index + 1]
            if step.get("stall"):
                rail_start, rail_duration, rail_tone = stall_window[0], stall_window[1] - stall_window[0], "bad"
            else:
                rail_duration, rail_tone = min(0.3, max(next_appear - appear, 0.1)), "plain"
                rail_start = next_appear - rail_duration
            rail_top = card_top + card_height // 2
            result += (
                f'<div class="flow-rail tone-{rail_tone}" '
                f'{style(animation("growY", rail_start, rail_duration, "linear"), extra=f"top:{rail_top}px;height:{card_height + card_gap}px")}></div>'
            )

    return result + "</div>"


def token_css_class(token_type):
    """Which colour a piece of code gets."""
    if token_type in Token.Comment:
        return "tok-comment"
    if token_type in Token.Literal.String:
        return "tok-string"
    if token_type in Token.Literal.Number:
        return "tok-number"
    if token_type in Token.Name.Decorator:
        return "tok-decorator"
    if token_type in Token.Name.Function:
        return "tok-function"
    if token_type in Token.Keyword:
        return "tok-keyword"
    if token_type in Token.Name.Class or token_type in Token.Name.Builtin:
        return "tok-class"
    return "tok-plain"


def build_code_scene(scene, scene_timeline):
    beats = scene_timeline["beats"]
    lines = scene["lines"]
    callout = scene["callout"]
    callout_start = beats[callout["beat"]]["start"] + 0.1
    type_everything = scene["typing"] == "all"

    typing_start = beats[0]["start"] + (0.1 if type_everything else 0.3)
    typing_end = min(beats[0]["end"] + 0.2, callout_start - 0.1)

    def is_typed(line):
        return type_everything or line.get("mark") is not None

    # Leading spaces appear instantly, only real characters are "typed".
    typed_character_count = sum(len(line["text"].strip()) for line in lines if is_typed(line))
    seconds_per_character = (typing_end - typing_start) / max(typed_character_count, 1)
    add_sound("typing", typing_start, typing_end - typing_start)

    lines_html = ""
    characters_done = 0
    for line_number, line in enumerate(lines, start=1):
        mark = line.get("mark")
        line_typed = is_typed(line)
        line_start = typing_start + characters_done * seconds_per_character
        code_html = ""

        for token_type, token_text in lex(line["text"], PythonLexer()):
            token_text = token_text.replace("\n", "")
            css_class = token_css_class(token_type)
            if not line_typed:
                code_html += f'<span class="{css_class}">{html.escape(token_text)}</span>'
                continue
            for character in token_text:
                if character == " ":
                    code_html += " "
                    continue
                character_start = typing_start + characters_done * seconds_per_character
                code_html += f'<span class="{css_class} typed" {style(animation("charOn", character_start, 0.22, "linear"))}>{html.escape(character)}</span>'
                characters_done += 1

        mark_html = ""
        line_animations = ""
        if mark == "bad":
            # The red mark arrives together with the callout.
            mark_html = f'<span class="line-mark tone-bad" {style(animation("growX", callout_start, 0.35))}></span>'
            line_animations = style(animation("shake", callout_start + 0.3, 0.4, "linear", "none"))
        elif mark == "good":
            mark_html = f'<span class="line-mark tone-good" {style(animation("growX", line_start, 0.3))}></span>'

        dim_class = "" if (line_typed or type_everything) else " dim"
        lines_html += (
            f'<div class="code-line{dim_class}" {line_animations}>{mark_html}'
            f'<span class="line-number">{line_number}</span><span class="line-code">{code_html}</span></div>'
        )

    add_sound("buzz" if callout["tone"] == "bad" else "ding", callout_start)
    scene_start = scene_timeline["start"]
    return (
        f'<div class="centered"><div class="editor" {style(animation("popIn", scene_start + 0.05, 0.4, EASE_POP))}>'
        f'<div class="editor-bar"><span class="dot dot-red"></span><span class="dot dot-yellow"></span><span class="dot dot-green"></span>'
        f'<span class="editor-file">{html.escape(scene["filename"])}</span></div>'
        f'<div class="editor-body">{lines_html}</div></div>'
        f'<div class="callout tone-{callout["tone"]}" {style(animation("popIn", callout_start, 0.4, EASE_POP))}>{html.escape(callout["text"])}</div></div>'
    )


def build_compare_scene(scene, scene_timeline):
    beat = scene_timeline["beats"][0]
    before, after = scene["before"], scene["after"]
    race_start = beat["start"] + 0.15
    before_duration = min(2.6, (beat["end"] - beat["start"]) * 0.55)
    after_duration = max(0.12, before_duration * after["number"] / before["number"])
    after_width_percent = max(100 * after["number"] / before["number"], 2.5)

    add_sound("ding", race_start + after_duration)
    add_sound("thud", race_start + before_duration)
    stamp_start = race_start + before_duration + 0.2
    add_sound("pop", stamp_start)

    def row(side, tone, duration, width_percent, row_start):
        finish = race_start + duration
        return (
            f'<div class="compare-row tone-{tone}" {style(animation("fadeUp", row_start, 0.35))}>'
            f'<div class="compare-label">{html.escape(side["label"])}</div>'
            f'<div class="compare-value" {style(animation("bump", finish, 0.3, EASE_POP, "none"))}>'
            f'{counting_number(side["number"], race_start, duration)}<span class="compare-unit">{html.escape(side["unit"])}</span></div>'
            f'<div class="compare-track"><div class="compare-fill" '
            f'{style(animation("growX", race_start, duration, "linear"), extra=f"width:{width_percent:.1f}%")}></div></div></div>'
        )

    scene_start = scene_timeline["start"]
    return (
        '<div class="compare">'
        + row(before, "bad", before_duration, 100, scene_start + 0.05)
        + row(after, "good", after_duration, after_width_percent, scene_start + 0.12)
        + f'<div class="stamp" {style(animation("stampIn", stamp_start, 0.35, EASE_POP))}>{html.escape(scene["stamp"])}</div></div>'
    )


def countdown_block(start, digit_count, seconds_per_digit, position_style=""):
    """A ring that drains while 3, 2, 1 is shown. One tick sound per digit."""
    digits_html = ""
    for digit_index in range(digit_count):
        digit_start = start + digit_index * seconds_per_digit
        add_sound("tick", digit_start)
        digits_html += f'<span class="countdown-digit" {style(animation("digitShow", digit_start, seconds_per_digit, "linear", "none"))}>{digit_count - digit_index}</span>'
    countdown_end = start + digit_count * seconds_per_digit
    return (
        f'<div class="countdown" {style(animation("popIn", start - 0.1, 0.3, EASE_POP), animation("fadeOut", countdown_end - 0.05, 0.15, "linear", "forwards"), extra=position_style)}>'
        f'<svg viewBox="0 0 200 200"><circle class="countdown-track" cx="100" cy="100" r="86"/>'
        f'<circle class="countdown-ring" cx="100" cy="100" r="86" {style(animation("ringDrain", start, seconds_per_digit, "linear", "both", repeat=digit_count))}/></svg>'
        f'{digits_html}</div>'
    )


def coloured_code(text):
    """One line of code with syntax colours (no typing effect)."""
    result = ""
    for token_type, token_text in lex(text, PythonLexer()):
        result += f'<span class="{token_css_class(token_type)}">{html.escape(token_text.replace(chr(10), ""))}</span>'
    return result


def build_challenge_scene(scene, scene_timeline):
    """
    The opening: the viewer gets a job in the first second.
    Code is on screen at once, a countdown runs, then the answer is shown.
    """
    ask_beat, reveal_beat = scene_timeline["beats"]
    digit_count, seconds_per_digit = scene["countdown_digits"], scene["seconds_per_digit"]
    countdown_start = ask_beat["end"] + 0.1
    countdown_duration = digit_count * seconds_per_digit
    reveal_start = reveal_beat["start"]
    reveal_duration = reveal_beat["end"] - reveal_beat["start"]

    lines_html = ""
    for line_number, line in enumerate(scene["lines"], start=1):
        mark_html, line_animations = "", ""
        if line.get("mark") == "bad":
            mark_html = f'<span class="line-mark tone-bad" {style(animation("growX", reveal_start, 0.3))}></span>'
            line_animations = style(animation("shake", reveal_start + 0.25, 0.4, "linear", "none"))
        lines_html += (
            f'<div class="code-line" {line_animations}>{mark_html}'
            f'<span class="line-number">{line_number}</span><span class="line-code">{coloured_code(line["text"])}</span></div>'
        )

    # A light bar that runs over the code while the viewer is searching.
    scan_distance = (len(scene["lines"]) - 1) * 80
    scanner_html = f'<div class="scanner" {style(animation("scan", countdown_start, countdown_duration, "ease-in-out", "none"), extra=f"--scan-distance:{scan_distance}px")}></div>'

    sub_word = ask_beat["words"][min(scene.get("sub_at_word", 0), len(ask_beat["words"]) - 1)]
    add_sound("thud", 0.02)
    add_sound("pop", sub_word["start"])
    add_sound("buzz", reveal_start)
    add_sound("thud", reveal_start + 0.05)
    teaser_start = reveal_start + reveal_duration * 0.6
    add_sound("pop", teaser_start)

    return (
        # The headline is already in place on the very first frame (good for the cover picture).
        f'<div class="challenge-headline" {style(animation("slamIn", -0.4, 0.32))}>{highlighted_text(scene["headline"], 0.15)}</div>'
        f'<div class="editor challenge-editor" {style(animation("popIn", 0.05, 0.4, EASE_POP))}>'
        f'<div class="editor-bar"><span class="dot dot-red"></span><span class="dot dot-yellow"></span><span class="dot dot-green"></span>'
        f'<span class="editor-file">{html.escape(scene["filename"])}</span></div>'
        f'<div class="editor-body">{scanner_html}{lines_html}</div></div>'
        f'<div class="challenge-row" {style(animation("hookOut", reveal_start - 0.15, 0.2, "ease-in", "forwards"))}>'
        f'{countdown_block(countdown_start, digit_count, seconds_per_digit)}'
        f'<div class="challenge-sub" {style(animation("slamIn", sub_word["start"], 0.3), animation("pulse", countdown_start, seconds_per_digit, "ease-in-out", "none", repeat=digit_count))}>{html.escape(scene["sub"])}</div></div>'
        f'<div class="challenge-reveal">'
        f'<div class="callout tone-bad" {style(animation("popIn", reveal_start + 0.05, 0.4, EASE_POP))}>{html.escape(scene["callout"])}</div><br>'
        f'<div class="teaser" {style(animation("popIn", teaser_start, 0.4, EASE_POP))}>{html.escape(scene["teaser"])}</div></div>'
        f'<div class="flash" {style(animation("flashOut", reveal_start, 0.35, "ease-out", "none"))}></div>'
    )


def build_quiz_scene(scene, scene_timeline):
    question_beat, options_beat, reveal_beat, ask_beat = scene_timeline["beats"]

    # The question appears word by word while it is spoken.
    question_words = scene["question"].split()
    reveal_words_start = question_beat["start"] + (question_beat["end"] - question_beat["start"]) * 0.2
    reveal_words_end = question_beat["end"] - 0.25
    question_html = ""
    for word_index, word in enumerate(question_words):
        word_start = reveal_words_start + (reveal_words_end - reveal_words_start) * word_index / len(question_words)
        question_html += f'<span class="slam-word" {style(animation("fadeUp", word_start, 0.25))}>{html.escape(word)}</span> '

    # Options slide in one by one. At the reveal the right one lights up, the others fade.
    answer_start = reveal_beat["start"] + 0.05
    options_html = ""
    options_duration = options_beat["end"] - options_beat["start"]
    for option_index, option_text in enumerate(scene["options"]):
        option_start = options_beat["start"] + options_duration * option_index / len(scene["options"])
        add_sound("pop", option_start)
        is_right = option_index == scene["answer_index"]
        result_animation = animation("optionRight" if is_right else "optionWrong", answer_start, 0.3, EASE_POP, "forwards")
        options_html += (
            f'<div class="quiz-option" {style(animation("slideInLeft", option_start, 0.4, EASE_POP), result_animation)}>'
            f'<span class="quiz-letter">{"ABCD"[option_index]}</span>{html.escape(option_text)}</div>'
        )

    # Countdown in the silent gap after the options.
    countdown_html = countdown_block(options_beat["end"] + 0.1, scene["countdown_digits"], scene["seconds_per_digit"])

    add_sound("ding", answer_start)
    explain_start = reveal_beat["start"] + (reveal_beat["end"] - reveal_beat["start"]) * 0.22
    explain_html = f'<div class="quiz-explain" {style(animation("popIn", explain_start, 0.4, EASE_POP))}>{html.escape(scene["explanation"])}</div>'

    ask_start = ask_beat["start"] - 0.05
    add_sound("pop", ask_start)
    ask_html = f'<div class="quiz-ask" {style(animation("slamIn", ask_start, 0.35), animation("pulse", ask_start + 0.4, 0.7, "ease-in-out", "none", repeat=3))}>{html.escape(scene["ask"])}</div>'

    return f'<div class="quiz-question">{question_html}</div><div class="quiz-options">{options_html}</div>{countdown_html}{explain_html}{ask_html}'


def build_cta_scene(scene, scene_timeline, brand):
    beat = scene_timeline["beats"][0]
    beat_duration = beat["end"] - beat["start"]
    press_start = beat["start"] + beat_duration * 0.5
    add_sound("pop", press_start)
    add_sound("ding", press_start + 0.12)

    return (
        f'<div class="cta-headline" {style(animation("slamIn", beat["start"], 0.35))}>{highlighted_text(scene["headline"], beat["start"] + 0.35)}</div>'
        f'<div class="follow-card" {style(animation("popIn", beat["start"] + 0.3, 0.4, EASE_POP))}>'
        f'<span class="follow-avatar">{html.escape(brand["handle"][1].upper())}</span>'
        f'<span class="follow-handle">{html.escape(brand["handle"])}</span>'
        f'<span class="follow-button" {style(animation("press", press_start, 0.3, EASE_POP, "none"), animation("buttonDone", press_start + 0.12, 0.2, "linear", "forwards"))}>'
        f'<span class="follow-before" {style(animation("fadeOut", press_start + 0.12, 0.1, "linear", "forwards"))}>Follow</span>'
        f'<span class="follow-after" {style(animation("fadeIn", press_start + 0.18, 0.15, "linear"))}>Following</span></span></div>'
        f'<div class="cta-sub" {style(animation("fadeUp", beat["start"] + beat_duration * 0.7, 0.35))}><span class="share-icon"></span>{html.escape(scene["sub"])}</div>'
    )


# ---------------------------------------------------------------- captions

def build_captions(timeline):
    """Small groups of 1 to 3 words, shown exactly while they are spoken."""
    result = ""
    for scene_timeline in timeline["scenes"]:
        for beat in scene_timeline["beats"]:
            groups, current_group = [], []
            for word in beat["words"]:
                current_group.append(word)
                letters_in_group = sum(len(item["text"]) for item in current_group)
                ends_phrase = word["text"][-1] in ",.?!:;"
                if len(current_group) == 3 or letters_in_group >= 15 or ends_phrase:
                    groups.append(current_group)
                    current_group = []
            if current_group:
                groups.append(current_group)

            for group_index, group in enumerate(groups):
                group_start = group[0]["start"]
                is_last_group = group_index == len(groups) - 1
                group_end = beat["end"] + 0.08 if is_last_group else groups[group_index + 1][0]["start"]
                words_html = ""
                for word in group:
                    words_html += (
                        f'<span class="caption-word" {style(animation("wordHot", word["start"], word["end"] - word["start"], "linear", "none"))}>'
                        f'{html.escape(word["text"])}</span> '
                    )
                result += f'<div class="caption" {style(animation("captionShow", group_start, group_end - group_start, "linear", "none"))}>{words_html}</div>'
    return result


# ---------------------------------------------------------------- page

STYLE_SHEET = """
@font-face { font-family: "Inter"; font-weight: 500; src: url("FONT_FOLDER/inter-latin-500-normal.woff2"); }
@font-face { font-family: "Inter"; font-weight: 700; src: url("FONT_FOLDER/inter-latin-700-normal.woff2"); }
@font-face { font-family: "Inter"; font-weight: 800; src: url("FONT_FOLDER/inter-latin-800-normal.woff2"); }
@font-face { font-family: "Inter"; font-weight: 900; src: url("FONT_FOLDER/inter-latin-900-normal.woff2"); }
@font-face { font-family: "JetBrains Mono"; font-weight: 500; src: url("FONT_FOLDER/jetbrains-mono-latin-500-normal.woff2"); }
@font-face { font-family: "JetBrains Mono"; font-weight: 700; src: url("FONT_FOLDER/jetbrains-mono-latin-700-normal.woff2"); }

@property --value { syntax: "<integer>"; initial-value: 0; inherits: false; }

:root { --accent: ACCENT_HEX; --accent-rgb: ACCENT_RGB; --bad: #FF4D6D; --text: #F3F6FB; --muted: #8E9AB3; --card: #111828; --line: #25304A; }
* { box-sizing: border-box; margin: 0; padding: 0; }
body { background: #000; }
#frame { position: relative; width: 1080px; height: 1920px; overflow: hidden; background: #080C17; color: var(--text); font-family: "Inter", sans-serif; }

/* moving background, brand bar, progress bar */
.blob { position: absolute; width: 1400px; height: 1400px; border-radius: 50%; }
.blob-a { left: -560px; top: -380px; background: radial-gradient(circle, rgba(var(--accent-rgb), .26) 0%, rgba(var(--accent-rgb), 0) 62%); }
.blob-b { right: -640px; top: 620px; background: radial-gradient(circle, rgba(118, 92, 255, .30) 0%, rgba(118, 92, 255, 0) 62%); }
.grid { position: absolute; inset: -200px 0; background-image: linear-gradient(rgba(255,255,255,.04) 2px, transparent 2px), linear-gradient(90deg, rgba(255,255,255,.04) 2px, transparent 2px); background-size: 90px 90px; }
.progress { position: absolute; left: 0; top: 0; width: 100%; height: 12px; background: rgba(255,255,255,.08); }
.progress-fill { width: 100%; height: 100%; background: var(--accent); transform-origin: left; }
.brand-bar { position: absolute; left: 70px; right: 70px; top: 150px; display: flex; justify-content: space-between; align-items: center; font-weight: 700; font-size: 30px; }
.brand-handle { color: var(--muted); }
.brand-tag { color: #07110D; background: var(--accent); padding: 8px 22px; border-radius: 999px; }

/* every scene sits in the middle safe area (clear of the Instagram buttons) */
.scene { position: absolute; left: 70px; top: 250px; width: 940px; height: 1130px; opacity: 0; }
.centered { position: absolute; left: 0; right: 0; top: 60px; bottom: 0; display: flex; flex-direction: column; justify-content: center; align-items: flex-start; }
.kicker { display: flex; align-items: center; gap: 16px; font-weight: 800; font-size: 30px; letter-spacing: .16em; text-transform: uppercase; color: var(--accent); }
.kicker::before { content: ""; width: 44px; height: 6px; border-radius: 3px; background: var(--accent); }
.slam-word { display: inline-block; }
.highlight { display: inline-block; white-space: nowrap; background: linear-gradient(var(--accent), var(--accent)) no-repeat left 88% / 0% 34%; padding: 0 6px; }
.counter { counter-reset: value var(--value); font-variant-numeric: tabular-nums; }
.counter::after { content: counter(value); }

/* hook */
.hook-problem, .hook-payoff { position: absolute; left: 0; right: 0; top: 200px; }
.hook-line { font-weight: 900; font-size: 106px; line-height: 1.04; letter-spacing: -.035em; }
.hook-number { font-weight: 900; font-size: 300px; line-height: 1; letter-spacing: -.05em; color: var(--bad); margin: 10px 0 0 -8px; }
.hook-unit { font-size: 120px; margin-left: 14px; letter-spacing: -.02em; }
.hook-waiting { display: flex; align-items: center; gap: 18px; font-weight: 700; font-size: 44px; color: var(--muted); margin: 4px 0 26px; }
.spinner { width: 40px; height: 40px; border-radius: 50%; border: 7px solid rgba(255,255,255,.15); border-top-color: var(--bad); }
.hook-payoff { top: 360px; font-weight: 900; font-size: 136px; line-height: 1.05; letter-spacing: -.04em; }

/* flow diagram */
.flow { position: absolute; inset: 0; }
.flow-card { position: absolute; left: 96px; width: 844px; display: flex; align-items: center; justify-content: space-between; padding: 0 34px; border-radius: 26px; background: var(--card); border: 3px solid var(--line); overflow: hidden; }
.flow-label { font-weight: 800; font-size: 52px; letter-spacing: -.02em; }
.flow-note { font-family: "JetBrains Mono", monospace; font-weight: 700; font-size: 38px; color: var(--muted); }
.flow-card.tone-good .flow-note { color: var(--accent); }
.flow-card.tone-bad { border-color: rgba(255,77,109,.55); }
.flow-card.tone-bad .flow-note { color: var(--bad); }
.flow-timer { position: absolute; left: 0; bottom: 0; width: 100%; height: 12px; background: rgba(255,77,109,.18); }
.flow-timer-fill { width: 100%; height: 100%; background: var(--bad); transform-origin: left; }
.flow-marker { position: absolute; left: 10px; width: 40px; height: 40px; border-radius: 50%; background: #080C17; border: 7px solid var(--muted); z-index: 2; }
.flow-marker.tone-good { border-color: var(--accent); }
.flow-marker.tone-bad { border-color: var(--bad); }
.flow-rail { position: absolute; left: 26px; width: 8px; border-radius: 4px; background: var(--muted); transform-origin: top; }
.flow-rail.tone-bad { background: var(--bad); }

/* code editor */
.editor { width: 100%; border-radius: 28px; background: #0C1220; border: 3px solid var(--line); overflow: hidden; box-shadow: 0 40px 90px rgba(0,0,0,.45); }
.editor-bar { display: flex; align-items: center; gap: 12px; height: 86px; padding: 0 28px; background: #141C2E; }
.dot { width: 20px; height: 20px; border-radius: 50%; }
.dot-red { background: #FF5F57; } .dot-yellow { background: #FEBC2E; } .dot-green { background: #28C840; }
.editor-file { margin-left: 16px; font-family: "JetBrains Mono", monospace; font-weight: 500; font-size: 32px; color: var(--muted); }
.editor-body { padding: 24px 0; }
.code-line { position: relative; display: flex; height: 80px; align-items: center; font-family: "JetBrains Mono", monospace; font-weight: 500; font-size: 42px; white-space: pre; }
.code-line.dim { opacity: .5; }
.line-number { width: 64px; text-align: right; padding-right: 22px; color: #45526E; font-size: 28px; }
.line-code { position: relative; }
.line-mark { position: absolute; inset: 3px 0; transform-origin: left; border-left: 8px solid; }
.line-mark.tone-bad { background: rgba(255,77,109,.20); border-color: var(--bad); }
.line-mark.tone-good { background: rgba(var(--accent-rgb), .15); border-color: var(--accent); }
.typed { border-radius: 4px; }
.tok-plain { color: #E7ECF5; } .tok-keyword { color: #C792EA; } .tok-string { color: #C3E88D; } .tok-number { color: #F78C6C; }
.tok-decorator { color: #FFCB6B; } .tok-function { color: #82AAFF; } .tok-class { color: #7FDBCA; } .tok-comment { color: #7C89A6; font-style: italic; }
.callout { position: relative; display: inline-block; margin-top: 50px; padding: 24px 36px; border-radius: 22px; font-weight: 900; font-size: 58px; letter-spacing: -.02em; }
.callout::before { content: ""; position: absolute; left: 60px; top: -22px; border: 22px solid transparent; border-top: 0; }
.callout.tone-bad { background: var(--bad); color: #fff; } .callout.tone-bad::before { border-bottom-color: var(--bad); }
.callout.tone-good { background: var(--accent); color: #07110D; } .callout.tone-good::before { border-bottom-color: var(--accent); }

/* before / after race */
.compare { position: absolute; left: 0; right: 0; top: 60px; bottom: 0; display: flex; flex-direction: column; justify-content: center; }
.compare > .stamp { align-self: flex-start; }
.compare-row { margin-bottom: 56px; }
.compare-label { font-weight: 800; font-size: 40px; color: var(--muted); letter-spacing: .08em; text-transform: uppercase; }
.compare-value { font-weight: 900; font-size: 150px; line-height: 1.05; letter-spacing: -.04em; transform-origin: left center; }
.compare-unit { font-size: 64px; margin-left: 14px; letter-spacing: 0; }
.compare-track { height: 44px; border-radius: 22px; background: rgba(255,255,255,.07); overflow: hidden; }
.compare-fill { height: 100%; border-radius: 22px; transform-origin: left; }
.tone-bad .compare-value { color: var(--bad); } .tone-bad .compare-fill { background: var(--bad); }
.tone-good .compare-value { color: var(--accent); } .tone-good .compare-fill { background: var(--accent); }
.stamp { display: inline-block; margin-top: 10px; padding: 16px 34px; border: 8px solid var(--accent); border-radius: 22px; font-weight: 900; font-size: 76px; letter-spacing: -.02em; color: var(--accent); background: rgba(var(--accent-rgb), .08); }

/* opening challenge */
.challenge-headline { margin-top: 34px; font-weight: 900; font-size: 84px; line-height: 1.06; letter-spacing: -.035em; }
.challenge-editor { margin-top: 38px; }
.editor-body { position: relative; }
.scanner { position: absolute; left: 0; right: 0; top: 24px; height: 80px; opacity: 0; background: rgba(var(--accent-rgb), .16); border-top: 4px solid var(--accent); border-bottom: 4px solid var(--accent); }
.challenge-row { display: flex; align-items: center; gap: 40px; margin-top: 40px; height: 200px; }
.challenge-row .countdown { position: relative; left: auto; top: auto; flex: none; }
.challenge-sub { font-weight: 900; font-size: 80px; line-height: 1; letter-spacing: -.035em; }
.challenge-reveal { position: absolute; left: 0; right: 0; top: 842px; }
.challenge-reveal .callout { margin-top: 0; }
.teaser { display: inline-block; margin-top: 26px; padding: 14px 30px; border-radius: 999px; border: 4px dashed var(--accent); color: var(--accent); font-weight: 800; font-size: 40px; }
.flash { position: absolute; left: -70px; top: -250px; width: 1080px; height: 1920px; background: var(--bad); opacity: 0; }

/* quiz */
.quiz-question { margin-top: 50px; font-weight: 800; font-size: 64px; line-height: 1.14; letter-spacing: -.025em; min-height: 230px; }
.quiz-option { display: flex; align-items: center; gap: 28px; height: 128px; margin-top: 26px; padding: 0 30px; border-radius: 26px; background: var(--card); border: 3px solid var(--line); font-weight: 800; font-size: 48px; letter-spacing: -.02em; }
.quiz-letter { display: flex; align-items: center; justify-content: center; width: 76px; height: 76px; border-radius: 50%; background: var(--accent); color: #07110D; font-weight: 900; font-size: 44px; }
.countdown { position: absolute; left: 370px; top: 800px; width: 200px; height: 200px; }
.countdown svg { position: absolute; inset: 0; transform: rotate(-90deg); }
.countdown-track { fill: none; stroke: rgba(255,255,255,.10); stroke-width: 16; }
.countdown-ring { fill: none; stroke: var(--accent); stroke-width: 16; stroke-linecap: round; stroke-dasharray: 541; }
.countdown-digit { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; font-weight: 900; font-size: 110px; opacity: 0; }
.quiz-explain { position: absolute; left: 0; right: 0; top: 700px; padding: 26px 32px; border-radius: 24px; background: rgba(var(--accent-rgb), .10); border: 3px solid var(--accent); font-weight: 700; font-size: 44px; line-height: 1.22; }
.quiz-ask { position: absolute; left: 0; right: 0; top: 950px; text-align: center; font-weight: 900; font-size: 84px; line-height: 1.04; letter-spacing: -.04em; color: var(--accent); }

/* call to action */
.cta-headline { margin-top: 190px; font-weight: 900; font-size: 118px; line-height: 1.05; letter-spacing: -.04em; }
.follow-card { display: flex; align-items: center; gap: 22px; margin-top: 70px; padding: 24px 28px; border-radius: 30px; background: var(--card); border: 3px solid var(--line); }
.follow-avatar { display: flex; align-items: center; justify-content: center; width: 96px; height: 96px; border-radius: 50%; background: linear-gradient(135deg, var(--accent), #765CFF); color: #07110D; font-weight: 900; font-size: 52px; }
.follow-handle { flex: 1; font-weight: 700; font-size: 36px; }
.follow-button { position: relative; width: 250px; height: 84px; border-radius: 18px; background: var(--accent); border: 3px solid var(--accent); color: #07110D; font-weight: 800; font-size: 36px; }
.follow-before, .follow-after { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; }
.cta-sub { display: flex; align-items: center; gap: 22px; margin-top: 56px; font-weight: 700; font-size: 48px; color: var(--muted); }
.share-icon { flex: none; width: 54px; height: 50px; background: var(--muted); clip-path: polygon(0 0, 100% 50%, 0 100%, 24% 50%); }

/* captions: below the scene, above the Instagram caption area */
.caption { position: absolute; left: 0; right: 0; top: 1412px; text-align: center; opacity: 0; font-weight: 900; font-size: 66px; letter-spacing: -.02em; }
.caption-word { display: inline-block; margin: 0 9px; text-shadow: 0 6px 0 rgba(0,0,0,.55), 0 0 28px rgba(0,0,0,.6); }

/* animations */
@keyframes sceneInZoom { from { opacity: 0; transform: scale(1.12); } to { opacity: 1; transform: none; } }
@keyframes sceneInLeft { from { opacity: 0; transform: translateX(160px); } to { opacity: 1; transform: none; } }
@keyframes sceneInUp { from { opacity: 0; transform: translateY(160px); } to { opacity: 1; transform: none; } }
@keyframes sceneOut { from { opacity: 1; transform: none; } to { opacity: 0; transform: translateX(-140px) scale(.96); } }
@keyframes popIn { from { opacity: 0; transform: translateY(46px) scale(.86); } to { opacity: 1; transform: none; } }
@keyframes slamIn { from { opacity: 0; transform: scale(1.9); filter: blur(14px); } to { opacity: 1; transform: none; filter: blur(0); } }
@keyframes fadeUp { from { opacity: 0; transform: translateY(26px); } to { opacity: 1; transform: none; } }
@keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }
@keyframes fadeOut { from { opacity: 1; } to { opacity: 0; } }
@keyframes slideInLeft { from { opacity: 0; transform: translateX(-120px); } to { opacity: 1; transform: none; } }
@keyframes hookOut { to { opacity: 0; transform: translateY(-90px) scale(.9); } }
@keyframes growX { from { transform: scaleX(0); } to { transform: scaleX(1); } }
@keyframes growY { from { transform: scaleY(0); } to { transform: scaleY(1); } }
@keyframes sweep { to { background-size: 100% 34%; } }
@keyframes spin { to { transform: rotate(2880deg); } }
@keyframes shake { 0%, 100% { transform: none; } 15% { transform: translateX(-16px) rotate(-1deg); } 30% { transform: translateX(14px) rotate(1deg); } 45% { transform: translateX(-10px); } 60% { transform: translateX(8px); } 80% { transform: translateX(-4px); } }
@keyframes pulseBad { 50% { box-shadow: 0 0 0 10px rgba(255,77,109,.22); border-color: var(--bad); } }
@keyframes bump { 40% { transform: scale(1.12); } }
@keyframes pulse { 50% { transform: scale(1.07); } }
@keyframes wiggle { 25% { transform: rotate(-1.6deg) scale(1.03); } 75% { transform: rotate(1.6deg) scale(1.03); } }
@keyframes stampIn { from { opacity: 0; transform: scale(2.4) rotate(-14deg); } to { opacity: 1; transform: rotate(-4deg); } }
@keyframes charOn { 0% { opacity: 0; background: rgba(255,255,255,.55); } 5% { opacity: 1; background: rgba(255,255,255,.55); } 100% { opacity: 1; background: transparent; } }
@keyframes digitShow { 0% { opacity: 0; transform: scale(1.5); } 12% { opacity: 1; transform: none; } 85% { opacity: 1; } 100% { opacity: 0; transform: scale(.8); } }
@keyframes ringDrain { from { stroke-dashoffset: 0; } to { stroke-dashoffset: 541; } }
@keyframes scan { from { opacity: 1; transform: translateY(0); } to { opacity: 1; transform: translateY(var(--scan-distance)); } }
@keyframes flashOut { from { opacity: .32; } to { opacity: 0; } }
@keyframes optionRight { to { border-color: var(--accent); background: rgba(var(--accent-rgb), .18); transform: scale(1.03); } }
@keyframes optionWrong { to { opacity: .32; } }
@keyframes press { 40% { transform: scale(.9); } }
@keyframes buttonDone { to { background: transparent; color: var(--accent); } }
@keyframes captionShow { 0% { opacity: 0; transform: translateY(16px) scale(.92); } 12% { opacity: 1; transform: none; } 100% { opacity: 1; transform: none; } }
@keyframes wordHot { 0%, 100% { color: #FFE14D; transform: scale(1.06); } }
@keyframes driftA { 50% { transform: translate(300px, 420px); } 100% { transform: translate(90px, 820px); } }
@keyframes driftB { 50% { transform: translate(-320px, -360px); } 100% { transform: translate(-120px, -760px); } }
@keyframes gridMove { to { transform: translateY(-180px); } }
"""


def main():
    storyboard_path, work_folder = sys.argv[1], Path(sys.argv[2])
    storyboard = json.loads(Path(storyboard_path).read_text(encoding="utf-8"))
    timeline = json.loads((work_folder / "timeline.json").read_text(encoding="utf-8"))
    brand = storyboard["brand"]
    total_seconds = timeline["total_seconds"]

    scenes_html = ""
    last_scene_index = len(storyboard["scenes"]) - 1
    for scene_index, (scene, scene_timeline) in enumerate(zip(storyboard["scenes"], timeline["scenes"])):
        if scene["type"] == "hook":
            inner_html = build_hook_scene(scene, scene_timeline)
        elif scene["type"] == "challenge":
            inner_html = build_challenge_scene(scene, scene_timeline)
        elif scene["type"] == "flow":
            inner_html = build_flow_scene(scene, scene_timeline)
        elif scene["type"] == "code":
            inner_html = build_code_scene(scene, scene_timeline)
        elif scene["type"] == "compare":
            inner_html = build_compare_scene(scene, scene_timeline)
        elif scene["type"] == "quiz":
            inner_html = build_quiz_scene(scene, scene_timeline)
        elif scene["type"] == "cta":
            inner_html = build_cta_scene(scene, scene_timeline, brand)
        else:
            raise ValueError(f'Unknown scene type: {scene["type"]}')

        # Each scene comes in with a different move and leaves just before the next one.
        scene_start = -0.5 if scene_index == 0 else scene_timeline["start"] - 0.15
        scene_animations = [animation(SCENE_ENTRANCES[scene_index % len(SCENE_ENTRANCES)], scene_start, 0.4)]
        if scene_index != last_scene_index:
            scene_animations.append(animation("sceneOut", scene_timeline["end"] - 0.32, 0.25, "ease-in", "forwards"))
        if scene_index != 0:
            add_sound("whoosh", scene_start - 0.05)

        scenes_html += (
            f'<div class="scene" {style(*scene_animations)}>'
            f'<div class="kicker">{html.escape(scene["kicker"])}</div>{inner_html}</div>'
        )

    # The fonts are in the "fonts" folder next to this script.
    font_folder_address = (Path(__file__).parent / "fonts").resolve().as_uri()
    style_sheet = (
        STYLE_SHEET.replace("FONT_FOLDER", font_folder_address)
        .replace("ACCENT_HEX", brand["accent_color"])
        .replace("ACCENT_RGB", hex_to_rgb(brand["accent_color"]))
    )
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>{style_sheet}
{chr(10).join(extra_keyframes)}</style></head>
<body><div id="frame">
<div class="blob blob-a" {style(animation("driftA", 0, total_seconds, "linear"))}></div>
<div class="blob blob-b" {style(animation("driftB", 0, total_seconds, "linear"))}></div>
<div class="grid" {style(animation("gridMove", 0, total_seconds, "linear"))}></div>
<div class="progress"><div class="progress-fill" {style(animation("growX", 0, total_seconds, "linear"))}></div></div>
<div class="brand-bar"><span class="brand-handle">{html.escape(brand["handle"])}</span><span class="brand-tag">{html.escape(brand["topic_tag"])}</span></div>
{scenes_html}
{build_captions(timeline)}
</div></body></html>"""

    (work_folder / "page.html").write_text(page, encoding="utf-8")
    (work_folder / "sound_cues.json").write_text(json.dumps(sorted(sound_cues, key=lambda cue: cue["time"]), indent=1), encoding="utf-8")
    print(f"page.html written, {len(sound_cues)} sound cues, {total_seconds} s")


if __name__ == "__main__":
    main()
