#!/usr/bin/env python3
"""Print the Corne's layers as JSON for the layout sheet.

Reads the layout and every layer's keycodes from the keyboard over Vial's raw
HID interface (read-only queries; works while the board is locked). When the
keyboard is unplugged, prints the copy saved by the last successful read.
"""
import glob, json, lzma, math, os, select, struct, sys, tempfile

VENDOR = "00004653"  # foostan
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")),
                     "io.github.betterthinker.corne-layers", "keymap.json")
# Limits on what a keyboard may send, so a faulty or hostile device cannot
# make this helper or the shell use unbounded memory.
MAX_DEFINITION = 64 * 1024      # compressed layout definition
MAX_LAYOUT_JSON = 512 * 1024    # layout definition once unpacked
MAX_LAYOUT_ITEMS = 1024         # KLE rows and entries walked
MAX_KEYS = 64                   # physical keys drawn (a Corne has 42 to 46)
MAX_OUTPUT = 200 * 1024         # JSON printed, cached, or read back from the cache

BASIC = {
    0x28: "Enter", 0x29: "Esc", 0x2A: "Bksp", 0x2B: "Tab", 0x2C: "Space", 0x2D: "-", 0x2E: "=",
    0x2F: "[", 0x30: "]", 0x31: "\\", 0x33: ";", 0x34: "'", 0x35: "`", 0x36: ",", 0x37: ".",
    0x38: "/", 0x39: "Caps", 0x46: "PrtSc", 0x47: "ScrLk", 0x48: "Pause", 0x49: "Ins",
    0x4A: "Home", 0x4B: "PgUp", 0x4C: "Del", 0x4D: "End", 0x4E: "PgDn", 0x4F: "→",
    0x50: "←", 0x51: "↓", 0x52: "↑", 0x65: "Menu",
    0xA8: "Mute", 0xA9: "Vol+", 0xAA: "Vol-", 0xAB: "Next", 0xAC: "Prev", 0xAE: "Play",
    0xBD: "Bri+", 0xBE: "Bri-",
    0xE0: "Ctrl", 0xE1: "Shift", 0xE2: "Alt", 0xE3: "Super",
    0xE4: "Ctrl", 0xE5: "Shift", 0xE6: "AltGr", 0xE7: "Super",
}
SHIFTED = {
    0x1E: "!", 0x1F: "@", 0x20: "#", 0x21: "$", 0x22: "%", 0x23: "^", 0x24: "&", 0x25: "*",
    0x26: "(", 0x27: ")", 0x2D: "_", 0x2E: "+", 0x2F: "{", 0x30: "}", 0x31: "|", 0x33: ":",
    0x34: '"', 0x35: "~", 0x36: "<", 0x37: ">", 0x38: "?",
}
SPECIAL = {
    0x7C00: "Boot", 0x7C01: "Reboot", 0x7C16: "GEsc", 0x7C77: "Lower", 0x7C78: "Upper",
    0x7820: "RGB", 0x7821: "Mode+", 0x7822: "Mode-", 0x7823: "Hue+", 0x7824: "Hue-",
    0x7825: "Sat+", 0x7826: "Sat-", 0x7827: "Bri+", 0x7828: "Bri-", 0x7829: "Spd+", 0x782A: "Spd-",
}
MODS = ((0x01, "C"), (0x02, "S"), (0x04, "A"), (0x08, "G"))


def basic(kc):
    if 0x04 <= kc <= 0x1D:
        return chr(ord("A") + kc - 0x04)
    if 0x1E <= kc <= 0x27:
        return "1234567890"[kc - 0x1E]
    if 0x3A <= kc <= 0x45:
        return "F%d" % (kc - 0x39)
    return BASIC.get(kc, "%02X" % kc)


def label(kc):
    """(text, kind) for a QMK keycode, in Vial protocol 6 numbering."""
    if kc == 0x0000:
        return "", "none"
    if kc == 0x0001:
        return "", "trans"
    if kc in SPECIAL:
        return SPECIAL[kc], "layer" if kc in (0x7C77, 0x7C78) else "special"
    if kc <= 0x00FF:
        return basic(kc), "mod" if 0xE0 <= kc <= 0xE7 else "key"
    if kc <= 0x1FFF:  # modifier + key
        mods, key = (kc >> 8) & 0x0F, kc & 0xFF
        if mods == 0x02 and key in SHIFTED:
            return SHIFTED[key], "key"
        return "".join(n for bit, n in MODS if mods & bit) + "+" + basic(key), "key"
    if kc <= 0x3FFF:  # mod-tap
        return basic(kc & 0xFF), "key"
    if kc <= 0x4FFF:  # layer-tap
        return "%s / L%d" % (basic(kc & 0xFF), (kc >> 8) & 0x0F), "layer"
    for base, name in ((0x5200, "TO"), (0x5220, "MO"), (0x5240, "DF"), (0x5260, "TG"),
                       (0x5280, "OSL"), (0x52C0, "TT")):
        if base <= kc <= base + 0x1F:
            return "%s %d" % (name, kc - base), "layer"
    return "%04X" % kc, "special"


def find_device():
    for sysdir in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(sysdir + "/device/uevent") as f:
                if ":" + VENDOR + ":" not in f.read():
                    continue
            with open(sysdir + "/device/report_descriptor", "rb") as f:
                if f.read(3) != b"\x06\x60\xff":  # raw HID usage page
                    continue
        except OSError:
            continue
        return "/dev/" + os.path.basename(sysdir)
    return None


def read_keyboard(path):
    fd = os.open(path, os.O_RDWR)
    try:
        def ask(*data):
            os.write(fd, bytes([0] + list(data) + [0] * (32 - len(data))))
            if not select.select([fd], [], [], 1)[0]:
                raise OSError("keyboard did not answer")
            return os.read(fd, 64)

        size = struct.unpack("<I", ask(0xFE, 0x01)[:4])[0]
        if not 0 < size <= MAX_DEFINITION:
            raise OSError("bad definition size")
        blob, block = b"", 0
        while len(blob) < size:
            blob += ask(0xFE, 0x02, *struct.pack("<I", block))
            block += 1
        unpacker = lzma.LZMADecompressor()
        text = unpacker.decompress(blob[:size], max_length=MAX_LAYOUT_JSON)
        if not unpacker.eof:
            raise OSError("layout definition too large or truncated")
        definition = json.loads(text)
        rows, cols = int(definition["matrix"]["rows"]), int(definition["matrix"]["cols"])
        layers = ask(0x11)[1]
        if not (0 < rows <= 32 and 0 < cols <= 32 and 0 < layers <= 32):
            raise OSError("bad matrix")
        options = struct.unpack(">I", ask(0x02, 0x02)[2:6])[0]
        total, raw, offset = layers * rows * cols * 2, b"", 0
        while offset < total:
            count = min(28, total - offset)
            raw += ask(0x12, offset >> 8, offset & 0xFF, count)[4:4 + count]
            offset += count
        codes = struct.unpack(">%dH" % (total // 2), raw)
        return definition, rows, cols, layers, options, codes
    finally:
        os.close(fd)


def physical_keys(definition, options):
    """Key positions from the KLE layout, keeping the chosen layout options."""
    labels = definition["layouts"].get("labels", [])
    rows = definition["layouts"]["keymap"]
    if not isinstance(labels, list) or not isinstance(rows, list):
        raise ValueError("bad layout")
    if len(labels) > 32 or sum(len(row) for row in rows if isinstance(row, list)) > MAX_LAYOUT_ITEMS:
        raise ValueError("layout too large")
    chosen, shift = {}, 0
    for index in range(len(labels) - 1, -1, -1):  # last option sits in the low bits
        choices = len(labels[index]) - 1 if isinstance(labels[index], list) else 2
        bits = max(1, (choices - 1).bit_length())
        chosen[index] = (options >> shift) & ((1 << bits) - 1)
        shift += bits
    keys, y = [], 0.0
    r, rx, ry = 0.0, 0.0, 0.0
    for row in rows:
        if not isinstance(row, list):
            continue
        x, w, h = rx, 1.0, 1.0
        for item in row:
            if isinstance(item, dict):
                if "r" in item:
                    r = item["r"]
                if "rx" in item or "ry" in item:  # a new rotated cluster starts at its origin
                    rx, ry = item.get("rx", rx), item.get("ry", ry)
                    x, y = rx, ry
                x += item.get("x", 0)
                y += item.get("y", 0)
                w, h = item.get("w", w), item.get("h", h)
                continue
            parts = str(item).split("\n")
            option = parts[3] if len(parts) > 3 else ""
            encoder = len(parts) > 9 and parts[9] == "e"
            keep = not encoder
            if keep and option:
                group, choice = (int(v) for v in option.split(","))
                keep = chosen.get(group, 0) == choice
            if keep and "," in parts[0]:
                kr, kc = (int(v) for v in parts[0].split(","))
                # Center of the key after turning it around the cluster's origin.
                angle = math.radians(r)
                dx, dy = x + w / 2 - rx, y + h / 2 - ry
                if len(keys) >= MAX_KEYS:
                    raise ValueError("too many keys")
                keys.append({"row": kr, "col": kc, "w": w, "h": h, "r": r,
                             "cx": rx + dx * math.cos(angle) - dy * math.sin(angle),
                             "cy": ry + dx * math.sin(angle) + dy * math.cos(angle)})
            x += w
            w, h = 1.0, 1.0
        y += 1
    left = min(k["cx"] - k["w"] / 2 for k in keys)
    top = min(k["cy"] - k["h"] / 2 for k in keys)
    for k in keys:
        k["cx"] -= left
        k["cy"] -= top
    return keys


def build():
    path = find_device()
    if not path:
        raise OSError("no Corne found")
    definition, rows, cols, layers, options, codes = read_keyboard(path)
    keys = physical_keys(definition, options)
    out = []
    flat = [codes[(k["row"]) * cols + k["col"]] for k in keys]
    tri = 0x7C77 in flat and 0x7C78 in flat
    roles = {0: "base", 1: "lower", 2: "upper", 3: "adjust"} if tri else {0: "base"}
    for layer in range(layers):
        drawn, used = [], False
        for k in keys:
            text, kind = label(codes[(layer * rows + k["row"]) * cols + k["col"]])
            used = used or kind not in ("none", "trans")
            drawn.append({"cx": round(k["cx"], 3), "cy": round(k["cy"], 3), "w": k["w"],
                          "h": k["h"], "r": k["r"], "label": text[:12], "kind": kind})
        if used:
            out.append({"index": layer, "role": roles.get(layer, ""), "keys": drawn})
    return {
        "name": str(definition.get("name", "Corne"))[:40],
        "width": round(max(k["cx"] + k["w"] / 2 for k in keys), 3),
        "height": round(max(k["cy"] + k["h"] / 2 for k in keys), 3),
        "layers": out,
        "live": True,
    }


def save_cache(text):
    """Write the cache through a new private temp file, then rename it into place.

    mkstemp creates the file exclusively, so a symlink planted in the cache
    folder is never followed.
    """
    folder = os.path.dirname(CACHE)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=folder, prefix=".keymap-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(temp, CACHE)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def load_cache():
    with open(CACHE, "rb") as f:
        raw = f.read(MAX_OUTPUT + 1)
    if len(raw) > MAX_OUTPUT:
        raise ValueError("cache too large")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("bad cache")
    return data


def main():
    try:
        text = json.dumps(build())
        if len(text) > MAX_OUTPUT:
            raise ValueError("keymap too large")
        try:
            save_cache(text)
        except OSError:
            pass  # still show the live keymap when the cache cannot be written
    except Exception as error:  # unplugged, busy, or an unexpected answer
        try:
            data = load_cache()
            data["live"] = False
            text = json.dumps(data)
        except (OSError, ValueError):
            print(json.dumps({"error": str(error)[:120], "layers": []}))
            return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
