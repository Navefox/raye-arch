# SPDX-License-Identifier: GPL-3.0-or-later
"""The Christmas hat in the start-up image: where mkinitcpio runs the hook, and
what the hook puts into the image. What the days are is tested upstream."""
import subprocess
from pathlib import Path

import pytest

HERE = Path(__file__).parent
ZONE = b"TZif2\0\1\n\0rubbish\nCET-1CEST,M3.5.0,M10.5.0/3\n"


def bash(script, *args):
    done = subprocess.run(["bash", "-c", script, "-", *map(str, args)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


@pytest.fixture
def conf(tmp_path):
    """raye-start-screen.conf on a system that has the hook."""
    there = tmp_path / "there"
    there.touch()
    text = (HERE / "raye-start-screen.conf").read_text()
    assert "/usr/lib/initcpio/install/raye-christmas" in text
    file = tmp_path / "conf"
    file.write_text(text.replace("/usr/lib/initcpio/install/raye-christmas", str(there)))
    return file


@pytest.mark.parametrize("given,wanted", [
    ("base systemd plymouth autodetect block", "base systemd raye-christmas plymouth autodetect block"),
    ("base udev kms plymouth archiso", "base udev kms raye-christmas plymouth archiso"),
    ("base systemd block", "base systemd block"),
    ("base raye-christmas plymouth", "base raye-christmas plymouth"),
])
def test_right_before_the_start_screen(conf, given, wanted):
    assert bash(f'HOOKS=({given}); FILES=(); source "$1"; echo "${{HOOKS[@]}}"', conf) == wanted


def test_not_without_the_hook(conf, tmp_path):
    (tmp_path / "there").unlink()
    assert bash('HOOKS=(base plymouth); source "$1"; echo "${HOOKS[@]}"', conf) == "base plymouth"


def build(tmp_path, theme="raye", systemd=True, adjtime="0.0 0 0.0\n0\nUTC\n"):
    (tmp_path / "localtime").write_bytes(ZONE)
    (tmp_path / "adjtime").write_text(adjtime)
    hook = (HERE / "initcpio-install-raye-christmas").read_text()
    hook = hook.replace("/etc/localtime", f"{tmp_path}/localtime").replace("/etc/adjtime", f"{tmp_path}/adjtime")
    (tmp_path / "hook").write_text(hook)
    return bash(f"""
        plymouth-set-default-theme() {{ echo {theme}; }}
        add_file() {{ echo "file $*"; [[ $1 != - ]] || cat; }}
        add_symlink() {{ echo "link $*"; }}
        add_runscript() {{ echo runscript; }}
        {'add_systemd_drop_in() { echo "drop-in $*"; cat; }' if systemd else ''}
        source "$1"; build""", tmp_path / "hook").splitlines()


def test_with_systemd(tmp_path):
    assert build(tmp_path) == [
        "file /usr/lib/raye/raye-christmas /usr/bin/raye-christmas 755",
        *(f"link /usr/share/plymouth/themes/raye/hat-{words}.png /run/raye-christmas/hat-{words}.png"
          for words in ("christmas", "holidays", "new-year")),
        "file - /usr/share/plymouth/themes/raye/time-zone 644",
        "CET-1CEST,M3.5.0,M10.5.0/3",
        "drop-in plymouth-start.service raye-christmas",
        "[Service]",
        "ExecStartPre=-/usr/bin/raye-christmas",
    ]


@pytest.mark.parametrize("day,words", [("20261225", "christmas"), ("20261231", "new-year"), ("20270102", None)])
def test_the_picture_goes_where_the_links_lead(tmp_path, day, words):
    theme, hats, tools = (tmp_path / name for name in ("theme", "hats", "bin"))
    theme.mkdir(), tools.mkdir()
    (theme / "hat.png").write_text("a hat")
    (theme / "christmasdates.js").write_text(
        "const first = 20261224\nconst last = 20270101\nconst holidays = 20261227\nconst newYear = 20261231\n")
    (tools / "date").write_text(f"#!/bin/sh\necho {day}\n")
    (tools / "date").chmod(0o755)
    before = sorted(theme.iterdir())
    bash(f'PATH={tools}:$PATH RAYE_THEME_DIR={theme} RAYE_HAT_DIR={hats} sh "$1"', HERE / "raye-christmas")
    assert sorted(theme.iterdir()) == before
    assert [p.name for p in hats.glob("*")] == ([f"hat-{words}.png"] if words else [])
    # a copy: mkinitcpio would follow a link, and the hat would never leave
    assert not any(p.is_symlink() for p in hats.glob("*"))


def test_without_systemd(tmp_path):
    assert build(tmp_path, systemd=False)[-1] == "runscript"
    assert "run_earlyhook()" in (HERE / "initcpio-hook-raye-christmas").read_text()


def test_a_clock_in_local_time_needs_no_zone(tmp_path):
    assert not any("time-zone" in line for line in build(tmp_path, adjtime="0.0 0 0.0\n0\nLOCAL\n"))


def test_nothing_for_another_start_screen(tmp_path):
    assert build(tmp_path, theme="bgrt") == []
