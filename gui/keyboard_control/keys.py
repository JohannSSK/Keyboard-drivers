"""Key names, taken from keyd's own table (keyd 2.6.0, src/keys.c, MIT licence).

The numbers are Linux evdev codes. keyd uses them unchanged below 256 and cannot
remap a key with a higher code, apart from the mouse buttons and Fn.
"""
import re

_NAMES = r"""
1=esc 2=1 3=2 4=3 5=4 6=5 7=6 8=7 9=8 10=9 11=0 12=- 13== 14=backspace 15=tab 16=q 17=w
18=e 19=r 20=t 21=y 22=u 23=i 24=o 25=p 26=[ 27=] 28=enter 29=leftcontrol 30=a 31=s 32=d
33=f 34=g 35=h 36=j 37=k 38=l 39=; 40=' 41=` 42=leftshift 43=\ 44=z 45=x 46=c 47=v 48=b
49=n 50=m 51=, 52=. 53=/ 54=rightshift 55=kpasterisk 56=leftalt 57=space 58=capslock
59=f1 60=f2 61=f3 62=f4 63=f5 64=f6 65=f7 66=f8 67=f9 68=f10 69=numlock 70=scrolllock
71=kp7 72=kp8 73=kp9 74=kpminus 75=kp4 76=kp5 77=kp6 78=kpplus 79=kp1 80=kp2 81=kp3
82=kp0 83=kpdot 84=iso-level3-shift 85=zenkakuhankaku 86=102nd 87=f11 88=f12 89=ro
90=katakana 91=hiragana 92=henkan 93=katakanahiragana 94=muhenkan 95=kpjpcomma
96=kpenter 97=rightcontrol 98=kpslash 99=sysrq 100=rightalt 101=linefeed 102=home 103=up
104=pageup 105=left 106=right 107=end 108=down 109=pagedown 110=insert 111=delete
112=macro 113=mute 114=volumedown 115=volumeup 116=power 117=kpequal 118=kpplusminus
119=pause 120=scale 121=kpcomma 122=hangeul 123=hanja 124=yen 125=leftmeta 126=rightmeta
127=compose 128=stop 129=again 130=props 131=undo 132=front 133=copy 134=open 135=paste
136=find 137=cut 138=help 139=menu 140=calc 141=setup 142=sleep 143=wakeup 144=file
145=sendfile 146=deletefile 147=xfer 148=scrolldown 149=scrollup 150=www 151=msdos
152=coffee 153=display 154=cyclewindows 155=mail 156=favorites 157=computer 158=back
159=forward 160=closecd 161=ejectcd 162=ejectclosecd 163=nextsong 164=playpause
165=previoussong 166=stopcd 167=record 168=rewind 169=phone 170=iso 171=config
172=homepage 173=refresh 174=exit 175=move 176=edit 177=zoom 178=mouseback
179=kpleftparen 180=kprightparen 181=new 182=redo 183=f13 184=f14 185=f15 186=f16
187=f17 188=f18 189=f19 190=f20 191=f21 192=f22 193=f23 194=f24 195=noop 200=playcd
201=pausecd 202=scrollleft 203=scrollright 204=dashboard 205=suspend 206=close 207=play
208=fastforward 209=bassboost 210=print 211=hp 212=camera 213=sound 214=question
215=email 216=chat 217=search 218=connect 219=finance 220=sport 221=shop
222=voicecommand 223=cancel 224=brightnessdown 225=brightnessup 226=media
227=switchvideomode 228=kbdillumtoggle 229=kbdillumdown 230=kbdillumup 231=send
232=reply 233=forwardmail 234=save 235=documents 236=battery 237=bluetooth 238=wlan
239=uwb 240=unknown 241=next 242=prev 243=cycle 244=auto 245=off 246=wwan 247=rfkill
248=micmute 249=leftmouse 250=middlemouse 251=rightmouse 252=mouse1 253=mouse2 254=fn
255=mouseforward
"""
# spelled-out names for keys whose own name is punctuation
_ALIASES = """
1=escape 12=minus 13=equal 26=leftbrace 27=rightbrace 39=semicolon 40=apostrophe
41=grave 43=backslash 51=comma 52=dot 53=slash 156=bookmarks 191=prog1 192=prog2
193=prog3 194=prog4
"""
_SHIFTED = dict(zip("1234567890-=[];'`\\,./", "!@#$%^&*()_+{}:\"~|<>?"))


def _table(text):
    return {int(code): name for code, name in
            (item.split("=", 1) for item in text.split())}


CODE_TO_KEYD = _table(_NAMES)
_alias = _table(_ALIASES)
# the name we write to files: never bare punctuation, which could be mistaken for syntax
SAFE = {c: _alias[c] if c in _alias and not n.isalnum() else n for c, n in CODE_TO_KEYD.items()}
NAME_TO_CODE = {**{n: c for c, n in CODE_TO_KEYD.items()}, **{n: c for c, n in _alias.items()}}

# keyd reuses these numbers for mouse buttons and Fn, so as evdev codes they mean nothing
_NOT_EVDEV = set(range(249, 256)) | {177, 178, 195}

MODIFIERS = {"leftcontrol": "C", "rightcontrol": "C", "leftshift": "S", "rightshift": "S",
             "leftalt": "A", "rightalt": "G", "leftmeta": "M", "rightmeta": "M"}
MOD_LAYERS = {"C": "control", "S": "shift", "A": "alt", "G": "altgr", "M": "meta"}
MOD_WORDS = {"C": "Ctrl", "S": "Shift", "A": "Alt", "G": "AltGr", "M": "Super"}

_LABELS = {
    "esc": "Esc", "backspace": "Backspace", "enter": "Enter", "space": "Space", "tab": "Tab",
    "capslock": "Caps Lock", "numlock": "Num Lock", "scrolllock": "Scroll Lock",
    "leftcontrol": "Left Ctrl", "rightcontrol": "Right Ctrl", "leftshift": "Left Shift",
    "rightshift": "Right Shift", "leftalt": "Left Alt", "rightalt": "Right Alt",
    "leftmeta": "Left Super", "rightmeta": "Right Super", "compose": "Menu key",
    "pageup": "Page Up", "pagedown": "Page Down", "sysrq": "Print Screen",
    "mute": "Mute", "volumedown": "Volume down", "volumeup": "Volume up",
    "micmute": "Mute microphone", "playpause": "Play / pause", "nextsong": "Next track",
    "previoussong": "Previous track", "stopcd": "Stop", "calc": "Calculator", "www": "Web browser",
    "homepage": "Home page", "favorites": "Bookmarks", "computer": "My computer",
    "mail": "Mail", "search": "Search", "refresh": "Refresh", "back": "Back",
    "forward": "Forward", "config": "Media player", "brightnessup": "Brightness up",
    "brightnessdown": "Brightness down", "kpenter": "Keypad Enter", "kpplus": "Keypad +",
    "kpminus": "Keypad -", "kpasterisk": "Keypad *", "kpslash": "Keypad /", "kpdot": "Keypad .",
    "102nd": "Extra key by Left Shift", "noop": "Nothing", "leftmouse": "Left click",
    "rightmouse": "Right click", "middlemouse": "Middle click"}


def label(name):
    """A readable name for one keyd key."""
    code = NAME_TO_CODE.get(name)
    if code is None:
        return name
    name = CODE_TO_KEYD[code]
    if name in _LABELS:
        return _LABELS[name]
    if re.fullmatch(r"kp\d", name):
        return f"Keypad {name[2]}"
    return name.upper() if len(name) == 1 or re.fullmatch(r"f\d+", name) else name.capitalize()


def from_evdev(code):
    """The keyd name for a code the keyboard sent, or None if keyd cannot remap it."""
    return None if code in _NOT_EVDEV else SAFE.get(code)


def split_combo(text):
    """'C-S-t' -> ('CS', 't'). Raises ValueError for anything keyd would not take."""
    mods, rest = "", text
    while len(rest) > 2 and rest[1] == "-" and rest[0] in MOD_LAYERS:
        mods, rest = mods + rest[0], rest[2:]
    if rest not in NAME_TO_CODE:
        raise ValueError(f"{text!r} is not a key keyd knows.")
    return mods, rest


def combo_label(text):
    mods, key = split_combo(text)
    return " + ".join([MOD_WORDS[m] for m in mods] + [label(key)])


def type_char(char):
    """The key that types this character on a US layout."""
    if char == " ":
        return "space"
    if char == "\n":
        return "enter"
    if char == "\t":
        return "tab"
    if char.isascii() and char.isalpha():
        return char.lower() if char.islower() else f"S-{char.lower()}"
    for plain, shifted in _SHIFTED.items():
        if char in (plain, shifted):
            name = SAFE[NAME_TO_CODE[plain]]
            return name if char == plain else f"S-{name}"
    raise ValueError(f"{char!r} cannot be typed by a macro: only the characters of a US "
                     "keyboard can.")


def _rows():
    """Key positions of a full-size ANSI board, as (code, x, y, width, height)."""
    g = 0.0                               # a gap is written as a negative number
    rows = [
        (0, [1, -1, 59, 60, 61, 62, -.5, 63, 64, 65, 66, -.5, 67, 68, 87, 88, -.25, 99, 70, 119]),
        (1.3, [41, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, (14, 2), -.25, 110, 102, 104,
               -.25, 69, 98, 55, 74]),
        (2.3, [(15, 1.5), 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, (43, 1.5), -.25,
               111, 107, 109, -.25, 71, 72, 73, (78, 1, 2)]),
        (3.3, [(58, 1.75), 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, (28, 2.25), -3.5,
               75, 76, 77]),
        (4.3, [(42, 2.25), 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, (54, 2.75), -1.25, 103,
               -1.25, 79, 80, 81, (96, 1, 2)]),
        (5.3, [(29, 1.25), (125, 1.25), (56, 1.25), (57, 6.25), (100, 1.25), (126, 1.25),
               (127, 1.25), (97, 1.25), -.25, 105, 108, 106, -.25, (82, 2), 83]),
    ]
    out = []
    for y, row in rows:
        x = g
        for item in row:
            if isinstance(item, (int, float)) and (item < 0):
                x -= item
                continue
            code, width, height = (*item, 1)[:3] if isinstance(item, tuple) else (item, 1, 1)
            out.append((code, x, y, width, height))
            x += width
    return out


LAYOUT = _rows()
BOARD = {code for code, *_ in LAYOUT}
SHORT = {1: "Esc", 14: "Backspace", 15: "Tab", 28: "Enter", 29: "Ctrl", 97: "Ctrl", 42: "Shift",
         54: "Shift", 56: "Alt", 100: "AltGr", 125: "Super", 126: "Super", 127: "Menu",
         57: "", 58: "Caps", 99: "PrtSc", 70: "ScrLk", 119: "Pause", 110: "Ins", 102: "Home",
         104: "PgUp", 111: "Del", 107: "End", 109: "PgDn", 103: "\u2191", 105: "\u2190",
         108: "\u2193", 106: "\u2192", 69: "Num", 98: "/", 55: "*", 74: "-", 78: "+",
         96: "Ent", 83: ".", **{c: str(n) for n, c in
                                enumerate((82, 79, 80, 81, 75, 76, 77, 71, 72, 73))}}


def short(code):
    return SHORT.get(code, CODE_TO_KEYD.get(code, str(code)).upper())
