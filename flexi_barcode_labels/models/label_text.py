# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.
"""Text for PDF labels: fonts that cover Arabic, Arabic letter joining and
right-to-left order. ReportLab draws glyphs as given, so Arabic is turned into
its joined presentation forms and laid out in visual order here."""

import os
import re
import threading

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONT_REGULAR = 'FlexiPlexArabic'
FONT_BOLD = 'FlexiPlexArabic-Bold'
_FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'static', 'fonts')
_lock = threading.Lock()
_registered = []


def register_fonts():
    """Register the label fonts once. Falls back to Helvetica if they are missing."""
    with _lock:
        if _registered:
            return _registered[0]
        try:
            pdfmetrics.registerFont(TTFont(FONT_REGULAR, os.path.join(_FONT_DIR, 'IBMPlexSansArabic-Regular.ttf')))
            pdfmetrics.registerFont(TTFont(FONT_BOLD, os.path.join(_FONT_DIR, 'IBMPlexSansArabic-Bold.ttf')))
            _registered.append((FONT_REGULAR, FONT_BOLD))
        except Exception:  # noqa: BLE001 - a missing font must not stop printing
            _registered.append(('Helvetica', 'Helvetica-Bold'))
        return _registered[0]


# letter: (isolated, final, initial, medial); two forms = joins only to the letter before it.
_FORMS = {
    0x0621: (0xFE80,),
    0x0622: (0xFE81, 0xFE82), 0x0623: (0xFE83, 0xFE84), 0x0624: (0xFE85, 0xFE86),
    0x0625: (0xFE87, 0xFE88), 0x0626: (0xFE89, 0xFE8A, 0xFE8B, 0xFE8C),
    0x0627: (0xFE8D, 0xFE8E), 0x0628: (0xFE8F, 0xFE90, 0xFE91, 0xFE92),
    0x0629: (0xFE93, 0xFE94), 0x062A: (0xFE95, 0xFE96, 0xFE97, 0xFE98),
    0x062B: (0xFE99, 0xFE9A, 0xFE9B, 0xFE9C), 0x062C: (0xFE9D, 0xFE9E, 0xFE9F, 0xFEA0),
    0x062D: (0xFEA1, 0xFEA2, 0xFEA3, 0xFEA4), 0x062E: (0xFEA5, 0xFEA6, 0xFEA7, 0xFEA8),
    0x062F: (0xFEA9, 0xFEAA), 0x0630: (0xFEAB, 0xFEAC), 0x0631: (0xFEAD, 0xFEAE),
    0x0632: (0xFEAF, 0xFEB0), 0x0633: (0xFEB1, 0xFEB2, 0xFEB3, 0xFEB4),
    0x0634: (0xFEB5, 0xFEB6, 0xFEB7, 0xFEB8), 0x0635: (0xFEB9, 0xFEBA, 0xFEBB, 0xFEBC),
    0x0636: (0xFEBD, 0xFEBE, 0xFEBF, 0xFEC0), 0x0637: (0xFEC1, 0xFEC2, 0xFEC3, 0xFEC4),
    0x0638: (0xFEC5, 0xFEC6, 0xFEC7, 0xFEC8), 0x0639: (0xFEC9, 0xFECA, 0xFECB, 0xFECC),
    0x063A: (0xFECD, 0xFECE, 0xFECF, 0xFED0), 0x0641: (0xFED1, 0xFED2, 0xFED3, 0xFED4),
    0x0642: (0xFED5, 0xFED6, 0xFED7, 0xFED8), 0x0643: (0xFED9, 0xFEDA, 0xFEDB, 0xFEDC),
    0x0644: (0xFEDD, 0xFEDE, 0xFEDF, 0xFEE0), 0x0645: (0xFEE1, 0xFEE2, 0xFEE3, 0xFEE4),
    0x0646: (0xFEE5, 0xFEE6, 0xFEE7, 0xFEE8), 0x0647: (0xFEE9, 0xFEEA, 0xFEEB, 0xFEEC),
    0x0648: (0xFEED, 0xFEEE), 0x0649: (0xFEEF, 0xFEF0), 0x064A: (0xFEF1, 0xFEF2, 0xFEF3, 0xFEF4),
    0x067E: (0xFB56, 0xFB57, 0xFB58, 0xFB59), 0x0686: (0xFB7A, 0xFB7B, 0xFB7C, 0xFB7D),
    0x0698: (0xFB8A, 0xFB8B), 0x06A9: (0xFB8E, 0xFB8F, 0xFB90, 0xFB91),
    0x06AF: (0xFB92, 0xFB93, 0xFB94, 0xFB95), 0x06CC: (0xFBFC, 0xFBFD, 0xFBFE, 0xFBFF),
}
# lam + alef variants: (isolated, final)
_LAM_ALEF = {0x0622: (0xFEF5, 0xFEF6), 0x0623: (0xFEF7, 0xFEF8), 0x0625: (0xFEF9, 0xFEFA), 0x0627: (0xFEFB, 0xFEFC)}
_TATWEEL = 0x0640
_HARAKAT = re.compile('[\u064B-\u0652\u0670]')
_ARABIC = re.compile('[\u0600-\u06FF\uFB50-\uFDFF\uFE70-\uFEFF]')
_DIGITS = re.compile(r'[0-9\u0660-\u0669.,:%/+-]+')
_MIRROR = str.maketrans('()[]{}<>', ')(][}{><')


def _joins_after(code):
    """True when the letter connects to the letter that follows it."""
    return code == _TATWEEL or len(_FORMS.get(code, ())) == 4


def shape_arabic(text):
    """Arabic letters in their joined forms, still in logical order."""
    text = _HARAKAT.sub('', text or '')
    codes = [ord(char) for char in text]
    out = []
    index = 0
    while index < len(codes):
        code = codes[index]
        prev = codes[index - 1] if index else None
        joins_before = prev is not None and _joins_after(prev) and (code in _FORMS or code == _TATWEEL)
        if code == 0x0644 and index + 1 < len(codes) and codes[index + 1] in _LAM_ALEF:
            forms = _LAM_ALEF[codes[index + 1]]
            out.append(chr(forms[1] if joins_before else forms[0]))
            index += 2
            continue
        forms = _FORMS.get(code)
        if not forms:
            out.append(chr(code))
            index += 1
            continue
        nxt = codes[index + 1] if index + 1 < len(codes) else None
        joins_next = len(forms) == 4 and nxt is not None and (nxt in _FORMS or nxt == _TATWEEL)
        if len(forms) == 1:
            out.append(chr(forms[0]))
        elif joins_before and joins_next:
            out.append(chr(forms[3]))
        elif joins_before:
            out.append(chr(forms[1]))
        elif joins_next:
            out.append(chr(forms[2]))
        else:
            out.append(chr(forms[0]))
        index += 1
    return ''.join(out)


def _reverse_rtl_word(word):
    """Reverse an Arabic word for drawing, keeping numbers in reading order."""
    parts = []
    position = 0
    for match in _DIGITS.finditer(word):
        if match.start() > position:
            parts.append(word[position:match.start()][::-1].translate(_MIRROR))
        parts.append(match.group())
        position = match.end()
    if position < len(word):
        parts.append(word[position:][::-1].translate(_MIRROR))
    return ''.join(reversed(parts))


def visual(text):
    """Text in the order ReportLab should draw it. Latin text is unchanged."""
    text = (text or '').strip()
    if not _ARABIC.search(text):
        return text
    words = shape_arabic(text).split(' ')
    groups = []  # runs of consecutive Latin words stay in their own order
    for word in words:
        if _ARABIC.search(word):
            groups.append([_reverse_rtl_word(word)])
        elif groups and not _is_rtl_group(groups[-1]):
            groups[-1].append(word)
        else:
            groups.append([word])
    return ' '.join(' '.join(group) for group in reversed(groups))


def _is_rtl_group(group):
    return any(_ARABIC.search(word) for word in group)


def ltr_with_arabic(text):
    """Keep the word order (an amount and its symbol), but draw each Arabic
    word joined and in visual order, e.g. "49.50 د.إ"."""
    words = (text or '').split(' ')
    return ' '.join(_reverse_rtl_word(shape_arabic(word)) if _ARABIC.search(word) else word for word in words)


def is_rtl(text):
    return bool(_ARABIC.search(text or ''))


def fit_lines(text, font, size, width, max_lines):
    """Split text into at most ``max_lines`` lines that fit ``width`` at ``size``.
    Returns (lines, fits). Words are kept whole; a last line that is too long
    is cut with an ellipsis."""
    words = (text or '').split()
    lines = []
    current = ''
    for word in words:
        candidate = (current + ' ' + word).strip()
        if pdfmetrics.stringWidth(visual(candidate), font, size) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    fits = len(lines) <= max_lines and all(pdfmetrics.stringWidth(visual(line), font, size) <= width for line in lines)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and pdfmetrics.stringWidth(visual(last + '…'), font, size) > width:
            last = last[:-1]
        lines[-1] = last.rstrip() + '…'
    return lines, fits
