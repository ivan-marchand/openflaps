# firmware/pico/rows.py
#
# The display as rows of characters: their lengths, and how text is laid out
# over them. Pure functions, host-tested in test/.
#
# Rows are listed top first, so line 1 is lengths[0]. Modules are chained from
# the bottom-right corner: the bottom row holds the lowest addresses and is
# always full, and the modules added last form the top row, the only one that
# can be shorter.

ALIGNS = ("left", "center", "right")


def geometry(count, char_per_row):
    """Row lengths, top first. char_per_row <= 0 keeps every module on one row."""
    if count <= 0:
        return []
    if char_per_row <= 0 or char_per_row >= count:
        return [count]
    full, short = count // char_per_row, count % char_per_row
    return ([short] if short else []) + [char_per_row] * full


def describe(lengths, align):
    """The rows as the API reports them. offset is the number of empty columns
    to the left of the row, given where a short row physically sits."""
    out = []
    for i, n in enumerate(lengths):
        gap = max(lengths) - n
        offset = 0 if align == "left" else gap // 2 if align == "center" else gap
        out.append({"line": i + 1, "length": n, "offset": offset})
    return out


def clean(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").upper().rstrip("\n")


# frontend/src/rows.js has the same function; test/rows_cases.json checks both.
def wrap(text, lengths, cut_words=True):
    """Lay text out over rows, from the top. Returns (spans, fits): one
    (start, end) slice of text per row, and whether all of it was placed. When
    it doesn't fit, the spans hold what did.

    "\\n" starts a new row, and an empty line leaves one blank. A longer line
    wraps at spaces, which aren't shown at the break. A row too short for the
    next word stays blank, and only a word longer than the longest row is cut
    (never, if cut_words is False)."""
    spans = []
    total = len(lengths)
    longest = max(lengths) if lengths else 0
    fits = True
    start = 0
    size = len(text)
    while fits and start <= size:
        end = text.find("\n", start)
        if end == -1:
            end = size
        pos = start
        while True:
            last = end
            while last > pos and text[last - 1] == " ":
                last -= 1
            if len(spans) == total:
                fits = False
                break
            n = lengths[len(spans)]
            if last - pos <= n:
                # Trailing spaces that fit are kept: they count when aligning.
                spans.append((pos, min(end, pos + n)))
                break
            cut = pos + n
            while cut >= pos and text[cut] != " ":
                cut -= 1
            if cut < pos:
                word_end = pos
                while word_end < last and text[word_end] != " ":
                    word_end += 1
                word = word_end - pos
                if word > longest:
                    if not cut_words:
                        fits = False
                        break
                    spans.append((pos, pos + n))
                    pos += n
                elif any(m >= word for m in lengths[len(spans) + 1:]):
                    spans.append((pos, pos))
                else:
                    fits = False
                    break
                continue
            stop = cut
            while stop > pos and text[stop - 1] == " ":
                stop -= 1
            spans.append((pos, stop))
            pos = cut
            while text[pos] == " ":
                pos += 1
        start = end + 1
    while len(spans) < total:
        spans.append((size, size))
    return spans, fits


def wrap_text(text, lengths):
    spans, fits = wrap(text, lengths)
    return [text[a:b] for a, b in spans], fits


def place(text, lengths):
    """Text laid out as one (padded text, flags) pair per row, left-aligned.
    The flags are keep_energized per character: never, for static text."""
    return [(t + " " * (n - len(t)), [False] * n)
            for t, n in zip(wrap_text(text, lengths)[0], lengths)]


def fit_words(text, lengths):
    """Drop words from the end until the text fits. If even the first word is
    too long for the whole display, keep the part that fits."""
    words = text.split()
    while words:
        candidate = " ".join(words)
        if wrap(candidate, lengths)[1]:
            return candidate
        if len(words) == 1:
            return "".join(wrap_text(candidate, lengths)[0])
        words.pop()
    return ""


def fit_error(lengths):
    if not lengths:
        return "No modules detected."
    if len(lengths) == 1:
        return "Text doesn't fit: there is room for {} characters.".format(lengths[0])
    sizes = ", ".join(str(n) for n in lengths[:-1])
    return "Text doesn't fit: the display has rows of {} and {} characters, top to bottom.".format(
        sizes, lengths[-1])


# Choosing what shows on each row. A line is a 1-based row number, or 0 for the
# full screen.

def parse_line(value, lengths):
    """(line, None) for a client-supplied line, or (None, error). On a one-row
    display, line 1 is the full screen."""
    if value is None:
        return 0, None
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= len(lengths):
        return None, "line must be 0 (full screen) to {}.".format(len(lengths))
    return (value if len(lengths) > 1 else 0), None


def reminder_target(text, line, lengths):
    """The line a reminder shows on. It takes the full screen (0) when it has
    several lines, is too long for the reminder line, or that line is gone."""
    if len(lengths) > 1 and 1 <= line <= len(lengths) and wrap(text, lengths[line - 1:line])[1]:
        return line
    return 0


def replaces(line, shown_line):
    """Whether text sent to `line` covers a reminder showing on `shown_line`."""
    return line == 0 or shown_line == 0 or line == shown_line


def compose(lengths, base, line_texts, reminder, reminder_line):
    """The whole display as (text, flags) in reading order. Layers, top first:
    the reminder (text or None), line_texts ({line: text}), and the base (one
    (text, flags) pair per row). Lines that no longer exist are skipped, and so
    is every line text on a one-row display, where it would cover everything."""
    content = list(base)
    for line, text in line_texts.items():
        if line <= len(lengths) and len(lengths) > 1:
            content[line - 1] = place(text, lengths[line - 1:line])[0]
    if reminder is not None:
        target = reminder_target(reminder, reminder_line, lengths)
        if target:
            content[target - 1] = place(reminder, lengths[target - 1:target])[0]
        else:
            content = place(reminder, lengths)
    flags = []
    for _, row_flags in content:
        flags.extend(row_flags)
    return "".join(text for text, _ in content), flags
