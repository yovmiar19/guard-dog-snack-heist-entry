# World's Worst Guard Dog: The Snack Heist

[![make.fun bounty](https://make.fun/badge/u-ikancesi-world-s-worst-guard-dog-the-snack-heist-525e4e1a.svg)](https://make.fun/bounty/u-ikancesi-world-s-worst-guard-dog-the-snack-heist-525e4e1a)
[![rank](https://make.fun/badge/u-ikancesi-world-s-worst-guard-dog-the-snack-heist-525e4e1a/yovmiar19/guard-dog-snack-heist-entry/rank.svg)](https://make.fun/bounty/u-ikancesi-world-s-worst-guard-dog-the-snack-heist-525e4e1a)
[![reward](https://make.fun/badge/u-ikancesi-world-s-worst-guard-dog-the-snack-heist-525e4e1a/yovmiar19/guard-dog-snack-heist-entry/reward.svg)](https://make.fun/bounty/u-ikancesi-world-s-worst-guard-dog-the-snack-heist-525e4e1a)

A single original, completely wordless comedy illustration generated with
pure standard-library Python (no third-party packages). The world's worst guard dog — a big, dopey, proudly
grinning brown dog in a plain navy guard cap — enthusiastically helps a smug
little raccoon rob the kitchen: he pulls a red wagon overflowing with snack
sacks while the raccoon rides on top, holding a giant chocolate-chip cookie
aloft like a trophy and giving a thumbs-up. Behind them, the kitchen counter
tells the story: an open cabinet, an empty cookie jar knocked on its side,
and a trail of crumbs leading straight to the wagon.

The image contains no text, captions, speech bubbles, labels, signage, or
letters/numbers of any kind, and is staged to read clearly at thumbnail size.

## Run

Requires only Python 3 (standard library):

```sh
python3 main.py
```

This writes a 1024x1024 PNG to `/output/entry.png` when the `/output`
directory exists, otherwise to `./entry.png`. An optional output path can be
passed as an argument:

```sh
python3 main.py path/to/entry.png
```

The scene is drawn entirely with a small built-in scanline shape renderer
at 2x supersampling, box-downscaled for smooth edges, and encoded as PNG
with zlib. No external assets or network access are used.

## License

MIT — see [LICENSE](LICENSE).
