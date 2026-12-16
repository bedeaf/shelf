#!/usr/bin/env python3
"""Tests for shelf that need no display: library, covers, gom integration, command line.
Run: python3 tests/shelf_test.py   (make check runs it too)"""

import fcntl
import importlib.machinery
import importlib.util
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
TMP = tempfile.mkdtemp(prefix="shelf-test-")
os.environ["XDG_DATA_HOME"] = os.path.join(TMP, "data")
os.environ["GOM"] = os.environ.get("GOM") or shutil.which("gom") or "gom"
os.environ["SHELF_OFFLINE"] = "1"
HAVE_GOM = shutil.which(os.environ["GOM"]) is not None
needs_gom = unittest.skipUnless(HAVE_GOM, "gom is not installed (put it in PATH or set GOM)")

loader = importlib.machinery.SourceFileLoader("shelf", os.path.join(ROOT, "shelf"))
spec = importlib.util.spec_from_loader("shelf", loader)
shelf = importlib.util.module_from_spec(spec)
loader.exec_module(shelf)

from gi.repository import GdkPixbuf  # noqa: E402


def mkdir(*parts):
    p = os.path.join(TMP, *parts)
    os.makedirs(p, exist_ok=True)
    return p


def put_elf(path):
    shutil.copy("/bin/true", path)
    os.chmod(path, 0o755)


def put_pe(path):
    """A minimal Windows program header, enough for gom to take it for a game."""
    head = bytearray(256)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 60, 128)
    struct.pack_into("<4sH", head, 128, b"PE\0\0", 0x14c)
    struct.pack_into("<H", head, 150, 0x102)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(head)


def put_script(path, body="echo hi\n"):
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(path, 0o755)


def png(path, w, h, alpha=False):
    pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, alpha, 8, w, h)
    pb.fill(0xd0d0d0ff if not alpha else 0xd0d0d080)
    pb.savev(path, "png", [], [])


def png_header_only(path, w, h):
    """A PNG that claims to be w x h but has no pixel data: enough for the header check."""
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + ihdr
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + chunk
                + struct.pack(">I", zlib.crc32(chunk) & 0xFFFFFFFF))


class Names(unittest.TestCase):
    def test_profile_like_gom(self):
        self.assertEqual(shelf.derive_profile(mkdir("g1", "Dusk", "game")), "Dusk")
        self.assertEqual(shelf.derive_profile(mkdir("g1", "Başka Oyun")), "Ba__ka_Oyun")
        self.assertEqual(shelf.derive_profile(mkdir("g1", ".hidden")), "hidden")
        inside = mkdir("data", "gom", "Prof", "home", "Installed", "bin")
        self.assertEqual(shelf.derive_profile(inside), "Prof")

    @needs_gom
    def test_profile_matches_gom_dry_run(self):
        d = mkdir("g2", "Çılgın Oyun")
        put_elf(os.path.join(d, "run"))
        r = subprocess.run([os.environ["GOM"], "--dry-run", os.path.join(d, "run")],
                           capture_output=True, text=True, timeout=60, check=False)
        if r.returncode != 0:
            self.skipTest("gom --dry-run does not work here: " + r.stderr.strip()[-200:])
        self.assertIn("/gom/%s/" % shelf.derive_profile(d), r.stdout + r.stderr)

    def test_titles(self):
        self.assertEqual(shelf.clean_title("ULTRAKILL (v.17d4) [Unity3D] [Goldberg].sh"), "ULTRAKILL")
        self.assertEqual(shelf.clean_title("DUSK_[Linux,_GOG]"), "DUSK")
        self.assertEqual(shelf.clean_title("Some.Game.Name"), "Some Game Name")
        self.assertEqual(shelf.clean_title("Half-Life 2"), "Half-Life 2")
        self.assertEqual(shelf.title_from_path(mkdir("g3", "Zomboid", "game")), "Zomboid")

    def test_sort_key(self):
        titles = ["Doom 10", "The Doom 2", "doom 2a", "Alpha"]
        self.assertEqual(sorted(titles, key=shelf.sort_key), ["Alpha", "The Doom 2", "doom 2a", "Doom 10"])

    def test_formatting(self):
        self.assertEqual(shelf.fmt_duration(30), "under a minute")
        self.assertEqual(shelf.fmt_duration(25 * 60), "25 min")
        self.assertEqual(shelf.fmt_duration(3 * 3600), "3 h")
        self.assertEqual(shelf.fmt_duration(int(3.5 * 3600)), "3.5 h")
        self.assertEqual(shelf.fmt_long_duration(12 * 3600 + 30 * 60), "12 h 30 min")
        self.assertEqual(shelf.fmt_when(time.time()), "today")
        self.assertEqual(shelf.fmt_when(time.time() - 86400), "yesterday")

    def test_env_and_tags(self):
        self.assertEqual(shelf.parse_env("A=1 'B=two words'"), ["A=1", "B=two words"])
        with self.assertRaises(ValueError):
            shelf.parse_env("1BAD=x")
        self.assertEqual(shelf.parse_tags("fps, FPS ,  co-op,,"), ["fps", "co-op"])

    def test_sanitize(self):
        self.assertEqual(shelf.sanitize("\x1b[31mred\x1b[0m\r\nok\x07\x1b]0;title\x07"), "red\nok")

    def test_similar(self):
        self.assertEqual(shelf.similar("Postal 2", "POSTAL"), 0.0)
        self.assertEqual(shelf.similar("Unreal Tournament 2004", "Unreal Tournament 2003"), 0.0)
        self.assertEqual(shelf.similar("Dusk", "DUSK"), 1.0)
        self.assertGreater(shelf.similar("Quake III Arena", "Quake III: Arena"), 0.88)


class Covers(unittest.TestCase):
    def test_portrait_is_cropped(self):
        src = os.path.join(TMP, "tall.png")
        png(src, 300, 600, alpha=True)
        name = shelf.import_cover(src, "x1", untrusted=True)
        pb = GdkPixbuf.Pixbuf.new_from_file(os.path.join(shelf.COVERS, name))
        self.assertEqual((pb.get_width(), pb.get_height()), (shelf.COVER_W, shelf.COVER_H))
        self.assertFalse(pb.get_has_alpha())
        self.assertTrue(name.endswith(".jpg"))

    def test_wide_is_letterboxed(self):
        src = os.path.join(TMP, "wide.png")
        png(src, 800, 200)
        pb = GdkPixbuf.Pixbuf.new_from_file(os.path.join(shelf.COVERS, shelf.import_cover(src, "x2")))
        px = pb.get_pixels()
        stride, mid = pb.get_rowstride(), shelf.COVER_H // 2
        self.assertLess(px[0], 16)                              # black bar on top
        self.assertGreater(px[mid * stride + 300 * 3], 150)     # picture in the middle

    def test_untrusted_formats_and_bombs(self):
        bmp = os.path.join(TMP, "x.bmp")
        GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 20, 20).savev(bmp, "bmp", [], [])
        with self.assertRaises(ValueError):
            shelf.import_cover(bmp, "x3", untrusted=True)
        shelf.import_cover(bmp, "x3", untrusted=False)          # fine when you pick it yourself
        bomb = os.path.join(TMP, "bomb.png")
        png_header_only(bomb, 20000, 20000)
        with self.assertRaises(ValueError):
            shelf.import_cover(bomb, "x4", untrusted=True)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(TMP, "lib-%d.json" % time.time_ns())

    def test_two_writers_keep_both_changes(self):
        a = shelf.Library(self.path)
        with a.edit():
            gid = a.add({"title": "T", "path": "/x"})["id"]
        b = shelf.Library(self.path)                 # e.g. `shelf --run` in a terminal
        a.update(gid, favorite=True)
        b.update(gid, playtime=60)                   # b's copy is stale; it must reload first
        a.reload()
        self.assertEqual((a.get(gid)["favorite"], a.get(gid)["playtime"]), (True, 60))

    def test_broken_file_is_kept(self):
        with open(self.path, "w") as f:
            f.write("{not json")
        lib = shelf.Library(self.path)
        self.assertEqual(lib.games, [])
        self.assertIn("could not be read", lib.warning)
        self.assertTrue([n for n in os.listdir(TMP) if n.startswith(os.path.basename(self.path) + ".broken-")])

    def test_history_survives_removal(self):
        lib = shelf.Library(self.path)
        with lib.edit():
            gid = lib.add({"title": "Old", "path": "/games/Old", "archive": "old-item"})["id"]
        lib.update(gid, playtime=3600, sessions=4, last_played=111)
        with lib.edit():
            lib.delete(gid)
        again = shelf.Library(self.path)            # what is on disk, not just in memory
        self.assertEqual(again.history["archive:old-item"]["playtime"], 3600)
        self.assertIn("removed", again.history["archive:old-item"])
        with again.edit():
            g = again.add({"title": "Old", "path": "/elsewhere/Old", "archive": "old-item"})
        self.assertEqual((g["playtime"], g["sessions"], g["last_played"]), (3600, 4, 111))
        self.assertNotIn("removed", again.history["archive:old-item"])
        with again.edit():
            h = again.add({"title": "Other", "path": "/games/Other"})
        self.assertNotIn("playtime", h)

    def test_bad_entries_are_skipped(self):
        with open(self.path, "w") as f:
            json.dump({"games": [{"id": "a", "title": "ok", "path": "/p"}, {"id": 5}, "junk"]}, f)
        self.assertEqual([g["id"] for g in shelf.Library(self.path).games], ["a"])

    def test_find(self):
        lib = shelf.Library(self.path)
        with lib.edit():
            for t in ("Dusk", "Dusk World", "Zomboid"):
                lib.add({"title": t, "path": "/x"})
        self.assertEqual([g["title"] for g in lib.find("dusk")], ["Dusk"])
        self.assertEqual([g["title"] for g in lib.find("zom")], ["Zomboid"])
        self.assertEqual(len(lib.find("u")), 2)

    def test_book_run(self):
        g = {"session": {"start": 1}}
        shelf.book_run(g, 100, 100 + 3600, True, 0)
        self.assertEqual((g["playtime"], g["sessions"], g["last_error"], g["session"]), (3600, 1, None, None))
        shelf.book_run(g, 0, 3, True, 1)
        self.assertIn("quit after 3 s", g["last_error"])
        self.assertEqual(g["sessions"], 2)
        shelf.book_run(g, 0, 2, True, 143)           # stopped by shelf: not an error
        self.assertIsNone(g["last_error"])
        shelf.book_run(g, 0, 1, False, 3, "several launchers in /x")
        self.assertEqual((g["last_error"], g["playtime"]), ("several launchers in /x", 3605))


class GomTests(unittest.TestCase):
    gom = os.environ["GOM"]

    def test_parse_run_log(self):
        r = shelf.parse_run_log("gom: warning: x\ngom: running 'a.sh' as profile 'P' (log: l)\n"
                                "gom: new game folder in the private home: /d/home/Game\n"
                                "gom: error: boom\n")
        self.assertEqual((r["started"], r["errors"], r["installed"]), (True, ["boom"], ["/d/home/Game"]))

    @needs_gom
    def test_launchers(self):
        one, two, none = mkdir("l", "One", "game"), mkdir("l", "Two"), mkdir("l", "None")
        put_elf(os.path.join(one, "One.x86_64"))
        put_elf(os.path.join(one, "OneWorld.x86_64"))
        put_elf(os.path.join(two, "alpha"))
        put_elf(os.path.join(two, "beta"))
        self.assertEqual(shelf.gom_launchers(self.gom, one), ("ok", ["One.x86_64", "OneWorld.x86_64"]))
        self.assertEqual(shelf.gom_launchers(self.gom, two)[0], "choose")
        self.assertEqual(shelf.gom_launchers(self.gom, none), ("none", []))

    @needs_gom
    def test_find_game_and_scan(self):
        root = mkdir("scan")
        put_elf(os.path.join(mkdir("scan", "Deep", "game"), "Deep.x86_64"))
        put_script(os.path.join(mkdir("scan", "Inst"), "inst-setup.sh"))
        mkdir("scan", "Empty")
        put_script(os.path.join(root, "loose.sh"))
        self.assertEqual(shelf.find_game(self.gom, os.path.join(root, "Deep"))[0],
                         os.path.join(root, "Deep", "game"))
        prof = mkdir("data", "gom", "Remembered")
        target = mkdir("elsewhere", "Rem")
        put_elf(os.path.join(target, "rem"))
        with open(os.path.join(prof, "game.path"), "w") as f:
            f.write(os.path.join(target, "rem") + "\n")
        found, skipped, loose = shelf.scan_games(self.gom, root, {os.path.join(root, "Inst"): "Inst"})
        titles = sorted(c["title"] for c in found)
        self.assertEqual(titles, ["Deep", "Remembered"])
        self.assertEqual((skipped, loose), (1, 1))
        dropped, _s, _l = shelf.scan_games(self.gom, None, {}, [os.path.join(root, "Deep")])
        self.assertEqual([c["path"] for c in dropped], [os.path.join(root, "Deep", "game")])
        rem = next(c for c in found if c["title"] == "Remembered")
        self.assertEqual(rem["profile"], "Remembered")

    @needs_gom
    def test_installed_game_beats_its_installer(self):
        both = mkdir("inst", "Both")
        with open(os.path.join(both, "game_1_2_345.sh"), "wb") as f:
            f.write(b"#!/bin/sh\n" + b"\0" * (2 << 20))
        put_elf(os.path.join(mkdir("inst", "Both", "game"), "Both.x86_64"))
        self.assertEqual(shelf.find_game(self.gom, both)[0], os.path.join(both, "game"))
        only = mkdir("inst", "Only")
        shutil.copy(os.path.join(both, "game_1_2_345.sh"), os.path.join(only, "setup.sh"))
        path, note = shelf.find_game(self.gom, only)
        self.assertEqual(path, os.path.join(only, "setup.sh"))
        self.assertIn("installer", note)
        found, skipped, _l = shelf.scan_games(self.gom, os.path.join(TMP, "inst"),
                                              {os.path.join(both, "game"): "Both"})
        from_folder = [c["title"] for c in found if not c["note"].startswith("from gom profile")]
        self.assertEqual((from_folder, skipped), (["Only"], 1))

    def test_windows_setup_programs_are_installers(self):
        for name, want in (("setup.exe", True), ("Setup_Game_1.0.exe", True), ("INSTALL.EXE", True),
                           ("autorun.exe", True), ("GameInstaller.exe", True), ("Game.exe", False),
                           ("settings.exe", False)):
            self.assertEqual(shelf.is_installer(os.path.join(TMP, name)), want, name)

    @needs_gom
    def test_cd_with_only_a_setup_program(self):
        cd = mkdir("wincd", "Old Game")
        put_pe(os.path.join(cd, "SETUP.EXE"))
        put_pe(os.path.join(cd, "AUTORUN.EXE"))
        path, note = shelf.find_game(self.gom, cd)
        self.assertEqual(os.path.dirname(path), cd)
        self.assertIn("installer", note)

    @needs_gom
    def test_games_installed_on_the_wine_drive(self):
        drive = os.path.join(shelf.GOM_DATA, "Old_Game", "home", ".wine", "drive_c")
        put_pe(os.path.join(drive, "Program Files (x86)", "Big Publisher", "Old Game", "OldGame.exe"))
        put_pe(os.path.join(drive, "Program Files", "Internet Explorer", "iexplore.exe"))
        put_pe(os.path.join(drive, "Program Files (x86)", "Windows NT", "Accessories", "wordpad.exe"))
        put_pe(os.path.join(drive, "Games", "Pinball", "pinball.exe"))
        found, _s, _l = shelf.scan_games(self.gom, None, {})
        mine = sorted(c["path"] for c in found if c["profile"] == "Old_Game")
        self.assertEqual(mine, [os.path.join(drive, "Games", "Pinball"),
                                os.path.join(drive, "Program Files (x86)", "Big Publisher", "Old Game")])
        shutil.rmtree(os.path.join(shelf.GOM_DATA, "Old_Game"))

    @needs_gom
    def test_64_bit_folder_first(self):
        root = mkdir("arch", "Retro")
        for d in ("drmfree.i386", "drmfree.x86_64"):
            put_elf(os.path.join(mkdir("arch", "Retro", d), "retro"))
        self.assertEqual(shelf.find_game(self.gom, root)[0], os.path.join(root, "drmfree.x86_64"))

    def test_profile_lock_seen_without_touching_it(self):
        prof = mkdir("data", "gom", "Locked")
        lock = os.path.join(prof, ".lock")
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT, 0o600)
        self.assertFalse(shelf.profile_running("Locked", shelf.held_locks()))
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.assertTrue(shelf.profile_running("Locked", shelf.held_locks()))
        os.close(fd)
        self.assertFalse(shelf.profile_running("Locked", shelf.held_locks()))

    def test_icon(self):
        pb = shelf.shelf_icon(64)
        self.assertEqual((pb.get_width(), pb.get_height()), (64, 64))
        a = shelf.make_shelf(shelf.ICON)
        self.assertEqual(a, shelf.make_shelf(dict(shelf.ICON)))      # same seed, same shelf
        self.assertNotEqual(a, shelf.make_shelf(dict(shelf.ICON, seed=7)))
        lean, nb = a[-1], a[-2]
        # the leaner's face touches its neighbour's top corner
        foot = lean["pts"][0]
        touch_x = foot[0] - nb["h"] * __import__("math").tan(lean["th"])
        self.assertAlmostEqual(touch_x, nb["pts"][1][0], places=9)

    def test_missing_libraries(self):
        if not shutil.which("gcc"):
            self.skipTest("no gcc")
        game = mkdir("deps", "Game")
        lib = mkdir("deps", "Game", "lib")
        src = os.path.join(TMP, "foo.c")
        with open(src, "w") as f:
            f.write("int foo(void){return 1;}\n")
        so = os.path.join(lib, "libfoo-1.2.so")          # file name differs from its soname
        subprocess.run(["gcc", "-shared", "-fPIC", "-Wl,-soname,libfoo.so.1", "-o", so, src], check=True)
        main = os.path.join(TMP, "main.c")
        with open(main, "w") as f:
            f.write("int foo(void); int main(void){return foo();}\n")
        subprocess.run(["gcc", "-o", os.path.join(game, "game"), main, so], check=True)
        # an orphan plugin that needs something absent: nothing loads it, so it must not count
        plug = os.path.join(TMP, "plug.c")
        with open(plug, "w") as f:
            f.write("int bar(void); int baz(void){return bar();}\n")
        bar = os.path.join(TMP, "libbar.so")
        subprocess.run(["gcc", "-shared", "-fPIC", "-Wl,-soname,libbar.so.7", "-o", bar, src], check=True)
        subprocess.run(["gcc", "-shared", "-fPIC", "-o", os.path.join(lib, "plugin.so"), plug, bar], check=True)
        self.assertEqual(shelf.missing_libs(game), {})
        os.unlink(so)
        self.assertEqual(shelf.missing_libs(game), {("libfoo.so.1", 64): ["game"]})
        self.assertEqual(shelf.elf_needs(os.path.join(game, "game"))[:2], (64, ["libfoo.so.1", "libc.so.6"]))
        self.assertIsNone(shelf.elf_needs(src))

    def test_install_commands_per_distribution(self):
        owners = {"libopenal.so.1": {"void": "libopenal", "debian": "libopenal1", "arch": "openal",
                                     "fedora": "openal-soft", "opensuse": "libopenal1", "gentoo": "media-libs/openal"},
                  "libpulse.so.0": {"void": "libpulseaudio", "debian": "libpulse0", "arch": "libpulse",
                                    "fedora": "pulseaudio-libs", "opensuse": "libpulse0",
                                    "gentoo": "media-libs/libpulse"}}
        owner = lambda fam, lib: owners.get(lib, {}).get(fam)     # noqa: E731
        miss = {("libopenal.so.1", 32): ["runner"]}
        expect = {"void": "xbps-install -S libopenal-32bit libpulseaudio-32bit",
                  "debian": "apt install libopenal1:i386 libpulse0:i386",
                  "arch": "pacman -S --needed lib32-openal lib32-libpulse",
                  "fedora": "dnf install openal-soft.i686 pulseaudio-libs.i686",
                  "opensuse": "zypper install libopenal1-32bit libpulse0-32bit",
                  "gentoo": "emerge --ask 'media-libs/openal[abi_x86_32]' 'media-libs/libpulse[abi_x86_32]'"}
        for fam, tail in expect.items():
            cmd = shelf.install_hint(miss, family=fam, owner=owner, have={})
            self.assertTrue(cmd.endswith(tail), (fam, cmd))
        self.assertIn("dpkg --add-architecture i386", shelf.install_hint(miss, "debian", owner, {}))
        self.assertNotIn("libpulse", shelf.install_hint(miss, "arch", owner, {"libpulse.so.0": {32}}))
        self.assertIsNone(shelf.install_hint(miss, None, owner, {}) if shelf.distro()[0] is None else None)

    def test_game_log_diagnosis(self):
        d = shelf.diagnose_game_log
        self.assertIn("libopenal.so.1", d("./runner: error while loading shared libraries: libopenal.so.1: "
                                          "cannot open shared object file: No such file or directory"))
        self.assertIn("'zenity'", d("./start.sh: line 4: zenity: command not found"))
        self.assertIsNone(d("all fine\n"))

    def test_command(self):
        g = {"path": "/g", "profile": "P", "windowed": True, "res": "1280x720", "grab": True,
             "mute": True, "env": ["A=1 2"], "args": "-x 'y z'"}
        self.assertEqual(shelf.gom_command("gom", g),
                         ["gom", "-w", "-r", "1280x720", "-g", "-m", "-e", "A=1 2", "-n", "P", "/g",
                          "--", "-x", "y z"])
        self.assertEqual(shelf.gom_environ({"gamescope": "-F fsr"})["GOM_GAMESCOPE_ARGS"], "-F fsr")


class Archive(unittest.TestCase):
    def test_titles_and_payloads(self):
        self.assertEqual(shelf.ia_title("Trine 2: Complete Story (v2.01 build 425) [Linux, GOG, Archive]"),
                         ("Trine 2: Complete Story", "v2.01 build 425", ["GOG", "Archive"]))
        self.assertEqual(shelf.ia_title("Samorost 2 + Bonus [Linux, Ruffle]")[0], "Samorost 2 + Bonus")
        files = [{"name": "Games/gta.tar.xz", "size": "1290", "source": "original", "md5": "a"},
                 {"name": "Games/old/gta-old.tar.xz", "size": "1300", "source": "original"},
                 {"name": "Games/hq.7z", "size": "10", "source": "original"},
                 {"name": "Images/logo_GTA.jpg", "size": "5", "source": "original"},
                 {"name": "x.tar.xz", "size": "9", "source": "derivative"}]
        c = shelf.payload_candidates(files)
        self.assertEqual([(f["name"], f["role"]) for f in c], [("Games/gta.tar.xz", "game"), ("Games/hq.7z", "mod")])
        self.assertEqual(shelf.default_choice(c, "english"), (c[0], set()))
        self.assertEqual(shelf.logo_file(files), "Images/logo_GTA.jpg")
        self.assertEqual(shelf.strip_html("<p>Hi&amp;<b>there</b></p><script>x</script>"), "Hi& there")

    def make_tree(self, root):
        os.makedirs(os.path.join(root, "Game", "game"), exist_ok=True)
        put_elf(os.path.join(root, "Game", "game", "Game.x86_64"))
        put_script(os.path.join(root, "Game", "uninstall.sh"))

    @needs_gom
    def test_yad_installer(self):
        src = mkdir("yad-src")
        self.make_tree(src)
        tarzst = os.path.join(TMP, "payload.tar.zst")
        subprocess.run("tar -C %s -cf - Game | zstd -q -o %s" % (src, tarzst), shell=True, check=True)
        arcsz = os.path.getsize(tarzst)
        inst = os.path.join(TMP, "Game [LinuxRuleZ!].sh")
        with open(inst, "wb") as f, open(tarzst, "rb") as p:
            f.write(b"#!/bin/bash\n# YAD Simple Installer script\nappsz=1\narcsz=%d\nexit 0\n" % arcsz)
            f.write(b"\0" * 5000 + p.read())
        self.assertEqual(shelf.yad_payload_size(inst), arcsz)
        dest = mkdir("yad-out")
        self.assertEqual(shelf.unpack(inst, dest, lambda: False), ("yad", 0))
        shelf.flatten(dest)
        self.assertTrue(os.access(os.path.join(dest, "game", "Game.x86_64"), os.X_OK))
        self.assertEqual(shelf.find_game(os.environ["GOM"], dest)[0], os.path.join(dest, "game"))

    def test_gog_installer(self):
        inst = os.path.join(TMP, "gog_game_1_2.sh")
        with open(inst, "wb") as f:
            f.write(b"#!/bin/sh\n# Makeself with mojosetup\nexit 0\n" + b"x" * 100)
        with zipfile.ZipFile(inst, "a") as z:
            info = zipfile.ZipInfo("data/noarch/game/run.sh")
            info.external_attr = 0o755 << 16
            z.writestr(info, "#!/bin/sh\n")
            z.writestr("data/noarch/start.sh", "#!/bin/sh\n")
            z.writestr("scripts/evil.sh", "rm -rf ~\n")
        dest = mkdir("gog-out")
        self.assertEqual(shelf.unpack(inst, dest, lambda: False), ("gog", 0))
        self.assertEqual(os.listdir(dest), ["run.sh"])
        self.assertTrue(os.access(os.path.join(dest, "run.sh"), os.X_OK))

    def test_hostile_tar_stays_inside(self):
        import io
        import tarfile
        path = os.path.join(TMP, "evil.tar.xz")
        with tarfile.open(path, "w:xz") as t:
            def add(name, data=b"x", **kw):
                ti = tarfile.TarInfo(name)
                for k, v in kw.items():
                    setattr(ti, k, v)
                ti.size = len(data) if ti.type == tarfile.REGTYPE else 0
                t.addfile(ti, io.BytesIO(data) if ti.type == tarfile.REGTYPE else None)
            add("ok/file.txt")
            add("../escape.txt")
            add("/tmp/shelf-abs-escape.txt")
            add("ok/link", type=tarfile.SYMTYPE, linkname="../../../../etc/passwd")
            add("ok/suid", mode=0o4755)
        dest = mkdir("tar-out")
        kind, skipped = shelf.unpack(path, dest, lambda: False)
        self.assertEqual(kind, "tar")
        self.assertGreaterEqual(skipped, 2)
        self.assertTrue(os.path.isfile(os.path.join(dest, "ok", "file.txt")))
        self.assertFalse(os.path.exists(os.path.join(TMP, "escape.txt")))
        self.assertFalse(os.path.exists("/tmp/shelf-abs-escape.txt"))
        self.assertFalse(os.path.lexists(os.path.join(dest, "ok", "link")))
        self.assertFalse(os.stat(os.path.join(dest, "ok", "suid")).st_mode & 0o4000)

    def test_tar_hard_links(self):
        src = mkdir("hl-src", "G")
        put_elf(os.path.join(src, "a"))
        os.link(os.path.join(src, "a"), os.path.join(src, "b"))
        arc = os.path.join(TMP, "hl.tar.gz")
        subprocess.run(["tar", "-C", os.path.dirname(src), "-czf", arc, "G"], check=True)
        dest = mkdir("hl-out")
        self.assertEqual(shelf.unpack(arc, dest, lambda: False), ("tar", 0))
        self.assertTrue(os.access(os.path.join(dest, "G", "b"), os.X_OK))

    def test_7z(self):
        if not shutil.which("7z"):
            self.skipTest("no 7z")
        src = mkdir("7z-src")
        self.make_tree(src)
        arc = os.path.join(TMP, "g.7z")
        subprocess.run(["7z", "a", "-bd", arc, os.path.join(src, "Game")], capture_output=True, check=True)
        dest = mkdir("7z-out")
        self.assertEqual(shelf.unpack(arc, dest, lambda: False)[0], "7z")
        self.assertTrue(os.path.isfile(os.path.join(dest, "Game", "game", "Game.x86_64")))

    def test_download_checks_md5(self):
        import hashlib
        src = os.path.join(TMP, "dl-src.bin")
        with open(src, "wb") as f:
            f.write(os.urandom(300000))
        good = hashlib.md5(open(src, "rb").read()).hexdigest()
        part = os.path.join(TMP, "dl.part")
        shelf.download("file://" + src, part, 300000, good, lambda *a: None, lambda: False)
        self.assertEqual(os.path.getsize(part), 300000)
        os.unlink(part)
        with self.assertRaises(ValueError):
            shelf.download("file://" + src, part, 300000, "0" * 32, lambda *a: None, lambda: False)
        self.assertFalse(os.path.exists(part))

    def test_download_resumes_after_a_dropped_connection(self):
        import hashlib
        import http.server
        import threading
        data = os.urandom(400000)
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                rng = self.headers.get("Range")
                seen.append(rng)
                start = int(rng[6:-1]) if rng else 0
                body = data[start:]
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if not rng:
                    self.wfile.write(body[:150000])      # then hang up mid-file
                    self.wfile.flush()
                    self.connection.shutdown(2)
                    return
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        part = os.path.join(TMP, "resume.part")
        orig = shelf.time.sleep
        shelf.time.sleep = lambda s: None                # no back-off waits in the test
        try:
            shelf.download("http://127.0.0.1:%d/f" % srv.server_port, part, len(data),
                           hashlib.md5(data).hexdigest(), lambda *a: None, lambda: False)
        finally:
            shelf.time.sleep = orig
            srv.shutdown()
        self.assertEqual(open(part, "rb").read(), data)
        self.assertEqual(seen, [None, "bytes=150000-"])

    @needs_gom
    def test_install_end_to_end(self):
        src = mkdir("e2e-src")
        self.make_tree(src)
        arc = os.path.join(TMP, "e2e.tar.gz")
        subprocess.run(["tar", "-C", src, "-czf", arc, "Game"], check=True)
        games = mkdir("e2e-games")
        orig = shelf.ia_file_url
        shelf.ia_file_url = lambda ident, name: "file://" + arc
        try:
            res = shelf.install_archive_item(
                {"id": "x", "title": "Cool: Game"}, [{"name": "e2e.tar.gz", "size": os.path.getsize(arc),
                                                      "md5": "", "role": "game", "lang": ""}],
                games, os.environ["GOM"], lambda *a: None, lambda: False)
        finally:
            shelf.ia_file_url = orig
        self.assertEqual(res["path"], os.path.join(games, "Cool - Game", "game"))
        self.assertEqual((res["kind"], res["nogame"], res["notes"]), ("tar", False, []))
        self.assertEqual(sorted(os.listdir(games)), ["Cool - Game"])     # no .downloads left behind
        self.assertEqual(shelf.folder_name("Cool: Game", games), "Cool - Game (2)")


def gog_installer(path, files, lua=None, gameinfo=None):
    """A fake GOG installer: a shell script with a zip appended, like the real ones."""
    with open(path, "wb") as f:
        f.write(b"#!/bin/sh\n# Makeself with mojosetup\nexit 0\n" + b"x" * 100)
    with zipfile.ZipFile(path, "a") as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o100755 if name.endswith((".x86_64", ".sh")) else 0o100644) << 16
            z.writestr(info, data)
        if lua is not None:
            z.writestr("scripts/config.lua", lua)
        if gameinfo is not None:
            z.writestr("data/noarch/gameinfo", gameinfo)
    return path


DLC_LUA = 'local NOARCH_INSTALL_SIZE = 1\nlocal game_title = "Cool Game - Extra"\nlocal depends = "Cool Game"\n'


def range_server(data, honour_range=True):
    """A web server for DATA that answers Range requests (or ignores them)."""
    import http.server
    import threading

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        seen = []

        def log_message(self, *a):
            pass

        def do_GET(self):
            rng = self.headers.get("Range")
            H.seen.append(rng)
            if rng and honour_range:
                a, b = rng[6:].split("-")
                a, b = int(a), min(int(b), len(data) - 1)
                body = data[a:b + 1]
                self.send_response(206)
                self.send_header("Content-Range", "bytes %d-%d/%d" % (a, b, len(data)))
            else:
                body = data
                self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:         # the client read what it wanted and hung up
                self.close_connection = True

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, H.seen


class Sources(unittest.TestCase):
    def test_titles_of_other_uploaders(self):
        self.assertEqual(shelf.ia_title("Dusk (GOG Linux version)"), ("Dusk", "", ["GOG"]))
        self.assertEqual(shelf.ia_title("Unreal II: The Awakening (GOG version) for Linux")[0],
                         "Unreal II: The Awakening")
        self.assertEqual(shelf.ia_title("hollow-knight-linux-gog-phoenix-games-lab")[0], "Hollow Knight")
        self.assertEqual(shelf.ia_title("game-Hotline_Miami_[Linux,_GOG,_Built-In-Libs].7z"),
                         ("Hotline Miami", "", ["GOG", "Built-In-Libs"]))
        self.assertEqual(shelf.ia_title("Machinarium + Bonus (v) [ Linux, GOG, V 2.0.0.2]"),
                         ("Machinarium + Bonus", "", ["GOG", "V 2.0.0.2"]))

    def test_item_kinds(self):
        for name, kind in (("Hearts of Iron IV + All DLC + Iron Mod Manager", "game"),
                           ("Silent Thunder: A-10 Tank Killer II — Linux & Modern Windows", "game"),
                           ("Firearms Release Candidate v2.9 - Half-Life Mods", "addon"),
                           ("Warlords II files for LordsAWar!", "addon"),
                           ("Machinarium Soundtrack", "extras"), ("The Hitchhiker's Guide", "game")):
            self.assertEqual(shelf.item_kind(name), kind, name)

    def test_windows_sources(self):
        win = [s for s in shelf.SOURCES if s.get("os") == "windows"]
        self.assertEqual([s["id"] for s in win], ["win-demos", "win-freeware"])
        for s in win:
            self.assertIn("-title:(crack", s["query"])
        self.assertTrue(all(s.get("os", "linux") == "linux" for s in shelf.SOURCES if s not in win))

    def test_windows_fetch_keeps_windows_and_drops_cracks(self):
        docs = [{"identifier": "a", "title": "Max Payne 2 Demo (Windows)", "item_size": 9 << 20},
                {"identifier": "b", "title": "Half-Life 2 Demo", "item_size": 9 << 20},
                {"identifier": "c", "title": "Some Game + Crack", "item_size": 9 << 20},
                {"identifier": "d", "title": "Other Game [FitGirl Repack]", "item_size": 9 << 20},
                {"identifier": "e", "title": "Game Trainer +12", "item_size": 9 << 20},
                {"identifier": "f", "title": "Old Game No-CD patch", "item_size": 9 << 20}]
        orig = shelf.http_get
        shelf.http_get = lambda url, limit, want_image=False: json.dumps({"response": {"docs": docs}}).encode()
        try:
            win = shelf.fetch_catalog("q", os_name="windows")
            lin = shelf.fetch_catalog("q")
        finally:
            shelf.http_get = orig
        self.assertEqual([i["id"] for i in win], ["a", "b"])
        self.assertEqual(win[0]["title"], "Max Payne 2 Demo")
        self.assertEqual([i["id"] for i in lin], ["b"])
        entries = {"w": {"query": "qw", "fetched": 1.0, "items": win}, "l": {"query": "ql", "fetched": 1.0,
                                                                          "items": [{"id": "x", "title": "X"}]}}
        merged = shelf.merge_catalog(entries, [{"id": "l", "name": "L", "query": "ql"},
                                               {"id": "w", "name": "W", "query": "qw", "os": "windows"}])
        self.assertEqual([(i["id"], i["os"]) for i in merged], [("x", "linux"), ("a", "windows"), ("b", "windows")])

    def test_windows_titles(self):
        self.assertEqual(shelf.ia_title("Max Payne 2 Demo (Windows)"), ("Max Payne 2 Demo", "", ["Windows"]))
        self.assertEqual(shelf.ia_title("Doom Wars for Windows")[0], "Doom Wars")
        self.assertEqual(shelf.ia_title("Doom Wars [PC].zip"), ("Doom Wars", "", ["PC"]))

    def test_windows_payloads(self):
        files = [{"name": "Demo.iso", "size": "900", "source": "original"},
                 {"name": "game.exe", "size": "50", "source": "original"},
                 {"name": "patch.rar", "size": "10", "source": "original"},
                 {"name": "data.zip", "size": "5", "source": "original"}]
        self.assertEqual([f["name"] for f in shelf.payload_candidates(files, os_name="windows")],
                         ["Demo.iso", "game.exe", "patch.rar", "data.zip"])
        self.assertEqual([f["name"] for f in shelf.payload_candidates(files)], ["data.zip"])

    def test_windows_program_is_kept_as_it_is(self):
        exe = os.path.join(TMP, "Tiny Game.exe")
        with open(exe, "wb") as f:
            f.write(b"MZ" + bytes(200))
        dest = mkdir("exe-out")
        self.assertEqual(shelf.unpack(exe, dest, lambda: False), ("exe", 0))
        with open(os.path.join(dest, "Tiny Game.exe"), "rb") as f:
            self.assertEqual(f.read(2), b"MZ")

    def test_iso_is_unpacked_in_the_cage(self):
        if not shutil.which("7z") or not shutil.which("xorriso"):
            self.skipTest("needs 7z and xorriso")
        src = mkdir("iso-src", "CD")
        with open(os.path.join(src, "SETUP.EXE"), "wb") as f:
            f.write(b"MZ" + bytes(100))
        iso = os.path.join(TMP, "cd.iso")
        subprocess.run(["xorriso", "-as", "mkisofs", "-quiet", "-J", "-o", iso, src], capture_output=True, check=True)
        dest = mkdir("iso-out")
        self.assertEqual(shelf.unpack(iso, dest, lambda: False)[0], "iso")
        self.assertTrue(os.path.isfile(os.path.join(dest, "SETUP.EXE")))

    def test_what_the_user_types(self):
        self.assertEqual(shelf.source_from_text("https://archive.org/details/linux-games?tab=about"),
                         "collection:linux-games OR identifier:linux-games")
        self.assertEqual(shelf.source_from_text(" my_coll "), "collection:my_coll OR identifier:my_coll")
        self.assertEqual(shelf.source_from_text('subject:"linux game"'), 'subject:"linux game"')
        self.assertIsNone(shelf.source_from_text("https://archive.org/details/"))
        self.assertIsNone(shelf.source_from_text("  "))

    def test_fetch_filters_and_merge(self):
        docs = [{"identifier": "a", "title": "Game A [Linux, GOG]", "item_size": 9 << 20, "downloads": "7"},
                {"identifier": "b", "title": "Game B (Windows port)", "item_size": 9 << 20},
                {"identifier": "c", "title": "Tiny link", "item_size": 1000},
                {"identifier": "d", "title": "[How To] install", "item_size": 9 << 20},
                {"identifier": "../e", "title": "Bad", "item_size": 9 << 20},
                {"identifier": "f", "title": "Celeste (Windows, Mac, Linux)", "item_size": 9 << 20,
                 "downloads": None}]
        orig = shelf.http_get
        shelf.http_get = lambda url, limit, want_image=False: json.dumps({"response": {"docs": docs}}).encode()
        try:
            items = shelf.fetch_catalog("q")
        finally:
            shelf.http_get = orig
        self.assertEqual([i["id"] for i in items], ["a", "f"])
        self.assertEqual((items[0]["downloads"], items[1]["downloads"], items[0]["kind"]), (7, 0, "game"))
        s1, s2 = {"id": "s1", "name": "1", "query": "q1"}, {"id": "s2", "name": "2", "query": "q2"}
        entries = {"s1": {"query": "q1", "fetched": 100.0, "items": [{"id": "a", "title": "A"}]},
                   "s2": {"query": "q2", "fetched": 100.0, "items": [{"id": "a", "title": "A"},
                                                                     {"id": "b", "title": "B mods"}]}}
        merged = shelf.merge_catalog(entries, [s1, s2])
        self.assertEqual([(i["id"], i["src"], i["kind"]) for i in merged],
                         [("a", ["s1", "s2"], "game"), ("b", ["s2"], "addon")])
        self.assertEqual([i["id"] for i in shelf.merge_catalog(entries, [s2])], ["a", "b"])
        changed = dict(s2, query="other")
        self.assertEqual(shelf.stale_sources(entries, [s1, changed], now=200.0), [changed])
        self.assertEqual(shelf.stale_sources(entries, [s1], now=100.0 + shelf.CATALOG_MAX_AGE + 1), [s1])
        self.assertEqual(shelf.stale_sources(entries, [s1], force=True, now=101.0), [s1])

    def test_catalog_file_of_shelf_1_0(self):
        os.makedirs(os.path.dirname(shelf.CATALOG), exist_ok=True)
        with open(shelf.CATALOG + ".old", "w") as f:
            json.dump({"fetched": 5, "items": [{"id": "x", "title": "X"}]}, f)
        orig = shelf.CATALOG
        shelf.CATALOG = shelf.CATALOG + ".old"
        try:
            entries = shelf.load_catalog()
        finally:
            shelf.CATALOG = orig
        self.assertEqual(entries, {"phoenix": {"query": shelf.SOURCES[0]["query"], "fetched": 5.0,
                                               "items": [{"id": "x", "title": "X"}]}})
        shelf.save_catalog(entries)
        self.assertEqual(shelf.load_catalog(), entries)

    def test_enabled_sources(self):
        settings = {"sources": {"gog": False, "u1": True},
                    "custom_sources": [{"id": "u1", "name": "Mine", "query": "collection:mine"}, {"id": "bad"}]}
        ids = [s["id"] for s in shelf.enabled_sources(settings)]
        self.assertEqual(ids, ["phoenix", "rulez", "tagged", "win-demos", "win-freeware", "u1"])


class Roles(unittest.TestCase):
    def roles(self, names, sizes=None, kind="game"):
        cands = [{"name": n, "size": (sizes or {}).get(n, 100 << 20), "md5": ""} for n in names]
        return {c["name"]: (c["role"], c["lang"]) for c in shelf.classify_payloads(cands, kind)}, cands

    def test_names(self):
        r, _ = self.roles([
            "Factorio_[Linux,_GOG]/DLC/factorio_space_age_2_0_73_88209.sh",
            "Game/Libs/libgconf-2.zip", "libs_Loop_Hero.LM22.1.tar", "Game/Libs/libidn.so.11-LM22.1.tar",
            "Game/Bonus/machinarium_soundtrack.zip", "sw_xwing_ce_guide.zip",
            "dusk_intruder_edition_upgrade_1_8_1_linux_51317.sh", "Game/Mods/HQ_Interface_for_re3_[v1.2.1].7z",
            "Astral_Ascent_+4_DLC_(v1405)_[Linux,_GOG,_v94482].tar",
            "game-Baldurs_Gate_II_Enhanced_Edition_+_DLC_(v2.6.6.0p)_[Linux,_GOG,_Archive,_Fixed_Libs].tar.xz",
            "Samorost_2_+Bonus_(v)_[Linux,_Ruffle].7z", "KSP/Russian/kerbal_space_program_russian_1_12.sh",
            "KSP/English/kerbal_space_program_breaking_ground_dlc_1_12.sh",
            "Games/tales_from_the_unending_void_season_2_v0_22_5_88704.sh",
            "KSP/English/kerbal_space_program_making_history_dlc_1_12.sh", "game_making_of.zip",
            "machinarium_behind_the_scenes.zip"])
        self.assertEqual(r, {
            "Factorio_[Linux,_GOG]/DLC/factorio_space_age_2_0_73_88209.sh": ("dlc", ""),
            "Game/Libs/libgconf-2.zip": ("libs", ""), "libs_Loop_Hero.LM22.1.tar": ("libs", ""),
            "Game/Libs/libidn.so.11-LM22.1.tar": ("libs", ""),
            "Game/Bonus/machinarium_soundtrack.zip": ("extra", ""), "sw_xwing_ce_guide.zip": ("extra", ""),
            "dusk_intruder_edition_upgrade_1_8_1_linux_51317.sh": ("dlc", ""),
            "Game/Mods/HQ_Interface_for_re3_[v1.2.1].7z": ("mod", ""),
            "Astral_Ascent_+4_DLC_(v1405)_[Linux,_GOG,_v94482].tar": ("game", ""),
            "game-Baldurs_Gate_II_Enhanced_Edition_+_DLC_(v2.6.6.0p)_[Linux,_GOG,_Archive,_Fixed_Libs].tar.xz":
                ("game", ""),
            "Samorost_2_+Bonus_(v)_[Linux,_Ruffle].7z": ("game", ""),
            "KSP/Russian/kerbal_space_program_russian_1_12.sh": ("game", "russian"),
            "KSP/English/kerbal_space_program_breaking_ground_dlc_1_12.sh": ("dlc", "english"),
            "Games/tales_from_the_unending_void_season_2_v0_22_5_88704.sh": ("game", ""),
            "KSP/English/kerbal_space_program_making_history_dlc_1_12.sh": ("dlc", "english"),
            "game_making_of.zip": ("extra", ""), "machinarium_behind_the_scenes.zip": ("extra", "")})

    def test_readable_names(self):
        for name, want in (("kerbal_space_program_breaking_ground_dlc_russian_1_12_5_03190_61624.sh",
                            "Kerbal Space Program Breaking Ground DLC Russian"),
                           ("gog_metal_slug_x_2.0.0.1.sh", "Metal Slug X"),
                           ("baldur_s_gate_ii_enhanced_edition_2_7_3_0_91496.sh", "Baldur's Gate II Enhanced Edition"),
                           ("Samorost_2_+Bonus_(v)_[Linux,_Ruffle].7z", "Samorost 2 +Bonus (v) [Linux, Ruffle]"),
                           ("Rogue Legacy (build 9456270) [FNA].sh", "Rogue Legacy (build 9456270) [FNA]")):
            self.assertEqual(shelf.pretty_file(name), want)
        self.assertEqual(shelf.payload_label({"name": "K/English/ksp_1.sh", "lang": "english"}), "Ksp · English")

    def test_an_add_on_item_holds_no_game(self):
        r, cands = self.roles(["firearms29.tar.gz"], kind="addon")
        self.assertEqual(r, {"firearms29.tar.gz": ("mod", "")})
        self.assertEqual(shelf.default_choice(cands, "english"), (None, {"firearms29.tar.gz"}))
        r, _ = self.roles(["machinarium_ost.zip", "cover.tar"], kind="extras")
        self.assertEqual(set(r.values()), {("extra", "")})

    def test_sizes_and_items_without_a_game(self):
        r, _ = self.roles(["big.tar.xz", "tiny_tweak.7z"], {"big.tar.xz": 1 << 30, "tiny_tweak.7z": 10 << 20})
        self.assertEqual(r["tiny_tweak.7z"], ("mod", ""))
        r, _ = self.roles(["The_Hitchhikers_Guide.sh"])
        self.assertEqual(r["The_Hitchhikers_Guide.sh"], ("game", ""))      # nothing else: it is the game
        r, _ = self.roles(["Machinarium_soundtrack.zip"], kind="extras")
        self.assertEqual(r["Machinarium_soundtrack.zip"], ("extra", ""))

    def test_what_was_read_inside_wins(self):
        base = {"name": "ion_fury_3_0_0_9.sh", "size": 95 << 20, "md5": ""}
        dlc = {"name": "ion_fury_aftershock_3_0_0_9.sh", "size": 164 << 20, "md5": ""}
        cands = shelf.classify_payloads([dlc, base])
        self.assertEqual(shelf.default_choice(cands, "english")[0], dlc)    # by name alone: the bigger
        dlc.update(role="dlc", ptitle="Ion Fury: Aftershock", sure=True, **{"for": "Ion Fury"})
        base.update(role="game", ptitle="Ion Fury", sure=True)
        shelf.classify_payloads(cands)
        self.assertEqual(shelf.default_choice(cands, "english"), (base, {dlc["name"]}))
        self.assertEqual(shelf.payload_label(dlc), "Ion Fury: Aftershock")

    def test_language_and_dlc_follow_the_game(self):
        names = ["K/English/ksp_1.sh", "K/Russian/ksp_russian_1.sh", "K/English/ksp_history_dlc_1.sh",
                 "K/Russian/ksp_history_dlc_russian_1.sh", "K/Libs/libs_ksp.tar", "K/Bonus/ksp_art.zip"]
        _, cands = self.roles(names)
        main, ticked = shelf.default_choice(cands, "english")
        self.assertEqual(main["name"], "K/English/ksp_1.sh")
        self.assertEqual(ticked, {"K/English/ksp_history_dlc_1.sh", "K/Libs/libs_ksp.tar"})
        main, ticked = shelf.default_choice(cands, "russian")
        self.assertEqual(main["name"], "K/Russian/ksp_russian_1.sh")
        self.assertEqual(ticked, {"K/Russian/ksp_history_dlc_russian_1.sh", "K/Libs/libs_ksp.tar"})
        self.assertEqual(shelf.default_choice(cands, "turkish")[0]["name"], "K/English/ksp_1.sh")
        _, cands = self.roles(["Mods/a.7z", "Bonus/b.zip"], kind="addon")
        self.assertEqual(shelf.default_choice(cands, "english"), (None, {"Mods/a.7z"}))


class Peek(unittest.TestCase):
    def test_gog_game_dlc_and_plain_zips(self):
        game = gog_installer(os.path.join(TMP, "peek-game.sh"), {"data/noarch/game/run.sh": "#!/bin/sh\n"},
                             lua='local game_title = "Cool Game"\n', gameinfo="Cool Game\n1.0\n")
        dlc = gog_installer(os.path.join(TMP, "peek-dlc.sh"), {"data/noarch/game/extra.dat": "x"}, lua=DLC_LUA)
        art = os.path.join(TMP, "peek-art.zip")
        with zipfile.ZipFile(art, "w") as z:
            z.writestr("art/one.PNG", "x")
            z.writestr("music/two.flac", "x")
        libs = os.path.join(TMP, "peek-libs.zip")
        with zipfile.ZipFile(libs, "w") as z:
            z.writestr("libgconf-2.so.4", "x")
        self.assertEqual(shelf.local_role(game), {"role": "game", "ptitle": "Cool Game"})
        self.assertEqual(shelf.local_role(dlc), {"role": "dlc", "ptitle": "Cool Game - Extra", "for": "Cool Game"})
        self.assertEqual(shelf.local_role(art), {"role": "extra"})
        self.assertEqual(shelf.local_role(libs), {"role": "libs"})
        self.assertEqual(shelf.local_role(os.path.join(TMP, "peek-game.tar")), {})

    def test_reading_a_remote_table_of_contents(self):
        path = gog_installer(os.path.join(TMP, "peek-remote.sh"),
                             {"data/noarch/game/big.bin": os.urandom(600000)}, lua=DLC_LUA)
        with open(path, "rb") as f:
            data = f.read()
        srv, seen = range_server(data)
        f = shelf.RemoteFile("http://127.0.0.1:%d/x.sh" % srv.server_port, len(data))
        try:
            self.assertEqual(shelf.peek_zip(f)["for"], "Cool Game")
        finally:
            f.close()
            srv.shutdown()
            srv.server_close()
        self.assertTrue(all(r and r.startswith("bytes=") for r in seen))
        self.assertLessEqual(len(seen), 4)              # the 600 kB file itself is never fetched
        srv, _ = range_server(data, honour_range=False)
        f = shelf.RemoteFile("http://127.0.0.1:%d/x.sh" % srv.server_port, len(data))
        try:
            with self.assertRaises(ValueError):
                shelf.peek_zip(f)
        finally:
            f.close()
            srv.shutdown()
            srv.server_close()
        with self.assertRaises(ValueError):
            shelf.peek_zip(shelf.RemoteFile("http://127.0.0.1:1/x.sh", len(data), budget=1000))


class Integrity(unittest.TestCase):
    """Archives whose own checksum is wrong must not unpack: tarfile's stream mode skips it."""

    @classmethod
    def setUpClass(cls):
        cls.tar = os.path.join(TMP, "int-src.tar")
        subprocess.run(["tar", "-C", ROOT, "-cf", cls.tar, "LICENSE", "README.md"], check=True)
        with open(cls.tar, "rb") as f:
            cls.raw = f.read()

    def unpack(self, name, data):
        path = os.path.join(TMP, name)
        with open(path, "wb") as f:
            f.write(data)
        dest = os.path.join(TMP, name + ".out")
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest)
        res = shelf.unpack(path, dest, lambda: False)
        with open(os.path.join(dest, "LICENSE"), "rb") as a, open(os.path.join(ROOT, "LICENSE"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        return res

    def test_good_archives_unpack(self):
        import bz2
        import gzip
        import lzma
        self.assertEqual(self.unpack("ok.tar", self.raw), ("tar", 0))
        self.assertEqual(self.unpack("ok.tar.gz", gzip.compress(self.raw) + b"\0" * 512), ("tar", 0))
        half = len(self.raw) // 2       # two gzip members, as pigz and cat a.gz b.gz make
        self.assertEqual(self.unpack("two.tar.gz", gzip.compress(self.raw[:half]) + gzip.compress(self.raw[half:])),
                         ("tar", 0))
        self.assertEqual(self.unpack("ok.tar.bz2", bz2.compress(self.raw)), ("tar", 0))
        self.assertEqual(self.unpack("ok.tar.xz", lzma.compress(self.raw)), ("tar", 0))

    def test_wrong_checksums_and_cut_archives_fail(self):
        import bz2
        import gzip
        import lzma
        gz = bytearray(gzip.compress(self.raw))
        gz[-8] ^= 1                     # the CRC-32 in the trailer: the data itself still inflates
        cases = {"crc.tar.gz": bytes(gz), "cut.tar.gz": gzip.compress(self.raw)[:-20],
                 "bad.tar.bz2": bz2.compress(self.raw)[:-6] + b"\0" * 6,
                 "bad.tar.xz": lzma.compress(self.raw)[:-16] + b"\0" * 16}
        for name, data in cases.items():
            with self.subTest(name), self.assertRaisesRegex(shelf.Damaged, name + " is damaged") as cm:
                self.unpack(name, data)
            self.assertNotIn("Error -3", str(cm.exception))
        self.assertEqual(shelf.damage_reason(ValueError("incorrect data check")), "its checksum is wrong")
        self.assertEqual(shelf.damage_reason(EOFError()), "it ends too early, part of it is missing")

    @unittest.skipUnless(shutil.which("zstd"), "zstd is not installed")
    def test_zstd_checks_its_data(self):
        good = subprocess.run(["zstd", "-qc", "--check"], input=self.raw, capture_output=True, check=True).stdout
        self.assertEqual(self.unpack("ok.tar.zst", good), ("tar", 0))
        bad = bytearray(good)
        bad[-2] ^= 1                    # the content checksum at the end
        with self.assertRaisesRegex(shelf.Damaged, "is damaged"):
            self.unpack("bad.tar.zst", bytes(bad))


class Cage(unittest.TestCase):
    """7z and zstd read downloaded archives in a bwrap cage."""

    @unittest.skipUnless(shutil.which("bwrap"), "bwrap is not installed")
    def test_the_cage_has_no_network_and_no_home(self):
        shelf.cage_check()
        out = subprocess.run(shelf.caged(["sh", "-c", "ls /; echo ---; cat /proc/net/dev"]),
                             capture_output=True, text=True, check=True).stdout
        root, net = out.split("---")
        self.assertNotIn("home", root.split())
        self.assertNotIn("root", root.split())
        links = [ln.split(":")[0].strip() for ln in net.splitlines() if ":" in ln]
        self.assertEqual(links, ["lo"])

    def test_a_cage_that_cannot_be_built_is_not_a_damaged_archive(self):
        self.addCleanup(setattr, shelf, "_cage_error", None)
        shelf._cage_error = "no user namespaces"
        arc = os.path.join(TMP, "cage.tar.zst")
        with open(arc, "wb") as f:
            f.write(b"\x28\xb5\x2f\xfd" + b"\0" * 32)
        with self.assertRaisesRegex(ValueError, "bwrap cannot build") as cm:
            shelf.unpack(arc, mkdir("cage-out"), lambda: False)
        self.assertNotIsInstance(cm.exception, shelf.Damaged)


class AddOns(unittest.TestCase):
    def test_merge_replaces_files_and_never_follows_links(self):
        dest, src, outside = mkdir("merge-dest"), mkdir("merge-src"), mkdir("merge-outside")
        for p, t in (("a.txt", "old"), ("sub/b.txt", "old")):
            os.makedirs(os.path.dirname(os.path.join(dest, p)), exist_ok=True)
            open(os.path.join(dest, p), "w").write(t)
        os.symlink(outside, os.path.join(dest, "link"))
        for p in ("a.txt", "sub/b.txt", "sub/new.txt", "link/evil.txt", "fresh/c.txt"):
            os.makedirs(os.path.dirname(os.path.join(src, p)), exist_ok=True)
            open(os.path.join(src, p), "w").write("new")
        self.assertEqual(shelf.merge_into(src, dest), (2, 1))
        self.assertEqual(open(os.path.join(dest, "sub", "b.txt")).read(), "new")
        self.assertTrue(os.path.isfile(os.path.join(dest, "fresh", "c.txt")))
        self.assertEqual(os.listdir(outside), [])

    def test_a_mod_lines_up_with_its_game(self):
        game = mkdir("align-game")
        for d in ("data", "bin"):
            os.makedirs(os.path.join(game, d), exist_ok=True)
        mod = mkdir("align-mod", "Mod v2", "data")
        self.assertEqual(shelf.addon_root(os.path.join(TMP, "align-mod"), game),
                         os.path.join(TMP, "align-mod", "Mod v2"))
        loose = mkdir("align-loose", "textures")
        self.assertEqual(shelf.addon_root(os.path.dirname(loose), game), os.path.dirname(loose))
        self.assertTrue(os.path.isdir(mod))

    def test_only_libraries_the_system_lacks_are_kept(self):
        real = os.path.realpath(next(p for p in ("/usr/lib/libz.so.1", "/usr/lib64/libz.so.1",
                                                 "/lib/x86_64-linux-gnu/libz.so.1") if os.path.exists(p)))
        src = mkdir("libs-src", "deep")
        shutil.copy(real, os.path.join(src, "libz.so.1.2.3"))
        os.symlink("libz.so.1.2.3", os.path.join(src, "libz.so"))
        dest = os.path.join(TMP, "libs-dest")
        self.assertEqual(shelf.keep_libs(os.path.dirname(src), dest, {"libz.so.1": {64}}), [])
        self.assertFalse(os.path.exists(dest))
        self.assertEqual(shelf.keep_libs(os.path.dirname(src), dest, {}), ["libz.so.1"])
        self.assertEqual(os.listdir(dest), ["libz.so.1"])
        self.assertEqual(shelf.with_libs_env(["A=1"]), ["A=1", "LD_LIBRARY_PATH=/game/shelf-libs"])
        self.assertEqual(shelf.with_libs_env(["LD_LIBRARY_PATH=/game/lib:/game/shelf-libs"]),
                         ["LD_LIBRARY_PATH=/game/shelf-libs:/game/lib"])

    def serve(self, files):
        """ia_file_url answering with local files: {download name: path}."""
        orig = shelf.ia_file_url
        shelf.ia_file_url = lambda ident, name: "file://" + files[name]
        self.addCleanup(setattr, shelf, "ia_file_url", orig)

    @staticmethod
    def part(name, path, role):
        return {"name": name, "size": os.path.getsize(path), "md5": "", "role": role, "lang": ""}

    @needs_gom
    def test_game_with_dlc_mod_libraries_and_extras(self):
        src = mkdir("full-src")
        os.makedirs(os.path.join(src, "Game", "game"))
        put_elf(os.path.join(src, "Game", "game", "Game.x86_64"))
        open(os.path.join(src, "Game", "game", "data.pak"), "w").write("old")
        game = os.path.join(TMP, "full-game.tar.gz")
        subprocess.run(["tar", "-C", src, "-czf", game, "Game"], check=True)
        dlc = gog_installer(os.path.join(TMP, "full-dlc.sh"), {"data/noarch/game/game/dlc.pak": "dlc"},
                            lua=DLC_LUA)
        mod_src = mkdir("full-mod", "My Mod", "game")
        open(os.path.join(mod_src, "data.pak"), "w").write("modded")
        mod = os.path.join(TMP, "full-mod.tar")
        subprocess.run(["tar", "-C", os.path.join(TMP, "full-mod"), "-cf", mod, "My Mod"], check=True)
        libs = os.path.join(TMP, "full-libs.zip")
        real = os.path.realpath("/usr/lib/libz.so.1") if os.path.exists("/usr/lib/libz.so.1") else "/bin/true"
        with zipfile.ZipFile(libs, "w") as z:
            z.write(real, "libz.so.1.2.3")
        extra = os.path.join(TMP, "full-art.zip")
        with zipfile.ZipFile(extra, "w") as z:
            z.writestr("Artbook/page1.png", "x")
        names = {"Game.tar.gz": game, "DLC/full-dlc.sh": dlc, "Mods/full-mod.tar": mod,
                 "Libs/full-libs.zip": libs, "Bonus/full-art.zip": extra}
        self.serve(names)
        parts = [self.part("Game.tar.gz", game, "game"), self.part("DLC/full-dlc.sh", dlc, "dlc"),
                 self.part("Mods/full-mod.tar", mod, "mod"), self.part("Libs/full-libs.zip", libs, "libs"),
                 self.part("Bonus/full-art.zip", extra, "extra")]
        games = mkdir("full-games")
        seen = []
        res = shelf.install_archive_item({"id": "full", "title": "Full Game"}, parts, games, os.environ["GOM"],
                                         lambda st, done, total: seen.append((done, total)), lambda: False,
                                         have={})
        root = os.path.join(games, "Full Game")
        self.assertEqual(res["path"], os.path.join(root, "game"))
        self.assertEqual(res["added"], [p["name"] for p in parts])
        self.assertEqual(open(os.path.join(root, "game", "dlc.pak")).read(), "dlc")
        self.assertEqual(open(os.path.join(root, "game", "data.pak")).read(), "modded")
        self.assertTrue(os.path.isfile(os.path.join(root, "Extras", "full-art", "page1.png")))
        if real != "/bin/true":
            self.assertEqual(res["libs"], ["libz.so.1"])
            self.assertTrue(os.path.isfile(os.path.join(root, "game", "shelf-libs", "libz.so.1")))
        self.assertIn("mod replaced 1 file", "; ".join(res["notes"]).replace(shelf.payload_label(parts[2]), "mod"))
        self.assertEqual(sorted(os.listdir(games)), ["Full Game"])
        total = sum(p["size"] for p in parts)
        self.assertTrue(all(t in (0, total) for _d, t in seen) and max(d for d, _t in seen) == total)

    def test_programs_stored_without_their_x_bit_can_run(self):
        with open("/bin/true", "rb") as f:
            elf = f.read()
        arc = os.path.join(TMP, "nox.zip")
        with zipfile.ZipFile(arc, "w") as z:
            for name, data in (("Game/game.bin", elf), ("Game/run.sh", "#!/bin/sh\n"), ("Game/data.pak", "x")):
                info = zipfile.ZipInfo(name)
                info.external_attr = 0o100644 << 16            # as GOG keeps some binaries
                z.writestr(info, data)
        dest = mkdir("nox-out")
        shelf.unpack(arc, dest, lambda: False)
        mode = {n: os.stat(os.path.join(dest, "Game", n)).st_mode & 0o777 for n in ("game.bin", "run.sh", "data.pak")}
        self.assertEqual(mode, {"game.bin": 0o755, "run.sh": 0o755, "data.pak": 0o644})

    def test_gog_split_files_are_joined(self):
        inst = gog_installer(os.path.join(TMP, "split.sh"),
                             {"data/noarch/game/big.pak.split00": "AAA", "data/noarch/game/big.pak.split01": "BBB",
                              "data/noarch/game/keep.dat": "k",
                              "data/noarch/support/split_files": "game/big.pak\n../../evil\n"},
                             gameinfo="Split\n")
        dest = mkdir("split-out")
        kind, skipped = shelf.unpack(inst, dest, lambda: False)
        self.assertEqual((kind, skipped), ("gog", 1))
        self.assertEqual(sorted(os.listdir(dest)), ["big.pak", "keep.dat"])
        with open(os.path.join(dest, "big.pak")) as f:
            self.assertEqual(f.read(), "AAABBB")

    def wrapper(self, name, members):
        """A tar of MEMBERS ({path in the tar: file}), like items that bundle a game's installers."""
        src = mkdir(name + "-src")
        for rel, path in members.items():
            os.makedirs(os.path.dirname(os.path.join(src, rel)), exist_ok=True)
            shutil.copy(path, os.path.join(src, rel))
        tar = os.path.join(TMP, name + ".tar")
        subprocess.run(["tar", "-C", src, "-cf", tar] + sorted(os.listdir(src)), check=True)
        return tar

    @needs_gom
    def test_installers_inside_a_download_are_unpacked(self):
        with open("/bin/true", "rb") as f:
            elf = f.read()
        game = gog_installer(os.path.join(TMP, "wrap-game.sh"),
                             {"data/noarch/game/CoolGame.x86_64": elf,
                              "data/noarch/game/data.pak": "base"}, gameinfo="Cool Game\n1.0\n")
        dlc = gog_installer(os.path.join(TMP, "wrap-dlc.sh"), {"data/noarch/game/dlc.pak": "dlc"}, lua=DLC_LUA)
        logo = os.path.join(TMP, "wrap-logo.jpg")
        with open(logo, "w") as f:
            f.write("jpg")
        tar = self.wrapper("wrap", {"cool_game_1_0.sh": game, "DLC/cool_game_extra_1_0.sh": dlc,
                                    "logo_Cool_Game.jpg": logo})
        self.serve({"Cool Game + 1 DLC [Linux, GOG].tar": tar})
        part = self.part("Cool Game + 1 DLC [Linux, GOG].tar", tar, "game")
        games = mkdir("wrap-games")
        res = shelf.install_archive_item({"id": "wrap", "title": "Cool Game"}, [part], games, os.environ["GOM"],
                                         lambda *a: None, lambda: False)
        root = os.path.join(games, "Cool Game")
        self.assertEqual(res["kind"], "gog")
        self.assertEqual(res["path"], root)
        self.assertFalse(res["nogame"])         # gom finds the game in it
        self.assertTrue(os.path.isfile(os.path.join(root, "CoolGame.x86_64")))
        self.assertEqual(open(os.path.join(root, "dlc.pak")).read(), "dlc")
        self.assertTrue(os.path.isfile(os.path.join(root, "Extras", "logo_Cool_Game.jpg")))
        left = [n for _d, _s, fs in os.walk(root) for n in fs if n.endswith(".sh")]
        self.assertEqual(left, [])
        self.assertTrue(any("unpacked them without running them" in n and "Cool Game - Extra" in n
                            for n in res["notes"]))
        self.assertEqual(sorted(os.listdir(games)), ["Cool Game"])

    def test_dlc_installers_inside_an_add_on_go_into_the_game(self):
        dlc = gog_installer(os.path.join(TMP, "wrapdlc.sh"), {"data/noarch/game/dlc2.pak": "x"}, lua=DLC_LUA)
        tar = self.wrapper("wrapdlc", {"DLC/extra.sh": dlc})
        self.serve({"dlc.tar": tar})
        target = mkdir("wrapdlc-target")
        res = shelf.install_archive_item({"id": "wrapdlc", "title": "D"}, [self.part("dlc.tar", tar, "dlc")],
                                         mkdir("wrapdlc-games"), "", lambda *a: None, lambda: False, target=target)
        self.assertEqual(res["added"], ["dlc.tar"])
        self.assertEqual(sorted(os.listdir(target)), ["dlc2.pak"])

    def test_an_installer_next_to_a_game_is_left_alone(self):
        folder = mkdir("wrap-real")
        put_elf(os.path.join(folder, "Game.x86_64"))
        gog_installer(os.path.join(folder, "patch.sh"), {"data/noarch/game/p.pak": "p"}, lua=DLC_LUA)
        self.assertIsNone(shelf.wrapped_installers(folder))
        os.unlink(os.path.join(folder, "Game.x86_64"))
        self.assertEqual([c["name"] for c in shelf.wrapped_installers(folder)], ["patch.sh"])

    def test_a_dlc_is_not_installed_as_a_game(self):
        dlc = gog_installer(os.path.join(TMP, "lone-dlc.sh"), {"data/noarch/game/extra.dat": "x"}, lua=DLC_LUA)
        self.serve({"lone.sh": dlc})
        games = mkdir("lone-games")
        with self.assertRaisesRegex(ValueError, "add-on for Cool Game"):
            shelf.install_archive_item({"id": "lone", "title": "Lone"}, [self.part("lone.sh", dlc, "game")],
                                       games, os.environ["GOM"], lambda *a: None, lambda: False)
        self.assertEqual([n for n in os.listdir(games) if not n.startswith(".downloads")], [])
        target = mkdir("lone-target")
        res = shelf.install_archive_item({"id": "lone", "title": "Lone"}, [self.part("lone.sh", dlc, "game")],
                                         games, os.environ["GOM"], lambda *a: None, lambda: False, target=target)
        self.assertEqual((res["added"], res["nogame"]), (["lone.sh"], False))
        self.assertEqual(os.listdir(target), ["extra.dat"])

    @staticmethod
    def broken_tar(name, keep):
        """A gzip tar of KEEP (repo files) with 64 bytes zeroed in the middle, as some old
        uploads on archive.org are. Returns (path, md5)."""
        import gzip
        import hashlib
        good = os.path.join(TMP, name + ".tar")
        subprocess.run(["tar", "-C", ROOT, "-cf", good] + keep, check=True)
        data = bytearray(gzip.compress(open(good, "rb").read()))
        data[len(data) // 2:len(data) // 2 + 64] = b"\0" * 64
        path = os.path.join(TMP, name + ".tar.gz")
        open(path, "wb").write(bytes(data))
        return path, hashlib.md5(bytes(data)).hexdigest()

    def test_a_damaged_add_on_alone_is_reported_and_deleted(self):
        bad, md5 = self.broken_tar("dmg", ["LICENSE", "README.md"])
        self.serve({"mod.tar.gz": bad})
        target = mkdir("dmg-target")
        open(os.path.join(target, "keep.txt"), "w").write("x")
        games = mkdir("dmg-games")
        part = dict(self.part("mod.tar.gz", bad, "mod"), md5=md5)
        with self.assertRaisesRegex(shelf.Damaged, "mod.tar.gz is damaged on archive.org itself") as cm:
            shelf.install_archive_item({"id": "dmg", "title": "D"}, [part], games, os.environ.get("GOM", ""),
                                       lambda *a: None, lambda: False, target=target)
        self.assertEqual(cm.exception.pairs(), [["mod.tar.gz", md5]])
        self.assertEqual(os.listdir(target), ["keep.txt"])            # nothing half-unpacked over the game
        self.assertFalse(os.path.exists(os.path.join(games, ".downloads", "dmg", "mod.tar.gz")))
        self.assertEqual([n for n in os.listdir(games) if n.startswith(".addon-")], [])
        part["md5"] = ""                # no checksum to compare: maybe only the transfer went wrong
        with self.assertRaisesRegex(shelf.Damaged, "arrived damaged.*Install again") as cm:
            shelf.install_archive_item({"id": "dmg", "title": "D"}, [part], games, os.environ.get("GOM", ""),
                                       lambda *a: None, lambda: False, target=target)
        self.assertEqual(cm.exception.pairs(), [["mod.tar.gz", ""]])

    @needs_gom
    def test_a_damaged_add_on_does_not_stop_its_game(self):
        src = mkdir("dmg2-src", "Game")
        put_elf(os.path.join(src, "Game.x86_64"))
        game = os.path.join(TMP, "dmg2-game.tar.gz")
        subprocess.run(["tar", "-C", os.path.dirname(src), "-czf", game, "Game"], check=True)
        bad, md5 = self.broken_tar("dmg2-mod", ["LICENSE"])
        self.serve({"game.tar.gz": game, "mod.tar.gz": bad})
        parts = [self.part("game.tar.gz", game, "game"), dict(self.part("mod.tar.gz", bad, "mod"), md5=md5)]
        games = mkdir("dmg2-games")
        res = shelf.install_archive_item({"id": "dmg2", "title": "Dmg Two"}, parts, games, os.environ["GOM"],
                                         lambda *a: None, lambda: False)
        self.assertEqual(res["added"], ["game.tar.gz"])
        self.assertEqual(res["damaged"], [["mod.tar.gz", md5]])
        self.assertTrue(any("left out" in n and "on archive.org itself" in n for n in res["notes"]))
        self.assertTrue(os.path.isfile(os.path.join(games, "Dmg Two", "Game.x86_64")))

    def test_damaged_downloads_are_remembered(self):
        orig = shelf.DAMAGED
        shelf.DAMAGED = os.path.join(mkdir("dmg-store"), "damaged.json")
        self.addCleanup(setattr, shelf, "DAMAGED", orig)
        self.assertEqual(shelf.load_damaged(), {})
        shelf.mark_damaged("it", [["a.tar.gz", "aaa"], ["b.zip", ""]])      # no md5: not remembered
        self.assertEqual(shelf.load_damaged(), {"it/a.tar.gz": "aaa"})
        files = [{"name": "a.tar.gz", "md5": "aaa"}, {"name": "b.zip", "md5": "bbb"}]
        self.assertEqual(shelf.drop_damaged("it", files, shelf.load_damaged()), (files[1:], ["a.tar.gz"]))
        fixed = [{"name": "a.tar.gz", "md5": "new"}]                         # uploaded again since
        self.assertEqual(shelf.drop_damaged("it", fixed, shelf.load_damaged()), (fixed, []))
        self.assertEqual(shelf.drop_damaged("other", files, shelf.load_damaged()), (files, []))
        open(shelf.DAMAGED, "w").write("[1, 2]")
        self.assertEqual(shelf.load_damaged(), {})

    def test_add_ons_without_a_target_are_refused(self):
        with self.assertRaisesRegex(ValueError, "no game"):
            shelf.install_archive_item({"id": "z", "title": "Z"}, [{"name": "m.7z", "size": 1, "md5": "",
                                                                     "role": "mod"}],
                                       mkdir("z-games"), os.environ["GOM"], lambda *a: None, lambda: False)

    def test_history_of_one_game_of_a_series(self):
        lib = shelf.Library(os.path.join(mkdir("series-lib"), "games.json"))
        with lib.edit():
            g = lib.add({"title": "Blackwell Legacy", "path": TMP, "archive": "bw", "archive_file": "legacy.sh",
                         "playtime": 60})
            h = lib.add({"title": "Blackwell Epiphany", "path": TMP, "archive": "bw", "archive_file": "epi.sh"})
            lib.delete(g["id"])
            lib.delete(h["id"])
        self.assertEqual(sorted(lib.history), ["archive:bw/epi.sh", "archive:bw/legacy.sh"])
        with lib.edit():
            again = lib.add({"title": "Blackwell Legacy", "path": TMP, "archive": "bw", "archive_file": "legacy.sh"})
        self.assertEqual(again["playtime"], 60)
        lib.history["archive:old"] = {"playtime": 30, "removed": 1}       # left by shelf 1.0
        with lib.edit():
            legacy = lib.add({"title": "Old", "path": TMP, "archive": "old", "archive_file": "x.sh"})
            other = lib.add({"title": "Old 2", "path": TMP, "archive": "old", "archive_file": "y.sh"})
        self.assertEqual(legacy["playtime"], 30)
        self.assertNotIn("playtime", other)     # not counted twice

    def test_downloads_of_one_name_get_a_file_each(self):
        target = mkdir("clash-target")
        srcs = {}
        for lang in ("english", "russian"):
            d = mkdir("clash-" + lang, "text")
            open(os.path.join(d, lang + ".txt"), "w").close()
            arc = os.path.join(TMP, "clash-%s.tar.gz" % lang)
            subprocess.run(["tar", "-C", os.path.dirname(d), "-czf", arc, "text"], check=True)
            srcs[lang + "/mod.tar.gz"] = arc
        self.serve(srcs)
        parts = [self.part(n, path, "mod") for n, path in srcs.items()]
        res = shelf.install_archive_item({"id": "clash", "title": "C"}, parts, mkdir("clash-games"), "",
                                         lambda *a: None, lambda: False, target=target)
        self.assertEqual(sorted(res["added"]), sorted(srcs))
        self.assertEqual(sorted(os.listdir(os.path.join(target, "text"))), ["english.txt", "russian.txt"])


DC_MIN = ('<strong>Minimum:</strong><br><ul class="bb_ul"><li><strong>Memory:</strong> 2 GB RAM<br></li>'
          '<li><strong>Graphics:</strong> Nvidia 450 GTS / Radeon HD 5750 or better<br></li>'
          '<li><strong>Storage:</strong> 500 MB available space<br></li>'
          '<li><strong>Additional Notes:</strong> OpenGL 3.2+</li></ul>')
DC_REC = ('<strong>Recommended:</strong><br><ul class="bb_ul"><li><strong>Memory:</strong> 4 GB RAM<br></li>'
          '<li><strong>Graphics:</strong> Nvidia GTX 460 / Radeon HD 7800 or better<br></li></ul>')
IRIS = {"gpu": "Mesa Intel(R) Iris(R) Xe Graphics (TGL GT2)", "gpu_score": 2700, "gl": (4, 6),
        "vulkan": True, "ram": 31.1, "cores": 4, "ghz": 2.6}


def review_card(text, up=True, hours="12.5"):
    return ('<div class="apphub_Card modalContentLink interactable"><div class="apphub_CardContentMain">'
            '<div class="vote_header"><div class="title">%s</div><div class="hours">%s hrs on record</div></div>'
            '<div class="apphub_CardTextContent">\n<div class="date_posted">Posted: 4 June, 2017</div>\n'
            '%s\n</div>\n</div></div>' % ("Recommended" if up else "Not Recommended", hours, text))


def forum_result(title, body, n=1):
    tip = ('<div class="topic_hover_text">%s</div><div class="topic_hover_row">Posted by: x</div>'
           % body).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    return ('<div class="post_searchresult"><div role="button" class="forum_topic  unread" '
            'data-tooltip-forum="%s">\n<a class="forum_topic_overlay" '
            'href="https://steamcommunity.com/app/1/discussions/0/%d/"></a>'
            '<div class="forum_topic_name op_hidden">%s</div></div>'
            '<div class="searchresult_timestamp" data-timestamp="1496434537"></div></div>' % (tip, n, title))


class RunHere(unittest.TestCase):
    """Steam requirements, players' words and the guess of how well a game runs here."""

    def test_titles_for_steam(self):
        for raw, want in (("This War of Mine + 4 DLC", "This War of Mine"), ("Dwarf Fortress v0.40.20", "Dwarf Fortress"),
                          ("minetest 0.4.9", "minetest"), ("Legend of Grimrock + Bonus", "Legend of Grimrock"),
                          ("Trine 2", "Trine 2")):
            self.assertEqual(shelf.steam_title(raw), want)

    def test_steam_match_is_confident_and_drops_editions(self):
        hits = {"Abyss: The Wraiths of Eden Collector's Edition": [],
                "Abyss: The Wraiths of Eden": [("Abyss: The Wraiths of Eden", 123), ("Abyss Odyssey", 9)],
                "Postal 2": [("POSTAL", 1)]}
        found = shelf.steam_find("Abyss: The Wraiths of Eden Collector's Edition", hits.get)
        self.assertEqual(found, (123, "Abyss: The Wraiths of Eden"))
        self.assertIsNone(shelf.steam_find("Postal 2", hits.get))          # a sequel is another game

    def test_requirements_are_read(self):
        fields = shelf.req_fields(DC_MIN)
        self.assertEqual(fields[0], ("Memory", "2 GB RAM"))
        need = shelf.req_needs(fields)
        self.assertEqual((need["ram"], need["gl"]), (2.0, (3, 2)))
        self.assertAlmostEqual(need["disk"], 500 / 1024)
        self.assertIn("450 GTS", need["gpu"])
        cpu = shelf.req_needs([("Processor", "2.4 GHz Dual Core"), ("Graphics", "Vulkan 1.1 capable")])
        self.assertEqual((cpu["cores"], cpu["ghz"], cpu["vulkan"]), (2, 2.4, True))
        self.assertEqual(shelf.req_fields("<strong>Minimum:</strong><br>"), [])
        self.assertEqual(shelf.req_fields("Minimum: 3D card with 16MB VRAM"), [("", "3D card with 16MB VRAM")])

    def test_graphics_chips_are_rated(self):
        score = shelf.gpu_name_score
        self.assertEqual(score("Mesa Intel(R) Iris(R) Xe Graphics (TGL GT2)"), 2700)
        self.assertEqual(score("Intel UHD Graphics 620 (KBL GT2)"), 1000)     # GT2 is not a GeForce GT
        self.assertEqual(score("Intel HD 4600"), 750)                         # not the Radeon HD 4600
        self.assertEqual(score("Nvidia 450 GTS"), shelf.NV_SCORES[450])
        self.assertEqual(score("GeForce 8800 GT 512MB"), 700)
        self.assertGreater(score("GTX 750 Ti"), score("GTX 750"))
        self.assertGreater(score("NVIDIA GeForce GTX 1060 6GB/PCIe/SSE2"), score("AMD Radeon RX 560"))
        self.assertEqual(score("Radeon R9 270X"), 4800)
        self.assertIsNone(score("a good one"))
        self.assertEqual(shelf.gpu_need("Nvidia 450 GTS / Radeon HD 5750 or better"), (1300, "Nvidia 450 GTS", True))
        self.assertEqual(shelf.gpu_need("Must support OpenGL 2.1 or higher. Intel HD 3000 or better.")[1:],
                         ("Intel HD 3000", True))
        self.assertFalse(shelf.gpu_need("256 mb video memory, OpenGL 2")[2])

    def test_performance_words(self):
        good, bad = shelf.perf_matches("The game didn't stutter at all and there is no lag.")
        self.assertEqual((good, bad), ([], []))
        good, bad = shelf.perf_matches("Frequent stutters. Constant lag spikes.")     # -nt is not "n't"
        self.assertEqual(len(bad), 2)
        good, bad = shelf.perf_matches("Runs great on my laptop, I get 60 fps.")
        self.assertEqual((len(good), bad), (2, []))
        good, bad = shelf.perf_matches("Constant fps drops, about 20 fps in the city.")
        self.assertEqual((good, len(bad)), ([], 2))
        sig = shelf.review_signal([
            {"text": "Story is great.", "up": True},
            {"text": "Poorly optimized. Stutters everywhere.", "up": False, "hours": 3.0},
            {"text": "It runs smoothly even on my old laptop with intel hd 4000.", "up": True, "hours": 40.0},
            {"text": "Runs fine but has fps drops sometimes.", "up": True}])
        self.assertEqual({k: sig[k] for k in ("seen", "pos", "neg", "mixed", "lowend_pos")},
                         {"seen": 4, "pos": 1, "neg": 1, "mixed": 1, "lowend_pos": 1})
        self.assertIn("old laptop", sig["quotes"][0]["text"])                # weak hardware first
        self.assertEqual(sig["quotes"][0]["hours"], 40.0)

    def test_steam_pages_are_read(self):
        cards = shelf.steam_cards(review_card("Runs great.<br>Love it &amp; more.", True, "1,203.4")
                                  + review_card("Laggy.", False))
        self.assertEqual(cards[0], {"up": True, "hours": 1203.4, "text": "Runs great.\nLove it & more."})
        self.assertFalse(cards[1]["up"])
        threads = shelf.steam_forum(forum_result("Runs on integrated graphics?",
                                                 "I get 60 fps on my laptop, totally playable."))
        self.assertEqual(len(threads), 1)
        self.assertEqual((threads[0]["title"], threads[0]["year"]), ("Runs on integrated graphics?", 2017))
        self.assertIn("60 fps on my laptop", threads[0]["text"])

    def test_report_from_fake_steam(self):
        asked = []
        first = "".join(review_card("Review %d. Runs great." % i) for i in range(10))
        first += '<input type="hidden" name="userreviewscursor" value="AoIIP21">'
        details = {"588650": {"success": True, "data": {
            "name": "Dead Cells", "release_date": {"date": "Aug 6, 2018"}, "platforms": {"linux": True},
            "linux_requirements": {"minimum": DC_MIN, "recommended": DC_REC}, "pc_requirements": {"minimum": "x"}}}}

        def get(url, limit):
            asked.append(url)
            if "/api/appdetails" in url:
                return json.dumps(details).encode()
            if "appreviewhistogram" in url:
                return json.dumps({"results": {"rollups": [{"recommendations_up": 90,
                                                            "recommendations_down": 10}]}}).encode()
            if "homecontent" in url:
                return (first if "userreviewscursor" not in url else review_card("Laggy mess.", False)).encode()
            if "q=laptop" in url:
                raise OSError("HTTP Error 429: Too Many Requests")
            return forum_result("Intel HD?", "It runs fine on my intel hd 4000 laptop.").encode()

        rep = shelf.steam_report("Dead Cells + 5 DLC", get, lambda term: [("Dead Cells", 588650)])
        self.assertEqual((rep["appid"], rep["year"], rep["reqs"]["which"]), (588650, 2018, "linux"))
        self.assertEqual(rep["votes"], {"up": 90, "down": 10})
        self.assertEqual((rep["players"]["seen"], rep["players"]["pos"], rep["players"]["neg"]), (11, 10, 1))
        self.assertTrue(any("userreviewscursor=AoIIP21" in u for u in asked))   # page 2 is really page 2
        self.assertEqual((rep["forum"]["seen"], rep["forum"]["lowend_pos"]), (1, 1))
        self.assertTrue(rep["partial"])                                        # the laptop search failed
        self.assertEqual(shelf.steam_report("Nothing", get, lambda term: []), {"none": "not found on Steam"})

    def report(self, low, high="", year=2018, **extra):
        rep = {"appid": 1, "name": "G", "year": year,
               "reqs": {"which": "linux" if low or high else None,
                        "minimum": shelf.req_fields(low), "recommended": shelf.req_fields(high)}}
        rep.update(extra)
        return rep

    def test_the_guess(self):
        fit = shelf.fit_report(self.report(DC_MIN, DC_REC), IRIS, 100)
        self.assertEqual((fit["level"], fit["headline"]), (4, "Runs well here"))
        self.assertTrue(all(m == "✓" for m, _ in fit["lines"]))
        fit = shelf.fit_report(self.report(DC_MIN, DC_REC), IRIS, 0.2)
        self.assertEqual(fit["level"], 0)
        self.assertIn("disk", fit["headline"])
        fit = shelf.fit_report(self.report(DC_MIN, DC_REC), dict(IRIS, gl=(3, 0)), 100)
        self.assertEqual(fit["level"], 0)
        heavy = "<ul><li><strong>Graphics:</strong> GeForce GTX 1060 / Radeon RX 580</li></ul>"
        self.assertEqual(shelf.fit_report(self.report(heavy), IRIS, 100)["level"], 1)
        weak_ok = {"seen": 10, "pos": 3, "neg": 0, "mixed": 0, "lowend_pos": 3, "lowend_neg": 0, "quotes": []}
        fit = shelf.fit_report(self.report(heavy, forum=weak_ok), IRIS, 100)
        self.assertEqual(fit["level"], 2)
        self.assertTrue(any("Raised a step" in t for _m, t in fit["lines"]))
        self.assertEqual(shelf.fit_report(self.report("", year=2005), IRIS, 100)["level"], 3)
        fit = shelf.fit_report(self.report("", year=2020), IRIS, 100)
        self.assertIsNone(fit["level"])
        self.assertIn("no requirements", fit["headline"])
        unknown = shelf.fit_report(self.report(DC_MIN), dict(IRIS, gpu="Some Chip", gpu_score=None), 100)
        self.assertIsNone(unknown["level"])
        soft = shelf.fit_report(self.report(DC_MIN), dict(IRIS, gpu="llvmpipe (LLVM 19.1.7, 256 bits)",
                                                         gpu_score=None), 100)
        self.assertEqual(soft["level"], 1)
        self.assertIn("draws in software", " ".join(t for _m, t in soft["lines"]))

    def test_windows_items_use_windows_requirements(self):
        details = {"7": {"success": True, "data": {
            "name": "W", "release_date": {"date": "2004"}, "platforms": {"linux": True},
            "linux_requirements": {"minimum": DC_MIN}, "pc_requirements": {"minimum": DC_REC}}}}

        def get(url, limit):
            if "/api/appdetails" in url:
                return json.dumps(details).encode()
            raise OSError("offline")
        search = lambda term: [("W", 7)]   # noqa: E731
        self.assertEqual(shelf.steam_report("W", get, search, os_name="windows")["reqs"]["which"], "windows")
        self.assertEqual(shelf.steam_report("W", get, search)["reqs"]["which"], "linux")
        rep = self.report(DC_MIN)
        rep["reqs"]["which"] = "windows"
        words = " ".join(t for _b, t in shelf.fit_report(rep, IRIS, 100, os_name="windows")["lines"])
        self.assertIn("Wine", words)
        self.assertNotIn("Linux version", words)
        words = " ".join(t for _b, t in shelf.fit_report(rep, IRIS, 100)["lines"])
        self.assertIn("Linux version", words)

    def test_reports_are_kept_for_a_while(self):
        now = 1_000_000_000
        shelf.save_report("a", {"appid": 1}, now)
        shelf.save_report("b", {"none": "not found on Steam"}, now)
        shelf.save_report("c", {"appid": 3, "partial": True}, now)
        day = 86400
        self.assertEqual(shelf.cached_report("a", now + 13 * day), {"appid": 1})
        self.assertIsNone(shelf.cached_report("a", now + 15 * day))
        self.assertIsNotNone(shelf.cached_report("b", now + day))
        self.assertIsNone(shelf.cached_report("b", now + 3 * day))
        self.assertIsNotNone(shelf.cached_report("c", now + 3600))
        self.assertIsNone(shelf.cached_report("c", now + 7 * 3600))
        self.assertIsNone(shelf.cached_report("nope", now))

    def test_this_computer(self):
        def run(cmd, **_kw):
            out = {"glxinfo": "OpenGL renderer string: Mesa Intel(R) UHD Graphics 620 (KBL GT2)\n"
                              "OpenGL core profile version string: 4.6 (Core Profile) Mesa 24\n"
                              "OpenGL version string: 4.5 (Compatibility Profile) Mesa 24\n"}.get(cmd[0], "")
            return subprocess.CompletedProcess(cmd, 0, out, "")
        spec = shelf.host_specs(run)
        self.assertEqual((spec["gpu_score"], spec["gl"]), (1000, (4, 6)))
        self.assertGreater(spec["ram"], 0)
        self.assertGreater(spec["cores"], 0)


class CommandLine(unittest.TestCase):
    def run_shelf(self, *args, gom_body):
        fake = os.path.join(TMP, "fakegom-%d" % time.time_ns())
        put_script(fake, gom_body)
        env = dict(os.environ, GOM=fake)
        return subprocess.run([sys.executable, os.path.join(ROOT, "shelf"), *args],
                              capture_output=True, text=True, env=env, timeout=30, check=False)

    def test_run_counts_play_time_and_errors(self):
        game = mkdir("cli", "Game")
        put_elf(os.path.join(game, "game"))
        lib = shelf.Library()
        with lib.edit():
            gid = lib.add({"title": "Cli Game", "path": os.path.join(game, "game"), "profile": "CliGame"})["id"]
        ok = self.run_shelf("--run", "cli game", gom_body=(
            "echo \"gom: running 'game' as profile 'CliGame' (log: x)\" >&2\nsleep 1\nexit 0\n"))
        self.assertEqual(ok.returncode, 0, ok.stderr)
        lib.reload()
        g = lib.get(gid)
        self.assertEqual((g["sessions"], g["session"], g["last_error"]), (1, None, None))
        self.assertGreaterEqual(g["playtime"], 1)
        bad = self.run_shelf("--run", "Cli", gom_body="echo 'gom: error: no display' >&2\nexit 1\n")
        self.assertEqual(bad.returncode, 1)
        lib.reload()
        self.assertEqual((lib.get(gid)["last_error"], lib.get(gid)["sessions"]), ("no display", 1))
        listed = self.run_shelf("--list", gom_body="exit 0\n")
        self.assertIn("Cli Game", listed.stdout.splitlines())
        nope = self.run_shelf("--run", "no such thing", gom_body="exit 0\n")
        self.assertEqual(nope.returncode, 2)


if __name__ == "__main__":
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
