# shelf

I'm lazy and I didn't want to use my tool [gom](https://github.com/bedeaf/gom) in a terminal
just to play games, lol. So I made this.

![shelf: the library](art/shelf-library.png)

![shelf: the archive view (game names and covers blurred)](art/shelf-archive.png)

shelf is a small GTK window for your games. It keeps them with their cover art, starts them
through gom, so every launch still goes into gom's sandbox, and counts how long you play.

## Install

You need [gom](https://github.com/bedeaf/gom) in your `PATH` (or point `GOM=` at it),
`python3` with PyGObject for GTK 3, and pycairo. Optional: `7z` and `zstd` to unpack some
archive downloads, Pillow to show WebP pictures.

```sh
git clone https://github.com/bedeaf/shelf
cd shelf && make install          # ~/.local/bin/shelf, its icon and a menu entry
shelf
```

Or take the single `shelf` file from the [latest release](https://github.com/bedeaf/shelf/releases/latest)
and put it anywhere in your `PATH`. `make uninstall` removes what `make install` added; your
library in `~/.local/share/shelf/` stays.

From a terminal or dmenu:

```sh
shelf --list                                       # titles, most recently played first
shelf --run "$(shelf --list | dmenu -i -p play)"   # play time is counted here too
```

## What it does

- **Import:** point it at a folder such as `~/Games` and every subfolder gom can start becomes a
  game. An installed game wins over the installer lying next to it. Loose installers are left
  out, because a game sees every file next to it: give each one its own folder.
- **Archive:** the *Archive* view lists the games of the archive.org collection gom was
  made for. Pictures come straight from archive.org into memory and are never written to disk.
  *Install* downloads the game (checked against archive.org's md5, resumed after a dropped
  connection) and unpacks it into `~/Games/<title>` without running anything from it: GOG
  installers are unzipped, LinuxRuleZ! installers have their embedded `tar.zst` read out, and
  `.tar`, `.zip` and `.7z` archives are unpacked with checks against paths and links that point
  outside. An installer shelf can't read is kept as is and runs in the sandbox on the first
  start. Removing such a game from the shelf can delete its folder too.
- **Covers:** looked up once per game on the Steam store, then Wikipedia. Only the title is
  sent. *Choose a cover* shows every hit to pick from; you can also drop an image (or a picture
  dragged out of the browser) on a game. Downloads must be JPEG, PNG or WebP, are checked for
  size before they are decoded, and are re-encoded before they are kept. Turn lookups off in the
  menu or with `SHELF_OFFLINE=1`.
- **Several programs in one folder:** shelf asks once which one starts the game. The others
  (DUSK and DUSKWORLD, for example) are under *Start another program* in the game's menu.
- **Installers:** after an installer ran in a profile, shelf offers to start the installed game
  from then on.
- **Play time, favorites, hidden games, tags and notes**, tabs for recent and unplayed games,
  sorting by name, last played, play time or date added, a details panel, logs, a shell in the
  game's sandbox, and per-game options (windowed, resolution, mouse lock, sound, arguments,
  environment, gamescope flags). Press F1 in the window for the keyboard shortcuts.
- **Missing libraries:** before a game's first start shelf reads its programs' ELF headers (it
  runs nothing) and names the libraries your system lacks, with the install command for your
  distribution (Void, Debian/Ubuntu, Arch, Fedora, openSUSE, Gentoo), 32-bit packages included.
- **Logs** last until shelf closes; then they are deleted, except for games that are still running.
- **History:** a game you remove from the shelf is remembered with its play time and dates; add or
  install it again and they come back. The Archive's *History* tab lists what you installed before.
- **Icon:** drawn by the program itself (`art/shelf-icon.md` says how; open
  `art/shelf-icon.html` to try other seeds). `shelf --icon FILE.png 256` writes it out.
- **Several shelves at once:** the window and `shelf --run` change the library under a lock, so
  they never undo each other. If you close the window while a game runs, the next shelf keeps
  counting that run.

## Files

```
shelf                  the program (python3, GTK 3), one file
tests/shelf_test.py    tests that need no display: make check
art/                   the icon's idea, a seed explorer for it, and the screenshots
shelf.desktop          menu entry, installed by make install
```

Everything shelf keeps lives in `~/.local/share/shelf/`: the library (`games.json`), settings,
covers and the archive list.

## Disclaimer

A hobby project I made for myself. Games still run with all of gom's protections and limits,
read gom's README for those. The archive view lists what an archive.org collection offers;
what you download from it is your own business. The software is provided "as is", without any
warranty (see [LICENSE](LICENSE)).
