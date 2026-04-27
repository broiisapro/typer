#!/usr/bin/env python3
"""
humantype.py — Simulate human typing via system-wide keystroke injection on macOS.
Requires: pip install pyautogui
Requires: Accessibility permissions for your terminal app in
          System Settings → Privacy & Security → Accessibility
"""

import sys
import time
import random
import argparse
import json
import urllib.request
import urllib.error
from typing import Optional

try:
    import pyautogui
except ImportError:
    print("Error: pyautogui is not installed. Run: pip install pyautogui", file=sys.stderr)
    sys.exit(1)

# Disable pyautogui's built-in pause; we control all timing manually.
pyautogui.PAUSE = 0
pyautogui.FAILSAFE = True

# ---------------------------------------------------------------------------
# QWERTY adjacency map — used to generate realistic adjacent-key typos
# ---------------------------------------------------------------------------
ADJACENCY: "dict[str, list[str]]" = {
    'q': ['w', 'a', '1', '2'],
    'w': ['q', 'e', 'a', 's', '2', '3'],
    'e': ['w', 'r', 's', 'd', '3', '4'],
    'r': ['e', 't', 'd', 'f', '4', '5'],
    't': ['r', 'y', 'f', 'g', '5', '6'],
    'y': ['t', 'u', 'g', 'h', '6', '7'],
    'u': ['y', 'i', 'h', 'j', '7', '8'],
    'i': ['u', 'o', 'j', 'k', '8', '9'],
    'o': ['i', 'p', 'k', 'l', '9', '0'],
    'p': ['o', 'l', '0', '-'],
    'a': ['q', 'w', 's', 'z'],
    's': ['a', 'w', 'e', 'd', 'z', 'x'],
    'd': ['s', 'e', 'r', 'f', 'x', 'c'],
    'f': ['d', 'r', 't', 'g', 'c', 'v'],
    'g': ['f', 't', 'y', 'h', 'v', 'b'],
    'h': ['g', 'y', 'u', 'j', 'b', 'n'],
    'j': ['h', 'u', 'i', 'k', 'n', 'm'],
    'k': ['j', 'i', 'o', 'l', 'm'],
    'l': ['k', 'o', 'p', ';'],
    'z': ['a', 's', 'x'],
    'x': ['z', 's', 'd', 'c'],
    'c': ['x', 'd', 'f', 'v'],
    'v': ['c', 'f', 'g', 'b'],
    'b': ['v', 'g', 'h', 'n'],
    'n': ['b', 'h', 'j', 'm'],
    'm': ['n', 'j', 'k', ','],
    ',': ['m', 'k', 'l', '.'],
    '.': [',', 'l', ';', '/'],
    ';': ['l', 'p', '.', '/'],
    '/': [';', '.'],
    '-': ['0', 'p', '='],
    '=': ['-', 'p'],
    '1': ['2', 'q'],
    '2': ['1', '3', 'q', 'w'],
    '3': ['2', '4', 'w', 'e'],
    '4': ['3', '5', 'e', 'r'],
    '5': ['4', '6', 'r', 't'],
    '6': ['5', '7', 't', 'y'],
    '7': ['6', '8', 'y', 'u'],
    '8': ['7', '9', 'u', 'i'],
    '9': ['8', '0', 'i', 'o'],
    '0': ['9', '-', 'o', 'p'],
}

# ---------------------------------------------------------------------------
# Ollama / AI drafting constants
# ---------------------------------------------------------------------------
OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "phi3:mini"

# Maps --drafts level to number of intermediate stages (final stage is always appended)
DRAFT_ITERATIONS: dict[str, int] = {
    "none":   0,
    "light":  2,
    "medium": 4,
    "heavy":  6,
}

# Short "muscle memory" words typed in bursts
FAST_WORDS = {"the", "and", "is", "a", "to", "of", "in", "it", "be", "as",
              "at", "so", "we", "he", "by", "or", "on", "do", "if", "me",
              "my", "up", "an", "go", "no", "us", "am"}

# Punctuation that induces post-char pauses
PAUSE_AFTER: dict[str, float] = {
    ',':  0.20,
    ';':  0.25,
    ':':  0.25,
    '.':  0.40,
    '!':  0.40,
    '?':  0.40,
    ')':  0.10,
    ']':  0.10,
    '}':  0.10,
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def wpm_to_cps(wpm: int) -> float:
    """Convert words-per-minute to characters-per-second (assuming 5 chars/word)."""
    return (wpm * 5) / 60.0


def char_delay(cps: float, rng: random.Random) -> float:
    """Base delay per character with gaussian noise."""
    base = 1.0 / cps
    noise = rng.gauss(0, base * 0.35)
    return max(0.01, base + noise)


def adjacent_key(ch: str, rng: random.Random) -> Optional[str]:
    """Return a random adjacent key for `ch`, or None if no adjacency defined."""
    key = ch.lower()
    neighbours = ADJACENCY.get(key)
    if not neighbours:
        return None
    typo = rng.choice(neighbours)
    # Preserve case
    return typo.upper() if ch.isupper() else typo


def type_char(ch: str) -> None:
    """Inject a single character via pyautogui."""
    if ch == '\n':
        pyautogui.press('enter')
    elif ch == '\t':
        pyautogui.press('tab')
    elif ch == '\b':
        pyautogui.press('backspace')
    else:
        # typewrite handles plain ASCII well; for anything else use write
        try:
            pyautogui.typewrite(ch, interval=0)
        except pyautogui.FailSafeException:
            raise
        except Exception:
            try:
                # Issue 10: wrap fallback in its own try/except
                pyautogui.write(ch, interval=0)
            except pyautogui.FailSafeException:
                raise
            except Exception:
                # Final fallback: clipboard-based paste for unsupported Unicode (macOS)
                try:
                    import subprocess
                    subprocess.run(
                        ['pbcopy'],
                        input=ch.encode('utf-8'),
                        check=True,
                        timeout=2,
                    )
                    time.sleep(0.05)
                    pyautogui.hotkey('command', 'v')
                except pyautogui.FailSafeException:
                    raise
                except Exception:
                    print(
                        f"\n[humantype] Warning: skipping unsupported character {ch!r}",
                        file=sys.stderr,
                    )


def check_accessibility() -> None:
    """
    Do a lightweight pyautogui call to surface accessibility errors early.
    On macOS, pyautogui will raise if the terminal lacks Accessibility permission.
    """
    try:
        pyautogui.position()
    except Exception as exc:
        msg = str(exc).lower()
        # Cover the various ways macOS/pyautogui surfaces this error
        access_keywords = ("accessibility", "permission", "axerror", "cgpost",
                           "not trusted", "assistive")
        if any(kw in msg for kw in access_keywords):
            print(
                "\n[humantype] Accessibility permission required.\n\n"
                "  System Settings → Privacy & Security → Accessibility\n\n"
                "Add your terminal app (Terminal, iTerm2, Warp, Hyper, etc.) to the\n"
                "list, then re-run humantype.py.\n",
                file=sys.stderr,
            )
            sys.exit(1)
        # Unknown error — re-raise so the user sees it
        raise


def countdown(seconds: int) -> None:
    for n in range(seconds, 0, -1):
        print(f"\rStarting in {n}...  ", end="", file=sys.stderr, flush=True)
        time.sleep(1)
    print("\r" + " " * 30 + "\r", end="", file=sys.stderr, flush=True)


def format_eta(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)}s"
    m, s = divmod(int(seconds), 60)
    return f"{m}m{s:02d}s"


# ---------------------------------------------------------------------------
# Core typing engine
# ---------------------------------------------------------------------------

def _type_word(
    word: str,
    cps: float,
    mistake_rate: float,
    dupe_rate: float,
    chaos: bool,
    no_mistakes: bool,
    rng: random.Random,
) -> None:
    """
    Type a single word with speed/mistake modifiers.
    Extracted helper used by type_text to avoid duplicating the word-typing logic.
    """
    word_lower = word.lower()

    # Speed modifier
    speed_mult = 1.0
    if word_lower in FAST_WORDS:
        speed_mult = rng.uniform(0.55, 0.75)   # fast burst
    elif len(word) >= 7:
        speed_mult = rng.uniform(1.15, 1.40)   # careful on long words
    if chaos:
        speed_mult *= rng.uniform(0.7, 1.5)

    effective_cps = cps / speed_mult

    # Thinking pause?
    if rng.random() < (0.06 if chaos else 0.03):
        time.sleep(rng.uniform(1.0, 3.0))

    make_typo = (
        not no_mistakes
        and rng.random() < mistake_rate
        and len(word) > 1
    )
    make_dupe = (
        not no_mistakes
        and not make_typo
        and rng.random() < dupe_rate
        and len(word) > 1
    )

    typo_pos = rng.randint(0, len(word) - 1) if make_typo else -1
    dupe_pos = rng.randint(0, len(word) - 1) if make_dupe else -1

    for wi, wch in enumerate(word):
        # First char: brief repositioning delay
        if wi == 0:
            delay = char_delay(effective_cps, rng) * rng.uniform(1.1, 1.4)
        else:
            delay = char_delay(effective_cps, rng)
        time.sleep(delay)

        # Duplicate character mistake
        if wi == dupe_pos:
            type_char(wch)  # correct char
            time.sleep(char_delay(effective_cps, rng) * rng.uniform(0.5, 1.0))
            type_char(wch)  # oops, again
            time.sleep(rng.uniform(0.10, 0.25))  # human notices
            type_char('\b')
            time.sleep(rng.uniform(0.05, 0.15))
            continue

        # Typo: wrong char then correction
        if wi == typo_pos:
            wrong = adjacent_key(wch, rng)
            if wrong and wrong != wch:
                type_char(wrong)
                time.sleep(rng.uniform(0.12, 0.30))  # human notices
                type_char('\b')
                time.sleep(rng.uniform(0.05, 0.18))
                type_char(wch)
                continue

        type_char(wch)


def type_text(
    text: str,
    wpm: int,
    mistake_rate: float,
    dupe_rate: float,
    chaos: bool,
    no_mistakes: bool,
    rng: random.Random,
    show_progress: bool = True,
) -> None:
    if chaos:
        mistake_rate = min(mistake_rate * 4, 0.30)
        dupe_rate = min(dupe_rate * 4, 0.08)

    cps = wpm_to_cps(wpm)

    # Split into "tokens": words and whitespace/punctuation runs
    # We track word index for progress reporting.
    words = text.split()
    total_words = len(words)
    # Rough time estimate (chars / cps)
    est_total = len(text) / cps
    start_ts = time.time()

    word_idx = 0
    i = 0  # char index into `text`
    chars = list(text)
    n = len(chars)

    # We process character by character but use word boundaries for
    # mistake injection and pauses.
    in_word = False
    word_buf: list[str] = []

    def flush_progress() -> None:
        if not show_progress:
            return
        elapsed = time.time() - start_ts
        remaining = max(0, est_total - elapsed)
        pct = min(100, int(elapsed / max(est_total, 1) * 100))
        msg = (
            f"\r[{pct:3d}%] word {word_idx}/{total_words}  "
            f"eta {format_eta(remaining)}   "
        )
        print(msg, end="", file=sys.stderr, flush=True)

    try:
        while i < n:
            ch = chars[i]

            # ---- word boundary tracking ----
            # Issue 2: word boundary tracking happens BEFORE paragraph-break
            # detection so that an in-progress word is always flushed first.
            is_alpha = ch.isalpha() or ch == "'"
            if is_alpha and not in_word:
                in_word = True
                word_buf = [ch]
            elif is_alpha and in_word:
                word_buf.append(ch)
            elif not is_alpha and in_word:
                # We just finished a word — flush it before handling current char
                in_word = False
                word = "".join(word_buf)
                word_buf = []
                word_idx += 1
                flush_progress()
                _type_word(word, cps, mistake_rate, dupe_rate, chaos, no_mistakes, rng)

            # ---- detect paragraph breaks (after potential word flush) ----
            if ch == '\n' and i + 1 < n and chars[i + 1] == '\n':
                type_char('\n')
                type_char('\n')
                i += 2
                pause = rng.uniform(1.0, 2.0)
                time.sleep(pause)
                continue

            # ---- type the current char (non-alpha, or alpha inside word) ----
            if not is_alpha:
                # Non-alpha: space, punctuation, newline, number, etc.
                delay = char_delay(cps, rng)

                if ch == ' ':
                    time.sleep(delay * rng.uniform(0.8, 1.2))
                    type_char(ch)
                    # micro-pause after word (the space)
                    time.sleep(rng.uniform(0.02, 0.08))
                elif ch in PAUSE_AFTER:
                    time.sleep(delay)
                    type_char(ch)
                    extra = PAUSE_AFTER[ch]
                    if chaos:
                        extra *= rng.uniform(0.5, 2.0)
                    time.sleep(extra + rng.gauss(0, extra * 0.15))
                elif ch == '\n':
                    time.sleep(delay)
                    type_char('\n')
                    time.sleep(rng.uniform(0.05, 0.15))
                else:
                    time.sleep(delay)
                    type_char(ch)
            elif in_word:
                # Alpha char inside a word that we haven't flushed yet —
                # will be handled when the word ends; skip double-typing.
                pass

            i += 1

        # Handle trailing word (text ends without trailing space/punct)
        if in_word and word_buf:
            word = "".join(word_buf)
            word_idx += 1
            flush_progress()
            _type_word(word, cps, mistake_rate, dupe_rate, chaos, no_mistakes, rng)

    except pyautogui.FailSafeException:
        print("\n[humantype] Failsafe triggered (mouse moved to corner). Stopping.", file=sys.stderr)
        sys.exit(0)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(0)

    if show_progress:
        print("\nDone.", file=sys.stderr)


# ---------------------------------------------------------------------------
# Ollama integration
# ---------------------------------------------------------------------------

def split_into_chunks(text: str) -> tuple[list[str], list[str]]:
    """
    Split text into sentence/phrase-level chunks for per-chunk drafting.
    Splits on '.', '!', '?', ';' followed by whitespace, preserving the
    delimiter with the chunk.

    Issue 8: returns (chunks, separators) so that the original whitespace
    between chunks (spaces, newlines, etc.) can be replayed faithfully.
    separators[i] is the whitespace that followed chunks[i] in the source.
    separators[-1] is always "".
    """
    import re
    # Capturing group preserves the separators in the result list.
    parts = re.split(r'((?<=[.!?;])\s+)', text)
    # parts alternates: chunk, sep, chunk, sep, ..., chunk
    chunks: list[str] = []
    separators: list[str] = []
    for idx in range(0, len(parts), 2):
        chunk = parts[idx].strip()
        sep = parts[idx + 1] if idx + 1 < len(parts) else ""
        if chunk:
            chunks.append(chunk)
            separators.append(sep)
    return chunks, separators


def _extract_json_array(text: str) -> Optional[str]:
    """
    Issue 7: scan for the first '[' and its matching ']' and return that
    substring. Returns None if no complete array is found.
    """
    start = text.find('[')
    if start == -1:
        return None
    depth = 0
    for i in range(start, len(text)):
        c = text[i]
        if c == '[':
            depth += 1
        elif c == ']':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def fetch_drafts(
    chunk: str,
    n_drafts: int,
    ollama_seed: Optional[int] = None,
    _attempt: int = 0,
) -> Optional[list[str]]:
    """
    Ask Ollama for n_drafts earlier rougher versions of chunk.
    Returns a list of draft strings (not including the final), or None on error.
    """
    prompt = (
        "You are helping simulate a human writer drafting a sentence. "
        "Given a final polished sentence, return earlier rougher versions "
        "the writer might have typed before arriving at it.\n\n"
        "Rules:\n"
        "- Return ONLY a JSON array of strings. No explanation, no markdown, no backticks.\n"
        "- Each draft MUST start with the exact same first 3-4 words as the final sentence.\n"
        "- Only vary the wording AFTER those first words — swap out verbs, adjectives, or phrases in the middle or end.\n"
        "- Drafts should get progressively closer to the final sentence.\n"
        "- Drafts should feel like real mid-thought attempts: slightly different word choices in the middle or end, getting refined toward the final.\n"
        "- Do NOT change the core meaning.\n"
        "- Do NOT reorder the opening words.\n"
        f"- Return exactly {n_drafts} drafts.\n\n"
        "Example final: \"In King Lear, Shakespeare demonstrates that blindness to true loyalty leads to self-destruction.\"\n"
        "Example output: [\n"
        "  \"In King Lear, Shakespeare shows that ignoring real loyalty can lead to a person's ruin.\",\n"
        "  \"In King Lear, Shakespeare illustrates that failing to see true loyalty leads to self-destruction.\"\n"
        "]\n\n"
        f"Final sentence: \"{chunk}\"\n\n"
        f"Return only the JSON array of {n_drafts} strings. No explanation. No markdown. No backticks."
    )

    # Issue 11: pass deterministic seed to Ollama when one was supplied
    options: dict = {"temperature": 0.7}
    if ollama_seed is not None:
        options["seed"] = ollama_seed

    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": options,
    }).encode("utf-8")

    req = urllib.request.Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    # Issue 12: single retry with short backoff on network-level failures
    body: Optional[str] = None
    for net_attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = resp.read().decode("utf-8")
            break  # success
        except (TimeoutError, urllib.error.URLError) as exc:
            if net_attempt == 0:
                time.sleep(1.5)  # short backoff before retry
                continue
            if 'timed out' in str(exc).lower() or isinstance(exc, TimeoutError):
                print(
                    "[humantype] Ollama timed out after 20s. Falling back to direct typing.",
                    file=sys.stderr,
                )
            else:
                print(
                    f"[humantype] Ollama unreachable: {exc}. Falling back to direct typing.",
                    file=sys.stderr,
                )
            return None
        except Exception as exc:
            if net_attempt == 0:
                time.sleep(1.5)
                continue
            print(
                f"[humantype] Ollama request failed: {exc}. Falling back to direct typing.",
                file=sys.stderr,
            )
            return None

    if body is None:
        return None

    try:
        data = json.loads(body)
        raw = data.get("response", "")
    except json.JSONDecodeError:
        print("[humantype] Ollama returned malformed response. Falling back.", file=sys.stderr)
        return None

    # Issue 3: guard against non-string response field
    if not isinstance(raw, str):
        print(
            "[humantype] Ollama response field is not a string. Falling back.",
            file=sys.stderr,
        )
        return None

    # Issue 7: scan for JSON array directly first; fall back to fence stripping
    candidate = _extract_json_array(raw)

    if candidate is None:
        stripped = raw.strip()
        if stripped.startswith("```"):
            lines = stripped.splitlines()
            end = len(lines)
            for idx in range(len(lines) - 1, 0, -1):
                if lines[idx].strip() == "```":
                    end = idx
                    break
            fence_stripped = "\n".join(lines[1:end])
            candidate = _extract_json_array(fence_stripped)

    if candidate is None:
        print(
            "[humantype] Could not find JSON array in Ollama response. Falling back.",
            file=sys.stderr,
        )
        return None

    try:
        drafts = json.loads(candidate)
        if not isinstance(drafts, list):
            raise ValueError("not a list")
        if not all(isinstance(d, str) for d in drafts):
            raise ValueError("not all strings")
        # Trim to exactly n_drafts in case model returns too many
        drafts = drafts[:n_drafts]
        if len(drafts) == 0:
            print("[humantype] Ollama returned empty drafts list. Falling back.", file=sys.stderr)
            return None
        # Issue 6: retry once if fewer drafts than requested
        if len(drafts) < n_drafts:
            if _attempt == 0:
                print(
                    f"[humantype] Ollama returned {len(drafts)}/{n_drafts} draft(s); retrying once.",
                    file=sys.stderr,
                )
                return fetch_drafts(chunk, n_drafts, ollama_seed=ollama_seed, _attempt=1)
            else:
                print(
                    f"[humantype] Ollama still returned {len(drafts)}/{n_drafts} draft(s). Falling back.",
                    file=sys.stderr,
                )
                return None
        return drafts
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"[humantype] Ollama returned malformed JSON: {exc}. Falling back.", file=sys.stderr)
        return None


# ---------------------------------------------------------------------------
# Diff-based transition and journey playback
# ---------------------------------------------------------------------------

def type_transition(
    current: str,
    target: str,
    wpm: int,
    mistake_rate: float,
    chaos: bool,
    no_mistakes: bool,
    rng: random.Random,
) -> str:
    """
    Transition from `current` text on screen to `target` text.
    Finds the longest common prefix, backspaces the diverging tail,
    then types the new tail using the existing typing engine.

    Issue 5: returns the resulting text on screen (always `target` after a
    clean transition, or `current` on exact match).
    """
    # Issue 4: early return when nothing to do
    if current == target:
        return current

    # Find longest common prefix, then walk it back to the last clean word boundary
    common = 0
    for a, b in zip(current, target):
        if a == b:
            common += 1
        else:
            break

    # Walk back to the nearest space or start to avoid splitting mid-word
    # and leaving dangling spaces
    while common > 0 and current[common - 1] != ' ':
        common -= 1

    # Strip any trailing spaces from the common prefix boundary
    while common > 0 and current[common - 1] == ' ':
        common -= 1

    chars_to_delete = len(current) - common
    # Rebuild tail with exactly one space if we're mid-sentence
    new_tail = target[common:]
    if common > 0 and not new_tail.startswith(' '):
        new_tail = ' ' + new_tail

    if chars_to_delete > 0:
        # Brief pause before backspacing — human notices the mistake
        time.sleep(rng.uniform(0.15, 0.45))

        actual_delete = chars_to_delete
        undershoot = 0
        overshoot_recover = ""

        roll = rng.random()
        if roll < 0.20 and chars_to_delete > 1:
            # Undershoot: delete fewer than needed, catch up after pause
            undershoot = rng.randint(1, min(3, chars_to_delete - 1))
            actual_delete = chars_to_delete - undershoot
        elif roll < 0.35 and common > 3:
            # Overshoot: only on long common prefixes to avoid mangling short words
            over = rng.randint(1, min(2, common - 3))
            overshoot_recover = current[common - over:common]
            actual_delete = chars_to_delete + over

        # Backspace at held-down speed
        for _ in range(actual_delete):
            time.sleep(rng.uniform(0.025, 0.045))
            type_char('\b')

        # Undershoot cleanup
        if undershoot > 0:
            time.sleep(rng.uniform(0.15, 0.35))
            for _ in range(undershoot):
                time.sleep(rng.uniform(0.025, 0.045))
                type_char('\b')

        # Overshoot recovery — retype the accidentally deleted chars
        if overshoot_recover:
            time.sleep(rng.uniform(0.08, 0.20))
            for ch in overshoot_recover:
                time.sleep(rng.uniform(0.04, 0.08))
                type_char(ch)
            # Issue 1: do NOT prepend overshoot_recover to new_tail — they were
            # already retyped above; prepending caused a double-type bug.

    if new_tail:
        # Thinking pause before retyping
        time.sleep(rng.uniform(0.1, 0.4))
        type_text(
            text=new_tail,
            wpm=wpm,
            mistake_rate=mistake_rate,
            dupe_rate=mistake_rate / 4,
            chaos=chaos,
            no_mistakes=no_mistakes,
            rng=rng,
            show_progress=False,
        )

    # Issue 5: return the actual text now on screen
    return target


def play_chunk_with_drafts(
    chunk: str,
    drafts: list[str],
    wpm: int,
    mistake_rate: float,
    chaos: bool,
    no_mistakes: bool,
    rng: random.Random,
) -> None:
    """
    Type a chunk through its draft progression:
    draft1 -> draft2 -> ... -> final chunk
    Each transition uses diff-based backspace + retype.
    """
    # Build the full sequence: all drafts then the final
    sequence = drafts + [chunk]
    total = len(sequence)

    # Type the first draft from scratch
    print(f"\n[draft 1/{total - 1}]", file=sys.stderr, flush=True)
    type_text(
        text=sequence[0],
        wpm=wpm,
        mistake_rate=mistake_rate,
        dupe_rate=mistake_rate / 4,
        chaos=chaos,
        no_mistakes=no_mistakes,
        rng=rng,
        show_progress=False,
    )

    # Transition through each subsequent version
    current = sequence[0]
    for i, target in enumerate(sequence[1:], start=2):
        label = "final" if i == total else f"draft {i}/{total - 1}"
        print(f"\n[{label}]", file=sys.stderr, flush=True)
        # Issue 5: use the return value so `current` tracks actual screen state
        current = type_transition(
            current=current,
            target=target,
            wpm=wpm,
            mistake_rate=mistake_rate,
            chaos=chaos,
            no_mistakes=no_mistakes,
            rng=rng,
        )


def play_full_journey(
    text: str,
    n_drafts: int,
    wpm: int,
    mistake_rate: float,
    chaos: bool,
    no_mistakes: bool,
    rng: random.Random,
    seed: Optional[int] = None,
) -> None:
    """Split text into chunks and play a drafting journey for each chunk."""
    # Issue 8: split_into_chunks now returns (chunks, separators)
    chunks, separators = split_into_chunks(text)
    total = len(chunks)
    print(f"[humantype] {total} chunk(s) to draft.", file=sys.stderr)

    for i, chunk in enumerate(chunks):
        # Randomly decide how many drafts to generate for this chunk:
        # 50% chance of 0 drafts (type directly), 30% chance of 1 draft, 20% chance of 2 drafts
        # but capped at n_drafts (the user-specified max)
        roll = rng.random()
        if roll < 0.50:
            actual_drafts = 0
        elif roll < 0.80:
            actual_drafts = 1
        else:
            actual_drafts = 2
        actual_drafts = min(actual_drafts, n_drafts)

        if actual_drafts == 0:
            print(f"[humantype] Chunk {i+1}/{total}: typing directly.", file=sys.stderr, flush=True)
            type_text(
                text=chunk,
                wpm=wpm,
                mistake_rate=mistake_rate,
                dupe_rate=mistake_rate / 4,
                chaos=chaos,
                no_mistakes=no_mistakes,
                rng=rng,
                show_progress=False,
            )
        else:
            print(f"[humantype] Chunk {i+1}/{total}: requesting {actual_drafts} draft(s)...", file=sys.stderr, flush=True)
            # Issue 11: derive a deterministic per-chunk Ollama seed from rng
            # (reproducible when --seed is set, random otherwise)
            ollama_seed = rng.randint(0, 2**31 - 1) if seed is not None else None
            drafts = fetch_drafts(chunk, actual_drafts, ollama_seed=ollama_seed)

            if drafts is not None:
                play_chunk_with_drafts(
                    chunk=chunk,
                    drafts=drafts,
                    wpm=wpm,
                    mistake_rate=mistake_rate,
                    chaos=chaos,
                    no_mistakes=no_mistakes,
                    rng=rng,
                )
            else:
                print(f"[humantype] Falling back to direct typing for chunk {i+1}.", file=sys.stderr)
                type_text(
                    text=chunk,
                    wpm=wpm,
                    mistake_rate=mistake_rate,
                    dupe_rate=mistake_rate / 4,
                    chaos=chaos,
                    no_mistakes=no_mistakes,
                    rng=rng,
                    show_progress=False,
                )

        # Issue 8: natural inter-chunk pause then replay the original separator
        # (preserves newlines, multiple spaces, etc. from the source text)
        time.sleep(rng.uniform(0.3, 0.8))
        if i < total - 1:
            sep = separators[i]
            if sep:
                for ch in sep:
                    time.sleep(rng.uniform(0.05, 0.15))
                    type_char(ch)
            else:
                # Fallback: no separator captured, insert a single space
                time.sleep(rng.uniform(0.05, 0.15))
                type_char(' ')

    print("\nDone.", file=sys.stderr)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Simulate human typing via system-wide keystroke injection.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument(
        "text",
        nargs="?",
        default=None,
        help="Inline text to type. Omit to read from stdin.",
    )
    p.add_argument("--wpm", type=int, default=75, metavar="INT",
                   help="Base typing speed in words-per-minute (default: 75)")
    p.add_argument("--delay", type=int, default=3, metavar="INT",
                   help="Countdown seconds before typing starts (default: 3)")
    p.add_argument("--mistake-rate", type=float, default=0.04, metavar="FLOAT",
                   help="Typo probability per word (default: 0.04)")
    p.add_argument("--chaos", action="store_true",
                   help="Crank up mistakes, pauses, and speed variance")
    p.add_argument("--no-mistakes", action="store_true",
                   help="Disable all typos and corrections")
    p.add_argument("--seed", type=int, default=None, metavar="INT",
                   help="Random seed for reproducible output")
    p.add_argument("--file", type=str, default=None, metavar="PATH",
                   help="Read input text from a file")
    p.add_argument("--drafts", choices=["none", "light", "medium", "heavy"], default="none",
                   metavar="{none|light|medium|heavy}",
                   help="AI drafting depth via Ollama: none (default), light (2 drafts), "
                        "medium (4 drafts), heavy (6 drafts)")
    return p.parse_args()


def main() -> None:
    args = parse_args()

    # Issue 9: validate --wpm before doing anything else
    if args.wpm <= 0:
        print("Error: --wpm must be a positive integer.", file=sys.stderr)
        sys.exit(1)

    # --- Resolve input text ---
    if args.file:
        try:
            with open(args.file, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError as exc:
            print(f"Error reading file: {exc}", file=sys.stderr)
            sys.exit(1)
    elif args.text is not None:
        text = args.text
    else:
        print("Paste your text below, then press Ctrl+D when done:", file=sys.stderr)
        try:
            text = sys.stdin.read()
        except KeyboardInterrupt:
            print("\nAborted.", file=sys.stderr)
            sys.exit(0)

    if not text.strip():
        print("No text to type.", file=sys.stderr)
        sys.exit(0)

    # --- Accessibility check ---
    check_accessibility()

    # --- Random seed ---
    rng = random.Random(args.seed)

    # --- Countdown ---
    if args.delay > 0:
        countdown(args.delay)
        print("Typing...", file=sys.stderr, flush=True)

    # --- AI drafting journey or direct type ---
    try:
        if args.drafts != "none":
            n_drafts = DRAFT_ITERATIONS[args.drafts]
            play_full_journey(
                text=text,
                n_drafts=n_drafts,
                wpm=args.wpm,
                mistake_rate=args.mistake_rate,
                chaos=args.chaos,
                no_mistakes=args.no_mistakes,
                rng=rng,
                seed=args.seed,
            )
            return

        type_text(
            text=text,
            wpm=args.wpm,
            mistake_rate=args.mistake_rate,
            dupe_rate=args.mistake_rate / 4,  # dupe rate is 1/4 of mistake rate
            chaos=args.chaos,
            no_mistakes=args.no_mistakes,
            rng=rng,
        )
    except pyautogui.FailSafeException:
        print("\n[humantype] Failsafe triggered (mouse moved to corner). Stopping.", file=sys.stderr)
        sys.exit(0)


if __name__ == "__main__":
    main()
