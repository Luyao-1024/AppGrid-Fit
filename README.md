# AppGrid Fit

A GNOME Shell extension (46–51) that lets you customize the App Grid layout — icon size, rows/columns per page, and spacing — so you can fit more apps on each page.

Current version: **1.3.7**

This release adds Swedish preferences, JSON import and export for saved layouts, and improved spacing and wrapping in the settings window. See the [changelog](CHANGELOG.md) for release details.

## Features

- **Presets and custom layouts**. Choose Large, Medium, Small, or Tiny to fit your screen automatically, or set the icon size, rows, columns, and spacing yourself.
- **Folder dialogs**. Set the grid dimensions, spacing, title size, and edge padding. Automatic padding follows the icon size.
- **Application sorting**. Keep manual order or sort by name, with options for folder placement, non-Latin names, and sorting inside folders.
- **Layout snapshots**. Keep up to 20 named layouts with their grid settings, app order, and folders. Export a snapshot as JSON or import one to the saved list.
- **Live previews**. See the overview and folder layouts as you adjust settings. The previews also show whether application names are hidden.

## Screenshots

The preferences screenshots show the English interface in 1.3.7. Preferences also support Simplified Chinese, Swedish, and following the system language. The GNOME Shell examples below use Simplified Chinese.

**Preferences home and live overview preview**

![Preferences home with navigation, language settings, and an overview preview](images/preferences-root.png)

**App grid settings**

![App grid settings showing presets and an overview preview](images/preferences-app-grid.png)

**Folder dialog settings**

![Folder dialog settings and a preview of the configured folder](images/preferences-folder-dialog.png)

**Layout snapshots**

![Layout snapshots page showing a saved layout and the Import, Export, and Restore buttons](images/preferences-layout-snapshots.png)

<details>
<summary>GNOME Shell app grid and folder examples</summary>

**Large preset**

![GNOME Shell app grid with large icons](images/large_icon.png)

**Medium preset**

![GNOME Shell app grid with medium icons](images/medium.png)

**Folder with a 3×3 grid**

![GNOME Shell folder dialog with a configured 3×3 grid](images/folder-dialog.png)

</details>

## Presets

Presets calculate the number of rows and columns from the available space and app tile size. The table lists the base values. In 1.3.7, presets use 80% of the available icon area width.

| Level | Icon Size | Base Grid | Gap |
|-------|-----------|-----------|-----|
| Large | 96 px | 4×6 | 24 px |
| Medium | 64 px | 6×9 | 18 px |
| Small | 48 px | 8×12 | 14 px |
| Tiny | 32 px | 12×16 | 10 px |

### Grid width in development

In development builds, open **App grid** and move **Grid width (%)** to adjust how much horizontal space presets use. The slider ranges from 50% to 100%, starts at 80%, and adjusts how many whole columns fit. Custom mode uses the row and column counts you enter.

![Development build showing the Grid width slider in App grid settings](images/preferences-grid-width.png)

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

### Grid and folder settings

Open **App grid** to select a preset, or turn off **Use preset sizes** to set icon size, rows, columns, and spacing independently. If a custom layout is too large, **Fit** applies the suggested row and column counts.

Open **Folder dialog** for its own rows, columns, spacing, title size, and edge padding. Turn off automatic padding to set it manually. The folder keeps the configured grid area when it contains fewer apps, and paged folders leave room for navigation arrows.

### Application sorting

**Manual order** is the default. Open **Application sorting → Sort by name…** to choose A → Z or Z → A. You can choose where folders and names beginning with a non-Latin letter appear, and whether to sort apps inside folders. Name comparisons follow the Shell session locale. Sorting by name fills earlier pages. In manual mode, **Consolidate app pages** does this when enabled. The sort dialog can save a backup first, and **View backup** opens it.

### Save, export, and restore a layout

1. Open **Layout snapshots**, enter a name, and select **Save**.
2. Select a saved layout and choose **Export…** to write a JSON file. Use **Import…** to add a JSON file to the saved list.
3. Select a layout, choose **Restore**, and confirm to replace the current arrangement and switch to manual order.

A snapshot stores the grid settings, app positions, folder membership, and label visibility. Apps installed since you saved the snapshot remain installed, and GNOME Shell skips entries for apps that are currently missing.

### Language and previews

On the home page, open **Options → Language** to choose **Follow system**, **English**, **简体中文**, or **Svenska**. The window switches immediately and remembers your choice.

The preview follows the settings page. On narrow windows, use **Show preview** or **Show saved layouts** to open the right pane. Open the GNOME overview once after a layout change to refresh the preview with measured Shell positions.

## Requirements

- GNOME Shell 46, 47, 48, 49, 50, or 51
- Supports both upstream grid modes and Ubuntu 26.04's adaptive App Grid layout.

## License

MIT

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
