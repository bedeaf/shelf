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
archive downloads (they run in a bwrap sandbox with no network and no home, and bwrap comes
with gom anyway), Pillow to show WebP pictures.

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
  out, because a game sees every file next to it: give each one its own folder. Games that an
  installer put into a gom profile are found too, also on the profile's Wine drive C: (in
  `Program Files`, inside a publisher folder). Windows setup programs (`setup.exe`,
  `autorun.exe`…) count as installers.
- **Archive:** the *Archive* view lists Linux games on archive.org from several sources: the
  PhoeNix Games Lab collection gom was made for, GOG and LinuxRuleZ! uploads, and items tagged
  as Linux games. Two Windows sources list game demos and games tagged freeware; gom runs them
  with Wine in its sandbox. No source lists titles that name cracks, repacks, keygens, trainers or
  warez groups: third parties altered those programs, the usual way malware travels with games.
  *From* shows one source at a time; *Archive sources…* in the menu turns them
  on and off and adds your own (an archive.org link, an item or collection name, or search
  words). An item found by several sources is listed once. Guides, uploads for other systems and
  tiny items are left out. Pictures come straight from archive.org into memory and are never
  written to disk. *Install* downloads the game (checked against archive.org's md5, resumed
  after a dropped connection) and unpacks it into `~/Games/<title>` without running anything
  from it: GOG installers are unzipped (the big files they keep in pieces are joined, the job
  their post-install script would do), LinuxRuleZ! installers have their embedded `tar.zst` read
  out, installers bundled in an archive (a game's installer with its DLC installers) are
  unpacked the same way, the DLC over the game, and `.tar`, `.zip`, `.7z`, `.rar` and `.iso` archives are
  unpacked with checks against paths and links that point outside, and against the archive's own
  checksums. Programs that come out without their executable bit (GOG keeps some so) get it. An
  installer shelf can't read, and a Windows `.exe`, is kept as is and runs in the sandbox on the first start. Removing
  such a game from the shelf can delete its folder too.
- **Not every download is a game:** an archive item often holds DLC, mods, translations,
  libraries, soundtracks or artbooks next to the game, one installer per language, or several
  games of a series. shelf tells them apart by name, and for zips and GOG installers by reading
  their table of contents straight from archive.org (a few kilobytes, nothing is downloaded).
  The panel lists the games to pick one from, and the add-ons and extras to tick; the DLC for
  the picked game and your language come ticked. DLC and ticked mods are unpacked over the
  game, extras go into its `Extras/` folder, and of a libraries download only the libraries your
  system lacks are kept, in the game's `shelf-libs/` folder, which the game then finds through
  `LD_LIBRARY_PATH`. Add-ons can also go into a game you installed earlier, and an item that
  holds only add-ons (a mod uploaded on its own) has *Add to a game…* instead of *Install*. A
  DLC is never installed as a game of its own.
- **Damaged downloads:** some old uploads are broken on archive.org itself: their md5 matches,
  but the archive inside cannot be unpacked. shelf says so, deletes the download, remembers it,
  and leaves it out from then on, until a new upload replaces it. A damaged add-on doesn't stop
  its game from being installed; nothing half-unpacked is left in a game's folder.
- **Will it run here?** For an archive game, shelf finds it on the Steam store (only the title is
  sent) and shows its minimum and recommended requirements, Linux ones when Steam has them
  (Windows ones for a Windows download, which runs through Wine).
  Under the *Install* button it guesses how well the game runs on this computer, from four
  levels (*Runs well*, *Should run fine*, *Playable on lower settings*, *May be too slow*) or
  *Will not run* when memory, free disk space or the OpenGL version falls short. Each reason
  is listed. The graphics chip from `glxinfo` is rated against the chips the game asks for with a
  built-in table of rough speeds. Up to 30 of the most helpful Steam reviews and Steam forum
  threads about laptops and integrated graphics are read for what players say about
  performance. When players with weak hardware say it runs, the guess goes a step up; when
  many report problems, a step down. *What players say* quotes a few of them. Reports are kept
  as text for 14 days in `archive/reports.json`. Offline, only kept reports are shown.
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
covers, the archive lists, the archive downloads known to be broken, and the Steam requirement
reports (`archive/reports.json`, text only).

## Disclaimer

A hobby project I made for myself. Games still run with all of gom's protections and limits,
read gom's README for those. The archive view lists what archive.org uploads offer;
what you download from it is your own business. The software is provided "as is", without any
warranty (see [LICENSE](LICENSE)).
