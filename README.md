# Corne Layers

An Omarchy shell overlay that shows every layer of a **Corne v4** keyboard
(foostan) running **Vial** firmware. Press a hotkey and a sheet opens with the
board drawn as it is, angled thumb keys included, one tab per layer.

![Corne Layers](preview.png)

- The keymap is read **live from the keyboard** each time the sheet opens, so
  changes made in Vial show up right away. Nothing is hard-coded.
- Layer keys (Lower, Upper, layer-taps, MO/TG/TO…) are highlighted.
- On higher layers, a transparent key shows the base-layer key it falls
  through to, faded; unused keys are dimmed.
- If the keyboard is unplugged, the last keymap read is shown, with a note.

Keys: **←/→**, **Tab** or **1–9** switch layer; **Esc** or a click outside
closes the sheet.

It does not follow layer switches on its own: stock Vial firmware does not tell
the computer which layer is active, so the sheet opens on a hotkey.

## Requirements

- Omarchy with the Quickshell-based Omarchy shell.
- `python3` (standard library only).
- A foostan Corne v4 (USB vendor ID `4653`) with Vial firmware, connected over USB.
- Read/write access for your user to the keyboard's raw HID device. Vial needs
  the same access, so if Vial already works on this machine you are set.
  Otherwise, as root, create `/etc/udev/rules.d/70-corne-vial.rules` with:

  ```
  KERNEL=="hidraw*", SUBSYSTEM=="hidraw", ATTRS{idVendor}=="4653", MODE="0660", TAG+="uaccess"
  ```

  then replug the keyboard.

The helper `corne-keymap.py` only sends Vial's **read** queries (protocol
version, layout definition, layer count, keymap). It never writes to the
keyboard, needs no unlock, and works while Vial is open. It caches the last
keymap read in `~/.cache/io.github.betterthinker.corne-layers/`.

## Install

```bash
omarchy plugin add https://github.com/betterthinker/omarchy-corne-layers.git --enable
```

Then bind a hotkey in `~/.config/hypr/bindings.lua` (Super+H here; pick any
free key from `omarchy menu keybindings --print`):

```lua
o.bind("SUPER + H", "Corne layers", { panel = "io.github.betterthinker.corne-layers" })
```

Or open it from a terminal:

```bash
omarchy-shell shell toggle io.github.betterthinker.corne-layers
```

## Remove

```bash
omarchy plugin remove io.github.betterthinker.corne-layers
rm -rf ~/.cache/io.github.betterthinker.corne-layers
```

and delete the `o.bind(...)` line from `~/.config/hypr/bindings.lua`.

## Other boards

The layout and keymap come from the board itself, so other Vial boards may
work too (only the Corne v4 is tested). To try one, change `VENDOR` at the top of
`corne-keymap.py` to its USB vendor ID. Layer names (Base, Lower, Upper,
Adjust) are used when the board has Lower and Upper keys; otherwise layers are
numbered.

## License

MIT
