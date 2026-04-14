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
        except Exception:
            # Fallback: pyperclip paste approach not required by spec;
            # write() may handle more chars than typewrite
            pyautogui.write(ch, interval=0)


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

def type_text(
    text: str,
    wpm: int,
    mistake_rate: float,
    dupe_rate: float,
    chaos: bool,
    no_mistakes: bool,
    rng: random.Random,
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

            # ---- detect paragraph breaks ----
            if ch == '\n' and i + 1 < n and chars[i + 1] == '\n':
                type_char('\n')
                type_char('\n')
                i += 2
                pause = rng.uniform(1.0, 2.0)
                time.sleep(pause)
                continue

            # ---- word boundary tracking ----
            is_alpha = ch.isalpha() or ch == "'"
            if is_alpha and not in_word:
                in_word = True
                word_buf = [ch]
            elif is_alpha and in_word:
                word_buf.append(ch)
            elif not is_alpha and in_word:
                # We just finished a word — evaluate mistakes before flushing
                in_word = False
                word = "".join(word_buf)
                word_lower = word.lower()
                word_idx += 1
                flush_progress()

                # --- Decide speed modifier for this word ---
                speed_mult = 1.0
                if word_lower in FAST_WORDS:
                    speed_mult = rng.uniform(0.55, 0.75)  # fast burst
                elif len(word) >= 7:
                    speed_mult = rng.uniform(1.15, 1.40)  # careful on long words
                if chaos:
                    speed_mult *= rng.uniform(0.7, 1.5)

                effective_cps = cps / speed_mult

                # --- Thinking pause? ---
                if rng.random() < (0.06 if chaos else 0.03):
                    time.sleep(rng.uniform(1.0, 3.0))

                # --- Mistake injection? ---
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

                # Re-type the word char-by-char from word_buf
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

                # Now type the non-alpha char that ended the word
                # (falls through to normal path below, but we already advanced i
                # to the current non-alpha char)
                # We do NOT advance i here; the outer loop will handle `ch`.
                word_buf = []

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
                # (We already appended to word_buf above.)
                pass
            # If it was alpha and NOT in_word we just started a word and
            # appended; it will be typed when the word ends.
            # But we need to handle single-char words at EOF below.

            i += 1

        # Handle trailing word (text ends without trailing space/punct)
        if in_word and word_buf:
            word = "".join(word_buf)
            word_lower = word.lower()
            word_idx += 1
            flush_progress()

            speed_mult = 1.0
            if word_lower in FAST_WORDS:
                speed_mult = rng.uniform(0.55, 0.75)
            elif len(word) >= 7:
                speed_mult = rng.uniform(1.15, 1.40)
            if chaos:
                speed_mult *= rng.uniform(0.7, 1.5)
            effective_cps = cps / speed_mult

            make_typo = (
                not no_mistakes
                and rng.random() < mistake_rate
                and len(word) > 1
            )
            typo_pos = rng.randint(0, len(word) - 1) if make_typo else -1

            for wi, wch in enumerate(word):
                delay = char_delay(effective_cps, rng) * (rng.uniform(1.1, 1.4) if wi == 0 else 1.0)
                time.sleep(delay)

                if wi == typo_pos:
                    wrong = adjacent_key(wch, rng)
                    if wrong and wrong != wch:
                        type_char(wrong)
                        time.sleep(rng.uniform(0.12, 0.30))
                        type_char('\b')
                        time.sleep(rng.uniform(0.05, 0.18))
                        type_char(wch)
                        continue

                type_char(wch)

    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(0)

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
    return p.parse_args()


def main() -> None:
    args = parse_args()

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

    # --- Type ---
    type_text(
        text=text,
        wpm=args.wpm,
        mistake_rate=args.mistake_rate,
        dupe_rate=args.mistake_rate / 4,  # dupe rate is 1/4 of mistake rate
        chaos=args.chaos,
        no_mistakes=args.no_mistakes,
        rng=rng,
    )


if __name__ == "__main__":
    main()
