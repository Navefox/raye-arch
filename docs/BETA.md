# Trying the Raye Arch beta

Raye Arch is young. This beta is for people who like to try things early and
tell us what breaks. Use a spare PC or a spare disk, and have a copy of
everything that matters to you.

## What your PC needs

- A 64-bit PC that starts with UEFI. Almost every PC since 2013 does.
- **Secure Boot turned off** in the firmware settings. Raye Arch does not start
  with it on.
- 4 GB of memory. It starts with 2 GB, but slowly.
- 18 GB of free disk space, better 40 GB or more. The installer uses a whole
  disk, or part of one next to another system.
- A USB stick of 8 GB or more. Everything on it will be deleted.

## Install it

1. Get the image, `raye-arch-2026.12.26-x86_64.iso` (4.3 GB), from the Raye Team.
   That one file is all you need. The beta is private for now, so please do not
   pass the image or its link on.
2. Write the image to the USB stick with a program for that, such as Fedora
   Media Writer or Rufus. Copying the file onto the stick is not enough.
3. Start the PC from the stick. Pick "Try Raye Arch without installing" to look
   around first: nothing on your disks changes.
4. Open "Install Raye Arch". It shows what it will do to which disk before it
   starts.

If the screen stays black or looks broken, start again and pick "Safe graphics".

## Drivers

They all come with the image. There is nothing to download or set up:

- **AMD graphics:** Radeon cards and the graphics in Ryzen processors.
- **Intel graphics:** the graphics in Intel processors and Arc cards.
- **NVIDIA graphics:** NVIDIA's own driver for GTX 16, RTX 20 and newer. Raye
  Setup installs it when the PC has such a card. Older cards run with the open
  driver of the kernel, which is slow in games.
- **Wi-Fi, network and sound:** the common chips of Intel, AMD, Realtek, MediaTek,
  Qualcomm and Broadcom.

## Check the download

You can skip this. If the stick does not start or the installer stops, it shows
whether the download is broken. Open a terminal in the folder with the image, on
Windows the Command Prompt, and run this on Windows:

```
certutil -hashfile raye-arch-2026.12.26-x86_64.iso SHA256
```

or this on Linux:

```
sha256sum raye-arch-2026.12.26-x86_64.iso
```

It has to show this number. If yours is different, download the image again.

```
76a78f54c0ee3c7bd2b03bb040ad1d3d772f31b64a4bad83cd4ac30d65ea7508
```

## What does not work yet

- **Not tested on real PCs yet.** All tests so far ran in virtual machines. The
  drivers above are all in the image, but none of them has run on a real AMD,
  Intel or NVIDIA card with Raye Arch yet.
- **No Secure Boot, and no PCs without UEFI.**
- **No disk encryption** in the installer.
- **No "Reinstall and keep my files".** Installing again starts from empty.
- **No PIN, no security questions** and no signing in with a Raye account.
- **No other desktops.** Hyprland and the standard KDE desktop, which Raye Linux
  offers, are missing here.
- **A few apps are missing in Raye Store**, because they only exist for Ubuntu:
  ArtCraft, TeamViewer, Etcher, Mullvad and OpenCode.
- **Some old printers** need a driver that is not in Arch's repositories.
- **The start screen is in English** in every language.
- **Some icons keep the color of the last style** when you change the style in
  Settings. They are right after the next sign-in.

The full list, with the reasons, is in [PLAN.md](PLAN.md), section 11.

## Updates

Raye Arch gets its updates from Arch Linux and from Raye Arch's own signed
repository. Use Settings > Raye Update. It makes a restore point first. If a new
version does not work, go back to one in Settings, or in the start menu of the PC
under "earlier states".

A beta changes quickly. An update can need another one soon after, and we may ask
you to install again before the first official release.

## Tell us what broke

Open an issue at <https://github.com/Raye-Linux/raye-arch/issues>, one for each
problem. This helps us most:

- what you did, what you expected and what happened,
- the PC or the mainboard, the graphics card and the Wi-Fi chip,
- a photo or a screenshot,
- what this prints:

  ```bash
  cat /etc/os-release; uname -r; systemctl --failed; journalctl -b -p err --no-pager
  ```

Read through it before you post it: a log can hold names of your PC, your
network and your files. Never post passwords.

It works well on your PC? Tell us that too, with the model. Knowing what works
is just as useful.
