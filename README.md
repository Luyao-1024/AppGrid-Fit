# AppGrid Fit

A GNOME Shell extension (46–51) that lets you customize the App Grid layout — icon size, rows/columns per page, and spacing — so you can fit more apps on each page.

Current version: **1.3.7**

## Features

- **4 preset levels**: Large (96px), Medium (64px), Small (48px), Tiny (32px)
- **Balanced fit**: Presets adapt to your screen and Shell's full app-tile size. A width slider adjusts the available width from 50% to 100%, with 80% as the default.
- **Custom mode**: Fine-tune icon size, rows, columns, row/column spacing independently
- **Configurable folder dialogs**: Choose the folder dialog's icon size, rows, columns, gaps, title size and edge padding, with a dedicated live preview in the preferences window; child icons, labels and spacing follow the same settings, the dialog always keeps the configured grid area (a 3×3 folder shows 3×3 even with fewer apps), and the panel fits that grid with balanced, icon-aware edge padding while keeping the folder name and edit button inside and centered. Edge padding follows the icon size by default (12–24 px) and can be overridden manually, paged folders keep the navigation-arrow side room, the edit button scales with the title, a title size of 0 follows the system theme, and square grids (3×3, 4×4 and similar) keep a square panel background
- **Show or hide application names**: Toggles labels under apps and folders in both the App Grid and folder dialogs, and the preview reflects the choice
- **Layout snapshots**: Save the current grid, app order, folder contents and visibility settings as a named snapshot, keep up to 20, and restore any of them after confirming the replacement. Snapshots record the layout rather than the installed app set: apps installed after a snapshot are kept and placed by GNOME Shell on a later page (later installs can shift nearby saved items), saved ids for uninstalled apps stay in the snapshot but are skipped by Shell, renaming an app's desktop id is treated as an uninstall plus a new install, page grouping is restored exactly when the grid size matches the snapshot, and restoring a snapshot saved with a different grid size lets Shell recompute the page grouping
- **Optional page consolidation**: Enable Consolidate app pages under App grid → Application order to fill pages to capacity and save the resulting app order
- **Persistent app order**: Keeps drag-and-drop positions stable across login even when a page contains more than Shell's default 24 apps
- **Order-preserving reflow**: Shrinking the grid rebuilds overflow pages in their original order instead of letting Shell move items to the front of the next page
- **Responsive layout**: Recalculates preset capacity when the overview allocation or monitor configuration changes
- **Live settings**: Preference changes apply immediately after the extension has been loaded
- **Theme-aware restoration**: Spacing and CSS limits are re-read after theme changes and restored exactly when the extension is disabled
- **Ubuntu-aware preview**: Uses the measured page indicators and dock position on Ubuntu's adaptive layout instead of assuming a centered horizontal Dash
- **Small-screen friendly preferences**: Controls scroll when needed, the window sizes to the monitor, and a Fit button suggests the largest grid that fits

## Screenshots

The screenshots show the Simplified Chinese interface. Preferences can follow the system
locale or switch to English, Simplified Chinese, or Swedish.

**App Grid — Large Icons**

![Large Icons](images/large_icon.png)

**App Grid — Medium**

![Medium](images/medium.png)

**Preferences — Root menu with a live overview preview**

![Preferences root menu](images/preferences-root.png)

**Preferences — App grid**

![App grid settings with a live preview](images/preferences-app-grid.png)

**Preferences — Folder dialog**

![Folder dialog settings with a dedicated preview](images/preferences-folder-dialog.png)

**Folder dialog — configured 3×3 grid**

![Folder dialog with a configured 3x3 grid](images/folder-dialog.png)

## Presets

Presets use balanced fitting. The rows and columns below are base recommendations, and the actual grid is calculated from the current allocation. Move the **Grid width (%)** slider in **App grid** to change how many columns fit. The default is 80% of the available icon area.

| Level | Icon Size | Base Grid | Gap |
|-------|-----------|-----------|-----|
| Large | 96 px | 4×6 | 24 px |
| Medium | 64 px | 6×9 | 18 px |
| Small | 48 px | 8×12 | 14 px |
| Tiny | 32 px | 12×16 | 10 px |

## Installation

```bash
# Compile schema
glib-compile-schemas schemas/

# Package
gnome-extensions pack --force \
  --podir=po \
  --gettext-domain=appgrid-size@luyao \
  --extra-source=config.js \
  --extra-source=gridPages.js \
  --extra-source=gridSort.js \
  --extra-source=gridLayout.js \
  --extra-source=snapshots.js \
  --extra-source=snapshotStore.js \
  --extra-source=LICENSE \
  "$(pwd)"

# Install
gnome-extensions install --force appgrid-size@luyao.shell-extension.zip

# Reload GNOME Shell (required for first install or schema changes)
# Xorg: press Alt+F2, type "r", press Enter
# Wayland: log out and log back in

# Enable
gnome-extensions enable appgrid-size@luyao
```

## Usage

Open the extension preferences via:

- **Extensions** app → AppGrid Fit → Settings
- Or run: `gnome-extensions prefs appgrid-size@luyao`

**Manual order** is the default. From the home menu, open **Application sorting → Sort by name…**
to choose A → Z or Z → A. **Non-Latin names** can sort together by name or stay at the front
or back in either direction. The first letter determines the group, skipping leading digits
and punctuation. Comparisons within each group follow the runtime locale. Explicit folder
placement takes priority. New apps follow the selected order. Enable **Also sort apps inside
folders** to apply those name rules in folder dialogs. Turning it off brings back the folder's
saved order.
**Consolidate app pages** is on the Application sorting page. Sorting by name always fills
earlier pages. In manual order, the switch uses your saved preference.
**Save current layout before sorting** is on by default.
**View backup** opens the snapshot in the right pane. Restoring any snapshot reapplies the saved
app order and switches to manual order. When automatic sorting is active, the
confirmation dialog explains that it will turn off.

Switch between presets or disable **Use preset sizes** for granular control. Custom values are independent: changing the icon size does not overwrite the configured rows, columns, or spacing. Folder dialogs have their own rows, columns, gap, title-size and edge-padding controls; automatic edge padding follows the icon size and switches to a manual 0–96 px value when turned off, and the preview updates as soon as either value changes. **Layout snapshots** stores the whole arrangement, including `app-picker-layout` and folder membership. Save a named snapshot on the left. On the right, select a saved layout and use **Restore** or **Delete** in the fixed action bar.

Use **Export…** to save the selected snapshot as a JSON file. **Import…** adds a file to the list. Select the imported layout and choose **Restore** to apply it.

On the preferences home page, use **Options → Language** to choose **Follow system**,
**English**, **简体中文**, or **Svenska**. The window switches immediately and remembers your choice.

To move a layout to another computer, select the snapshot and choose **Export…** to save a JSON file. **Import…** adds a saved file to the list. Select the imported layout and choose **Restore** to apply it.

The settings window opens on a short home menu with **App grid**, **Folder dialog**, **Application sorting** and **Layout snapshots**. The right pane follows the left navigation. **Home**, **App grid** and **Application sorting** share a live overview preview, and **Folder dialog** shows the configured panel with its title bar, grid and gaps. In narrow windows, **Show preview** or **Show saved layouts** opens the right pane in a drawer. While the extension is active, the overview preview uses measured App Grid tiles, icons, per-page item counts, page indicators, dock visibility and position, search entry, workspace thumbnails, and Dash geometry from GNOME Shell instead of relying solely on a generic monitor estimate. Before live geometry is available, it reads Shell's top-level app-picker layout and folder IDs so folders and page boundaries still produce the correct visible icons. Preview colors are varied deterministically from each application or folder ID, avoiding row or column color bands without flickering between redraws. Folder detection follows system settings automatically and is not tied to fixed positions. Open the overview once after changing the layout to publish settled positions. The window defaults to a monitor-aware size within 480–1240 × 420–660, and the controls subpages scroll on smaller displays. When a custom grid exceeds the estimated screen capacity, the preview reports the mismatch and offers a Fit button that applies the suggested rows and columns.

## Requirements

- GNOME Shell 46, 47, 48, 49, 50, or 51
- Supports both upstream grid modes and Ubuntu 26.04's adaptive App Grid layout.

## License

MIT

## Changelog

See [CHANGELOG.md](CHANGELOG.md) for release details.

## Development checks

```bash
npm run check
msgfmt --check po/zh_CN.po
msgfmt --check po/sv.po
glib-compile-schemas --strict --dry-run schemas/
```

`npm run check` runs the unit tests, including full Chinese and Swedish catalog coverage and
placeholder integrity. CI builds the final ZIP with `--podir=po --gettext-domain=appgrid-size@luyao`,
verifies its GNOME metadata, schema declaration, local imports, review-sensitive APIs,
archive paths and contents, requires a compiled catalog for every language in `po/LINGUAS`,
runs Shexli, and uploads the validated package as a workflow artifact.

## Automated compatibility verification

`scripts/verify-qemu.sh` runs the compatibility probe in disposable QEMU guests, so the
machine you use is never the test target:

```bash
scripts/verify-qemu.sh                        # all cases
scripts/verify-qemu.sh --case ubuntu-26.04
scripts/verify-qemu.sh --rebuild-golden --case fedora-44
```

| Case | GNOME layout |
| --- | --- |
| `ubuntu-24.04` | upstream mode-based `IconGridLayout` |
| `ubuntu-26.04` | Ubuntu adaptive `IconGridLayout` |
| `fedora-44` | upstream mode-based `IconGridLayout` |
| `fedora-51` | upstream GNOME Shell 51 (rawhide) |

The `fedora-51` case uses Fedora's upstream rawhide image and downloads rawhide packages
from the NJU mirror because Tsinghua does not carry rawhide; every other case stays pinned
to Tsinghua.

The first run downloads each cloud image from the Tsinghua mirror (upstream Fedora for
`fedora-51`) and provisions a golden image once (GNOME Shell, test user, dummy app grid). Later runs boot a throwaway qcow2
overlay backed by that golden image and delete it afterwards, so the guest desktop, extension
settings and app order always start clean. The cache lives under
`${XDG_CACHE_HOME:-~/.cache}/appgrid-qemu` (`images/`, `golden/`, `keys/`, `runs/`, `logs/`).
Guest package installation is also pinned to a Chinese mirror: Ubuntu's apt primary and
security URIs are replaced before `package_update`, Fedora's release and update repositories
drop their metalinks for Tsinghua base URLs, and provisioning fails if any active source
still points elsewhere. `fedora-51` pins rawhide repositories to the NJU mirror instead.

Host requirements: x86_64 Linux, `qemu-system-x86_64`, `qemu-img`, `ssh`, `scp`,
`ssh-keygen`, `curl`, `python3`, `gettext` (`msgfmt`), `timeout`, and one of `cloud-localds`,
`genisoimage`, `mkisofs` or `xorriso`. KVM is used when available; otherwise QEMU falls back
to TCG, which is much slower. The guest uses a 1920×1080 virtual monitor by default; set
`MONITOR=WxH` to override it. Each run writes its serial log and probe output to
`<cache>/logs/<timestamp>-<case>/`. Acceptance is the probe exit status. Use
`--keep-overlay` to keep the throwaway disk for debugging.

The guest Shell runs `--headless --wayland --no-x11 --unsafe-mode` under an isolated D-Bus
and XDG session. `--no-x11` avoids a GVC/Xwayland startup deadlock when no display is
available, and the isolated session keeps dconf, extension settings and app order out of the
live desktop.

QEMU is the only automated test harness; there is no separate VirtualBox or live-desktop
runner.

See [docs/ubuntu-26.04-verification.md](docs/ubuntu-26.04-verification.md) for the covered
checks and environment details.
