"""Preview palette and adaptive layout policy (no Qt or runtime dependency)."""
import re

MODES = ('system', 'dark', 'light')
SETTINGS_KEY = 'preview/theme'
LIGHT = {
    '#111723': '#f4f6f9', '#1a2333': '#ffffff', '#222d40': '#e8edf4',
    '#33445d': '#b3c1d1', '#e9f0fb': '#172536', '#a1b4cf': '#465a70',
    '#62a9ff': '#205b9b', '#63d6ac': '#176344', '#ffc578': '#805000',
    '#e58f9b': '#9c253c', '#324563': '#d8e5f5', '#6e7d93': '#637185',
    '#202736': '#e2e7ee', '#253449': '#c4cfdb', '#245e9a': '#cce3fc',
    '#438de1': '#3574b6', '#63333b': '#f8dce1', '#ae5364': '#b64f66',
    '#2a405c': '#d8e8fa', '#141e2b': '#ffffff', '#31415a': '#b3c1d1',
    '#2b6197': '#d1e5fc', '#25344a': '#e0e7ef', '#dfe9f7': '#24394f',
    '#56708c': '#a0b1c5', '#2b3e57': '#c5d1df', '#25364b': '#d1dbe6',
    '#235b94': '#c5dffb', '#ffffff': '#172536', '#83c6ff': '#3b76b2',
    '#285176': '#dbe7f5', '#6eaddd': '#547da5', '#223950': '#e5eef7',
    '#1e2a3a': '#e1e7ef', '#536983': '#8497ae', '#aec4df': '#40566d',
    '#384e68': '#c1ccd9', '#69b6ff': '#2062a5', '#34465f': '#c1ccd9',
    '#ffd478': '#805000', '#9ac9ff': '#205b9b', '#91a4bc': '#506176',
    '#8295b1': '#506176',
    '#675225': '#f8ebc8', '#d0a13c': '#98721f', '#255b47': '#d1efdf',
    '#56b790': '#48866b', '#5a4a20': '#faedc9', '#d6b15b': '#98721f',
    '#5a3f20': '#f9e5cd', '#d18d4b': '#a56b32',
}
HEX = re.compile(r'#[0-9a-fA-F]{6}\b')


def normalize(value):
    return value if isinstance(value, str) and value in MODES else 'dark'


def resolve(mode, rgb):
    mode = normalize(mode)
    if mode != 'system':
        return mode
    # Use the Qt window background's relative luminance, not OS name.
    def linear(channel):
        c = channel / 255
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
    if len(rgb) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in rgb):
        return 'dark'
    luminance = sum(linear(c) * w for c, w in zip(rgb, (.2126, .7152, .0722)))
    return 'light' if luminance > .35 else 'dark'


def color(value, theme):
    return LIGHT.get(value.lower(), value) if theme == 'light' else value


def stylesheet(text, theme):
    if theme != 'light':
        return text
    return HEX.sub(lambda m: color(m.group(), theme), text.replace('color:white', 'color:#ffffff'))


def compact(width, previous=False):
    # Hysteresis prevents repeated layout flips close to the breakpoint.
    return width < (1060 if previous else 1000)


def columns(width, previous=4):
    return 2 if compact(width, previous == 2) else 4
