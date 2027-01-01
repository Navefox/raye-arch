# Raye Arch — Plan

This document outlines the architecture and milestones for the Arch Linux
edition of Raye Linux.

## 1. Goals

- Deliver the Raye desktop look, feel, and core applications on an Arch Linux base.
- Keep packaging idiomatic to Arch Linux (`pacman`, `makepkg`, clean PKGBUILDs).
- Stay cleanly isolated from the Ubuntu-based Raye Linux infrastructure.

## 2. Packaging (PKGBUILDs)

- Maintain a `pkgbuilds/` tree with one directory per package.
- Build packages in a clean Arch (`tools/build-packages.sh`, which needs no
  administrator rights) before promoting changes from `dev` to `main`.
- Keep dependencies minimal and rely on official Arch repositories wherever
  possible.

## 3. Repository and mirror plan

- Host a dedicated pacman repository (`raye.db`) signed with a dedicated
  GPG key separate from Raye Linux's APT archive key.
- Mirror the Git repository alongside the other Raye repositories (GitHub,
  Codeberg, GitLab, Forgejo, Cloudflare R2).
- Never push packages to Raye Linux's APT repository (`resolute*`).

How it works:

1. `tools/make-signing-key.sh` made the key, once. Its keeper has the only
   copies of the secret half; the public half is in `raye-keyring`. It is
   `B108 9A2A 84E9 E90D DEC7  2D46 DCA3 DB4C 7CDF 0A04`. The part of it that
   signs ends in December 2029: a new one has to reach every PC in an update of
   `raye-keyring` well before that.
2. `tools/build-packages.sh` builds, and `tools/make-repository.sh` signs the
   packages and their list and makes the folder a web server hands out.
3. `raye-keyring` brings the key and the address (`raye-mirrorlist`) onto every
   PC, so an update can move all of them to another server. Raye Setup makes the
   new system trust the key.
4. `tools/publish-packages.sh` uploads that folder to the "packages" release of
   this repository on GitHub, packages first and the list last. A second server
   is one more line in `raye-mirrorlist`.
5. `tools/sign-image.sh` signs an image and writes its checksum. The beta is
   private for now, and its testers get the image from the Raye Team. Later the
   image goes on Raye's website as one file: it is over 4 GB, and GitHub takes up
   to 2 GB.
   [BETA.md](BETA.md) has the checksum, which changes with every image.
6. `[raye]` is the first repository in `pacman.conf`, because some of its
   packages are Arch's with Raye's changes and have the same name. pacman then
   stays with ours even when Arch has a newer version, so these recipes have to
   follow Arch without delay.

## 4. Release channels

- Establish dedicated Raye Arch release channels (testing / stable) and ISO
  build profiles (`archiso`) independent of Raye Update.
- Before an edition release is marked official, it goes through owner review
  and a security audit.

## 5. What is shared with Raye Linux

- Shared: Raye artwork, desktop theme, and Raye-developed applications, consumed
  from their upstream Raye repositories under their existing licenses (GPL-3.0
  and compatible asset licenses).
- Not shared: Debian packaging, Ubuntu base configuration, APT repositories,
  and the part of Raye Update that talks to APT.

## 6. Repository layout

- `pkgbuilds/<package>/` one PKGBUILD per package, plus its `.SRCINFO`.
- `iso/` the archiso profile of the live image, written for Raye Arch.
- `tools/` `build-packages.sh` builds the packages in a clean Arch,
  `make-repository.sh` signs them and makes the folder a server hands out,
  `test-raye-update.sh` tries Raye Update in a throwaway system.
- `docs/` this plan and the notes behind each decision.

## 7. What Raye Arch packages

Raye Linux is KDE Plasma 6 with Raye's theme, shell and apps on top. Each
row is one upstream Raye repository and the packages built from it. They are
Raye 4.0 as it was finished on 30 December 2026.

| Raye repository | Packages | Notes |
|---|---|---|
| `archive` | `raye-archive` | C++ library and tool, no desktop dependency. First package. |
| `theme` | `raye-theme`, `raye-style`, `raye-icon-theme`, `raye-cursor-theme`, `raye-sound-theme`, `raye-shell`, `raye-sddm-theme`, `raye-plymouth-theme`, `raye-grub-theme`, `raye-polkit-agent` | The plain files come from the `raye-theme` PKGBUILD; `raye-style`, `raye-shell` and `raye-polkit-agent` each have their own. Needs the Inter font and Plasma 6.6 or newer. |
| `apps` | `raye-apps` | One package for now (Task Manager, Calendar, Clock, Scan, graphics, Control Panel, Registry Editor, the portal); to be split per app. |
| `settings` | `raye-settings` | CMake, Qt 6, Kirigami. |
| `files` | `raye-files` | Raye's fork of Dolphin. |
| `store` | `raye-store` | Flatpak, and Arch's packages through PackageKit. What its makers only offer as a `.deb` is not listed. |
| `installer` | `raye-installer`, `raye-first-run` | Raye Setup: Calamares with Raye's pages, and the welcome of a new account. The steps that prepare the disk and the new system are written here. |
| `iso` | `raye-tuning`, `raye-base` | The two halves of upstream's `raye-base`: the performance settings, and how the system behaves (see section 12). |
| `update` | `raye-update` | Upstream's program as it is, with pacman in the place of APT (see section 14). |
| `account`, `community` | `raye-account`, `raye-community` | |
| `wine` | `raye-wine`, `raye-windows-apps` | Windows programs open with a double click (see section 13). |
| `iso` | `raye-proton` | What Steam runs Windows games with. The build Raye publishes, since making it takes hours and runs in Steam's own runtime. Upstream now fetches it after the install; here it stays on the image, so games work without a download. |
| (kernel.org) | `linux-raye` | Mainline with the Raye kernel's scheduler, I/O and network choices. It follows the version Arch has. Upstream's patches that are in that version already are taken out by `fixes-in-<version>.patch`; `adios-stuck-write.patch` mends its disk scheduler (see section 12). |
| (NVIDIA) | `linux-raye-nvidia-open`, `raye-nvidia` | NVIDIA's open kernel modules built for `linux-raye`, and the package that brings the whole driver (see section 12). |
| (Broadcom) | `linux-raye-broadcom-wl` | The driver of some Wi-Fi cards the kernel has none for (see section 12). |
| written here | `raye-packages` | Answers the questions Raye's programs ask `dpkg-query`, `apt-cache` and `apt-get`, from pacman's own records (see below). |
| written here | `raye-system`, `raye-desktop`, `raye-gaming` | Name the packages that make a Raye system, like upstream's of the same names. |

Rules for every PKGBUILD:

- Sources come from the Raye repository itself, pinned to a commit: the one
  behind the newest version tag of its `dev` branch, or where there are no
  tags a commit its makers finished. A checksum guards everything else.
- Dependencies come from the official Arch repositories. Nothing is taken
  from the AUR or from another distribution's packaging.
- `pkgver` is the version the upstream project gives itself, with
  the commit count and hash appended.
- Tests that upstream ships run in `check()`.

Not packaged: the APT keyring and what only an Ubuntu system needs.

### Programs that ask dpkg

Settings, the Store, the password window and the Registry Editor ask Ubuntu's
package tools what is installed, how big it is, who made it and what a removal
would take along. Without an answer the list of apps is empty, every publisher
is unknown, and the Store lets the desktop itself be removed. `raye-packages`
gives the same answers in the same form. It only reads.

- "Repair Raye" is `raye-repair.py` in `raye-settings`. It compares every file
  in `/usr` and `/opt` with the checksum pacman keeps, and installs a damaged
  package again at the version it has, from the downloads on the PC, its
  repository or Arch's archive. It updates and removes nothing.
- Raye's and Arch's signed packages have a verified publisher, like Raye's and
  Ubuntu's upstream. A package needs `PACKAGER` to be ours for that, which
  `tools/build-packages.sh` sees to.
- Some packages the desktop needs bring developer tools into the menu that
  Ubuntu packs apart (Qt Designer, Vulkan Cube and others). `raye-apps` hides
  their entries.
- The update history in Settings is read from pacman's log.
- "Sign in with a finger" puts one line into `/etc/pam.d/system-auth`, after the
  look at whether the account is locked, and takes it out again. The password
  works in both cases. It has not been tried with a real reader.
- Upstream opens Plasma on X11 when Wayland does not start. Arch's Plasma has
  no X11 session here, so that part is left out.
- Notifications of Flatpak apps go through Plasma. Since 6.8 a program of its
  own, `plasmanotify`, takes them, and `raye-apps` names it to the portal.
- The page for drivers asks `ubuntu-drivers`. The answer here is NVIDIA's
  driver on a PC with a card it is for; all other drivers are in the kernel.

## 8. Milestones

1. **M1, first package.** `raye-archive` builds in a clean chroot, installs
   and passes its tests. This settles the PKGBUILD conventions and the
   build script.
2. **M2, the look.** The theme packages install on a stock Arch Plasma
   system and the desktop looks like Raye: colours, icons, taskbar, Start
   menu, sign-in and lock screens.
3. **M3, the apps.** Apps, Settings and Files build and run.
4. **M4, the repository.** A signed pacman repository with its own key and
   a `raye-keyring` package; a test machine installs everything with
   `pacman -S`.
5. **M5, the image.** An archiso profile boots to the Raye desktop in a
   virtual machine, on UEFI.
6. **M6, the installer.** The live image installs Raye Arch to disk and the
   installed system boots.
7. **M7, testing channel.** First public testing image, then owner review
   and the security check before anything is called official.

M1 to M6 are done on `dev`: the packages are online since 27 December 2026, and
an installed system gets them from there. M7 is the beta of January 2027:
[BETA.md](BETA.md) is what its testers read.

Later: Secure Boot; encryption with a recovery key and unlocking by the TPM
chip; "Reinstall and keep my files"; PCs without UEFI; and the kernel for newer
processors only (x86-64-v3), which upstream has for those who ask for it.

## 9. Testing

- Every package builds in a clean chroot before it reaches `main`.
- Every milestone is checked in a QEMU/KVM virtual machine: a fresh Arch
  install for the packages, and a boot of the image itself from M5 on.
- What was tested, and how, goes in the commit or pull request.

## 10. Open questions

- **archiso profile.** Whether the profile may start from the example
  profile that ships with archiso (GPL-3.0-or-later, an upstream project),
  or must be written from nothing.
- **Hosting.** The packages are on GitHub. The image goes on Raye's website when
  the beta is public. The packages' address in `raye-mirrorlist` has to keep
  answering: pacman updates nothing at all when one of its repositories is missing.

## 11. Known gaps in the packages

What builds today leaves these out, each for a stated reason:

- **Tests.** Upstream's tests run while the packages build wherever they can
  do so without a desktop. `raye-settings`, `raye-style`, `raye-shell` and
  `raye-polkit-agent` still build with `BUILD_TESTING=OFF`: their suites need
  a running Plasma session. What is written for Arch in them has tests that run.
- **Launch ring.** `raye-shell` carries a port to KWin 6.8. KWin loads an
  effect only in the version it was built with, so `raye-shell` has to be
  built again for every KWin release.
- **Files that replace Arch's own.** pacman does not let two packages own
  one file. Two pacman hooks put Raye's in place after each install or update
  and keep Plasma's beside them: `raye-stock-files` for the lock screen and
  the volume and brightness display (it steps back when Plasma asks for
  something Raye's do not have), and `raye-settings-commands` for
  `systemsettings` and `kcmshell6`. A third, of `raye-release`, writes the
  name of the system into `/etc/lsb-release`. `pacman -Qkk` reports these
  files as changed.
- **Plasma's own packages.** Raye changes Plasma in its source, so
  `plasma-workspace`, `plasma-desktop`, `powerdevil` and `konsole` are built
  here from KDE's releases with Raye's patches, brought over to the version
  Arch ships. They have the names of Arch's packages and a release number just
  above, such as `6.8.4-1.1`. Without the `[raye]` repository Arch's next
  version replaces them and Raye's changes are gone; with it they stay behind
  until these recipes follow. Raise them whenever Arch does. Only the layout in
  upstream's patches is not here, because it comes with Raye's look. The patch
  for Dolphin is only for the standard desktop below.
- **Parts of Plasma without a recipe.** Upstream changes these too, and here
  they are still Arch's own: `spectacle` and `kpipewire` (a recording keeps its
  end), `kdeconnect` (wakes Bluetooth less), `kiconthemes` (programs start
  faster) and `plasma-keyboard` (capitals by themselves).
- **Words on the start screen.** Upstream translates them in initramfs-tools.
  Here they are English in every language.
- **Not in Arch's repositories.** Some of what Raye Linux installs exists only
  in the AUR or not at all: the printer drivers splix, foo2zjs, brlaser,
  ptouch and escpr, the Brazilian spelling list, and adwaita-qt. Most printers
  work without a driver of their own.
- **Other desktops.** Raye Linux offers "KDE Plasma (standard)" and Hyprland
  as extra downloads. Neither has a recipe here yet.
- **Raye .NET desktop.** An extra download as well, without a recipe yet, so
  Raye Store does not offer it here.
- **Apps that exist only as a .deb.** Raye Store hides them, such as ArtCraft,
  TeamViewer, Etcher, Mullvad and OpenCode. Nightcap comes from its makers' own
  signed Flatpak repository, which `raye-store` names in
  `/usr/share/flatpak/remotes.d`.
- **A full start partition.** The message says to restart and wait, which is how
  Ubuntu removes old kernels. Here nothing old is kept, so it does not help.
- **Microsoft's Visual C++ files.** `raye-windows-components` fetches them and
  checks their signature with `osslsigncode`, which is not in Arch's
  repositories. Windows programs use Wine's own until then.
- **Two helpers for Windows programs.** `raye-windows-cleanup` and the unit that
  prepares the Windows space as soon as Wine changes have no recipe yet. The
  space is prepared after sign-in by a timer.
- **PIN and security questions.** Raye's sign-in service is not turned on, and
  Settings does not show them.
- **One key for braille displays.** `/etc/brlapi.key` is made while the image is
  built, so every installed system has the same one. It only matters where
  `brltty` is turned on, and there only to other users of the same PC. Raye Setup
  should make a new one.
- **The New Year window.** Upstream's `raye-new-year` counts down to 2027. Its
  source is not public yet, so there is no recipe.
- **Newer parts of upstream's `iso`.** `raye-firmware` and `raye-firmware-pc`
  (Arch has its own firmware packages), `raye-netinstall` and
  `raye-speed-test` have no recipe here.

## 12. How the system behaves (`raye-base`)

Restore points before and after each change, one a day, and the way back to
one from Settings or the boot menu; the firewall with private and public
networks; notices about a full disk, a low battery or a crash; the sleep
guard; printing to PDF; "Restart to Windows"; Windows drives that open without
harm to them; the weekly clean-up; light mode on a PC with little memory; the
keyboard of a Chromebook; Firefox's defaults; what a new account starts with;
the repairs a PC makes by itself. It is built
from upstream's files with patches for what Arch does another way, and
upstream's tests run in `check()`. Upstream's small background helpers are one
Rust program, `raye-helper`, which `raye-base` and `raye-tuning` both use.

Left out, with the reason:

- APT and its mirrors, netplan, the initramfs-tools files, TPM unlocking and
  disk encryption: Ubuntu's own way, or waiting for an Arch version.
- `raye-eac-status` and the kernel options for Easy Anti-Cheat: they only
  matter with Secure Boot, which is not here yet. Settings hides that part.
- The replacements for the D-Bus files of BlueZ and ModemManager: they spare a
  wait of Ubuntu's message bus that Arch's `dbus-broker` does not have.
- Early start of the firewall: Arch's `ufw.service` already starts early.
- The pointer workaround for AMD cards: `linux-raye` has the fix.
- `raye-scx`: Arch's `scx-scheds` has the same scheduler.
- `raye-driver-fit`, which looks for the NVIDIA driver Raye's modules fit, and
  the rule that keeps DKMS away from Raye's kernel: here the modules name the
  one driver they fit, and nothing is compiled on the PC.

Upstream puts its own files in place of those of other packages, such as the
start-up entry of Clock. pacman does not allow that. Where systemd starts the
program, a line for its service does the same: Clock's service starts at
sign-in only once an alarm is set, and VMware's only in a virtual machine.

### Services

Ubuntu turns a service on when its package is installed, Arch does not. What
a normal Raye has running is listed in `50-raye.preset` of `raye-base`: the
network and its scripts, Bluetooth, power profiles, the second graphics card,
disk health, firmware news. systemd applies the list at the first start of
the live image, Raye Setup in the system it installs. The list was checked
against upstream's own measurement of a start (`docs/bench` in their `iso`).

### What a PC repairs by itself

`raye-helper raye-care` looks every hour, and when a service fails: an update
that was cut short, a full disk, names that are not found on the network, a
wrong clock, a stuck printer, sound or a taskbar that is gone. It tries twice,
then says what it could not do. "Check my PC" in Settings runs the same.

- Upstream asks dpkg about cut updates. Here it asks `raye-update cut-short`
  and has `raye-update repair` finish them. A lock pacman left behind counts
  as cut only when no pacman runs.
- An install that hangs is freed by ending what hangs below pacman, such as a
  hook, and never pacman itself.
- Upstream looks at whether a service is "enabled". On Arch a link of the
  package or a socket starts many of them, and systemd calls those "disabled".
  They count as wanted when something does start them; "masked" is off.
- Going back by itself after starts that fail is in the program, but nothing
  starts it, like upstream.

### Windows drives

Windows leaves a drive half open when it sleeps instead of shutting down, and
writing to it then loses files. `mount.ntfs3` asks before each such drive opens:
one that Windows did not close is not opened for writing, and Files says why. A
data drive inside the PC that was opened in Files once opens again at sign-in,
without a password. Both are upstream's; here the group that may do it is
`wheel`.

### When the memory runs out

systemd-oomd closes one program before the whole PC hangs. It may only choose
among the programs a person opened: never the desktop, a game being played, or
a terminal in which pacman works (two pacman hooks mark it). Ubuntu lets it
choose in the whole session and upstream takes that back; Arch does not, so
that file is not needed.

### The boot menu

The menu is hidden while starts go well. A start that never reaches the
sign-in screen shows it the next time, and after two of them in a row the
graphics go one step down: first without the start screen (and with the older
display code on AMD cards that have it), then `nomodeset`. Each new kernel
gives the better step one more try. The menu also has an entry for safe
graphics, and Windows and the other Linux systems on the PC.

- Ubuntu's GRUB calls `recordfail` in every Linux entry, and upstream counts
  the starts there. Arch's has no such function, so `09_raye_graphics` takes
  GRUB's own `load_video`, which every Linux entry calls, and adds the count.
- The count is kept in `/boot/grub/grubenv`. GRUB can write to it on ext4 and
  FAT, and Raye Setup makes `/boot` ext4. On anything else the steps are off.
  Only Ubuntu's GRUB sets `have_grubenv`, which upstream looks at first, so
  `09_raye_graphics` sets it here when the file is there.
- With Windows or another system on the PC the menu shows for three seconds.
  Ubuntu's `30_os-prober` opens it and upstream only makes the wait shorter.
  Arch's does not, so `31_raye_menu_wait` opens it here.
- `update-grub` runs `grub-mkconfig` and then puts plain names in the menu. A
  pacman hook calls it when a kernel, GRUB or a part of the menu changes.
- Arch does not renew the loader on the EFI partition when GRUB is updated.
  A newer menu can be too new for an older loader, so the same hook renews
  Raye's loader first, and leaves the menu alone when that fails.
- `grub-install` empties `/boot/grub/x86_64-efi` before it fills it again, and
  a PC that goes off in between stops at `grub rescue>`. So `raye-boot-menu`
  puts the modules the menu needs inside the loader, makes the new loader
  beside the old one and swaps them in one step. Raye Setup ends with the same
  program, so a new system has this loader from the start.
- The loader is also at `EFI/BOOT/BOOTX64.EFI`, where firmware looks that forgot
  its entries or never had them: after an update of the firmware, or with the
  disk in another PC. What another system put there stays.
- mkinitcpio keeps only the disk drivers this PC uses right now.
  `raye-any-pc.conf` puts all of them into the start-up image, like upstream's:
  the disk then starts in another PC too, and after RAID or Intel VMD was
  switched in the firmware.
- `50-raye.cfg` only fills in what `/etc/default/grub` leaves as Arch wrote it.

### The USB stick

The live image starts like Raye Linux' own stick: a plain text menu in Raye's
colours, five seconds, with the same entries. "Install" opens Raye Setup over
the whole screen and nothing else. "Try" opens Raye's session for guests: the
desktop with Setup on it, and the PC's own disks can only be read. There is
an entry with safe graphics, one for Macs and older PCs, and one that checks
the copy on the stick. A stick that was not written completely says so in the
menu instead of failing later.

- The boot loader leaves the screen to the firmware, like upstream's. GRUB's
  own drivers for the cards of some virtual machines change the picture without
  telling the firmware, and "Safe graphics" is then nothing but stripes.
- Without a graphics driver, upstream's Setup asks KWin to draw without OpenGL.
  KWin 6.8 cannot do that any more and crashes, so ours does not ask: Mesa
  draws with the processor then.
- `iso/grub/grub.cfg` is the menu. `make-live-user` reads `raye.try` from the
  kernel's command line and picks the session.
- Upstream knows its stick by `boot=casper`. Here it is `archisobasedir=`,
  which mkarchiso's start needs anyway. The greeting, the welcome window and
  the offer to fetch files from Windows stay away on the stick.
- Up to half of the memory can hold what is done on the stick. mkarchiso's
  own 256 MB are full after a few minutes in a browser.
- In Raye Setup the keyboard goes along to each new page. In Calamares 3.4.3
  it stays with the button that was clicked: a field shows its cursor, and
  what is typed is lost (`page-keyboard.patch` in `calamares`).
- With Setup alone on the screen there is no Plasma that tells the account's
  own services where that screen is. Without it the helpers for X11 programs
  and for file dialogs crashed over and over behind Setup
  (`setup-session.patch` in `raye-installer`).
- "Safe graphics" keeps the kernel's graphics drivers away, so the sign-in
  screen does not wait for them; only NVIDIA's own ignores that start and is
  still waited for (`safe-graphics.patch` in `raye-base`).
- mkarchiso gives everything in the image one date. fontconfig 2.19 then keeps
  the list it made halfway through the packages, and a third of the fonts was
  missing, Raye's own too. `iso/build.sh` has the list made again at the end.

### A write that never ended

Raye's kernel orders what goes to a disk with its own scheduler, `adios`: on SATA
SSDs, memory cards and the disks of virtual machines, not on NVMe and hard disks.
Sometimes a write stayed in it, and every program that waited for the disk hung.
When two programs write next to each other, the scheduler joins both writes, and
for that it takes the first one out of its list and puts it back. Whoever had just
queued it and looked at that moment found an empty list and did not start the disk.
`adios-stuck-write.patch` in `linux-raye` leaves the mark that there is work up
meanwhile. With two programs writing side by side the old code stopped 49 times in
97,000 pairs of writes, the new one not once in 295,000. Raye's own kernel has the
same code: take the patch out when Raye's series has the fix.

### Drivers the kernel does not have

NVIDIA's driver is not part of the kernel, and without it games run at a
fraction of their speed. Some Broadcom Wi-Fi cards, in laptops and Macs of 2008
to 2015, have no driver there at all, so those PCs have no Wi-Fi. Upstream
installs both by itself, with modules built beforehand for its own kernel, so
that no PC compiles anything. The same here:

- `linux-raye-nvidia-open` holds NVIDIA's modules, built from the source it
  publishes with the kernel's compiler. It fits one version of `linux-raye` and
  one of Arch's `nvidia-utils`, so it is raised with either of them.
- `raye-drivers` installs `raye-nvidia` once on a PC with a card the modules
  run (GTX 16, RTX 20 and newer), and looks again when the card changes. Older
  cards keep the kernel's own open driver: Arch no longer has another.
- `linux-raye-broadcom-wl` holds Broadcom's module. The source is that of
  Arch's `broadcom-wl-dkms`, which would build it on every PC. Raise it with
  `linux-raye`. Part of it is Broadcom's own and closed; its licence lets it be
  passed on unchanged.
- `raye-hw-drivers` installs it on a PC with a card from the list in
  `raye-modules.index`, also when the card is plugged in later. The kernel's
  drivers for the same cards are then kept from loading.
- The button in Settings starts `raye-drivers-check.service`, which asks both
  programs to look again.
- The stick carries both as files outside the live system
  (`/usr/share/raye/stick`). Raye Setup installs from there what the PC needs
  and removes the rest, so the first start already has it, also without a
  network. The stick itself runs without them, like upstream's.
- What stands in the way of NVIDIA's driver (no network, no repository has it,
  it failed, the card is too old, or only a restart is missing) is written to
  `/var/lib/raye/drivers-problem`, and `raye-hw-notice` says it once, with one
  button. It also names other devices that have no driver.
- `raye-flatpak-gl` adds the libraries Flatpak games need for NVIDIA's driver.
- **For the repository:** it should carry Arch's `nvidia-utils`,
  `lib32-nvidia-utils` and `nvidia-settings` of the version the modules are
  built for. It stands in front of Arch's in `pacman.conf`, so the driver and
  its modules then always change together. Where that is not so, Raye Update
  holds the newer driver back until its modules are there (section 14).

Both modules load on `linux-raye`. Neither has run on a real card yet.

### The start screen

A virtual machine's graphics card names its screen a moment after Plymouth
looked for one, and Plymouth then waits, with the logo seconds late or not at
all. `72-raye-start-screen.rules` (in `raye-plymouth-theme`) goes into the
initramfs and makes Plymouth look again when the screen is there. It is only
for virtio cards.

Around Christmas the logo wears a hat. Upstream decides that in initramfs-tools;
here `raye-christmas`, a hook for mkinitcpio, does it before Plymouth starts.
With systemd the start-up image cannot be written to by then, so the picture goes
to `/run`, where links in the theme lead.

Plymouth can crash in the moment the boot screen ends (seen once in more than
20 starts): `ply_boot_splash_free()` does not stop the timer that draws the next
frame, and when the picture is kept for the desktop nothing else does. The
sign-in screen comes all the same. It is a fault of Plymouth 26.134.222, still
there in its source of December 2026, so it is best mended there.

### Restore points

Going back to a restore point on a system with `/boot` on its own partition
also brings back that day's kernel: a snapshot has it next to its modules, and
its start-up image is made inside the snapshot before anything is swapped.

The power can go at any moment of that. The slow part, the start-up image,
therefore comes first, the old and the new system change their names in one
step (`mv --exchange`), and the kernel is put in place last. What a power cut
leaves half way is finished at the next start by `raye-go-back-finish.service`
(`snapshot-restore finish`), which is skipped on every other start.
`test-go-back.sh` cuts the power before each step in turn and checks that a
whole system with all its restore points is left.

Upstream moves the restore points first and swaps with two renames. A power
cut there can leave a PC without its restore points or without a system to
start. The window is very short, but the change is worth offering to them.

## 13. Windows programs (`raye-wine`)

Upstream's Wine with two patches of our own, both for programs that show a web
page inside their window (WebView2), such as sign-in pages:

- Wine's shader compiler, vkd3d, worked out the same part of a shader again
  for every place that uses it. Some shaders of WebView2 took it 26 seconds,
  and the window hung. It now keeps each result; the shaders come out the same.
- A page draws its text boxes white and takes the colour of the text from the
  system. With Raye's dark look that was white on white. A single program can
  now have colours of its own in the registry, and `msedgewebview2.exe` has
  the ones of Windows.

Neither is specific to Arch.

A setup asks which folder and disk a program goes to, and an installed program
can be started by its name in a terminal. `raye-windows-apps` runs upstream's
tests with stand-ins for Wine, so it builds without a Windows space.

## 14. Updates (`raye-update`)

Settings, the Start menu and the notices read Raye Update's state file and
call its commands, so the program is upstream's own. `raye-update.py` replaces
the functions that talk to APT. What differs on Arch:

- The lists are read into a folder of Raye Update's own. The system's lists
  change together with its packages, so a `pacman -S` in between does not mix
  a new package into an older system.
- Updates belong together. With one that needs a restart in the set, all of it
  installs at the next start; otherwise all of it installs in use.
- An install cut short by a power loss is done again as a whole. A package that
  was half in when the power went is remembered until it is whole again.
- An update with a kernel or a driver waits when `/boot` has no room for the new
  start-up image, and one whose image could not be made does not count as done.
- A new package that does not fit what is installed waits, with those that go
  with it, and the rest comes. pacman by itself refuses the whole update.
- There is one channel; the Insider page has nothing to switch to yet.
- Upstream lets a PC with Raye 3 wait for the midnight Raye 4.0 opens. No Raye
  Arch has Raye 3, so nothing waits here.
