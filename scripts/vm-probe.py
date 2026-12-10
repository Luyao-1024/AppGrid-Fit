#!/usr/bin/env python3
import ast
import copy
import gettext
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse
from xml.etree import ElementTree

UUID = os.environ.get('EXTENSION_UUID', 'appgrid-size@luyao')
SCHEMA = 'org.gnome.shell.extensions.appgrid-size'
LAYOUT_MODE = os.environ.get('EXPECTED_LAYOUT_MODE', 'adaptive')
FORCE_APP_GRID = os.environ.get('FORCE_APP_GRID') == '1'
TEST_FOLDER = os.environ.get('TEST_FOLDER') == '1'
FOLDER_ID = 'appgrid-probe-folder'
FOLDER_NAME = 'AppGrid Probe Folder'
FOLDER_SCHEMA = (
    'org.gnome.desktop.app-folders.folder:'
    f'/org/gnome/desktop/app-folders/folders/{FOLDER_ID}/')
EXTRA_FOLDER_ID = 'appgrid-probe-extra'
EXTRA_FOLDER_NAME = 'AppGrid Probe Extra'
EXTRA_FOLDER_SCHEMA = (
    'org.gnome.desktop.app-folders.folder:'
    f'/org/gnome/desktop/app-folders/folders/{EXTRA_FOLDER_ID}/')
FOLDER_APPS = [
    'appgrid-test-10.desktop',
    'appgrid-test-11.desktop',
    'appgrid-test-12.desktop',
    'appgrid-test-13.desktop',
]
FOLDER_ROWS = 3
FOLDER_COLUMNS = 4
FOLDER_ROW_SPACING = 8
FOLDER_COLUMN_SPACING = 14
FOLDER_PAGE_PADDING = 24
FOLDER_TITLE_SIZE = 14
FOLDER_TITLE_BUTTON_FALLBACK = 40
HOME = Path.home()
DATA_HOME = Path(os.environ.get('XDG_DATA_HOME', HOME / '.local/share'))
EXTENSION_DIR = DATA_HOME / 'gnome-shell/extensions' / UUID
SCHEMA_DIR = EXTENSION_DIR / 'schemas'
EVAL_SCRIPT = Path('/tmp/appgrid-eval.sh')
EVAL_EXPR = Path('/tmp/appgrid-expr.js')
SNAPSHOT_HELPER = Path(__file__).resolve().with_name('qemu-snapshot.js')
EXTENSION_NAME = json.loads(
    (EXTENSION_DIR / 'metadata.json').read_text(encoding='utf-8'))['name']
SNAPSHOT_SETTINGS_KEYS = (
    'use-presets', 'preset-level', 'preset-width-percent', 'consolidate-pages',
    'custom-icon-size', 'custom-rows', 'custom-columns',
    'custom-row-spacing', 'custom-column-spacing',
    'folder-rows', 'folder-columns',
    'folder-row-spacing', 'folder-column-spacing',
    'folder-title-size', 'folder-edge-padding-auto',
    'folder-edge-padding', 'show-app-names',
    'app-grid-sort-order', 'app-grid-folder-position', 'sort-folder-apps',
    'app-grid-non-latin-position',
)
BUS_ADDRESS = os.environ.get(
    'DBUS_SESSION_BUS_ADDRESS', f'unix:path=/run/user/{os.getuid()}/bus')

PRESETS = [
    {'iconSize': 96, 'gap': 24},
    {'iconSize': 64, 'gap': 18},
    {'iconSize': 48, 'gap': 14},
    {'iconSize': 32, 'gap': 10},
]

os.environ['GSETTINGS_SCHEMA_DIR'] = str(SCHEMA_DIR)
os.environ['DBUS_SESSION_BUS_ADDRESS'] = BUS_ADDRESS

failures = []


def check(name, condition, detail=''):
    if condition:
        print(f'PASS {name}')
        return
    message = f'FAIL {name}' + (f': {detail}' if detail else '')
    print(message)
    failures.append(message)


def run(args, **kwargs):
    return subprocess.run(args, text=True, capture_output=True, **kwargs)


def output(args):
    result = run(args)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return result.stdout.strip()


def gs_get(key):
    return output(['gsettings', 'get', SCHEMA, key])


def gs_set(key, value):
    if isinstance(value, bool):
        value = 'true' if value else 'false'
    output(['gsettings', 'set', SCHEMA, key, str(value)])


def gs_get_at(schema, key):
    return output(['gsettings', 'get', schema, key])


def gs_set_at(schema, key, value):
    output(['gsettings', 'set', schema, key, str(value)])


def parse_strv(raw):
    raw = raw.strip()
    if raw.startswith('@as '):
        raw = raw[4:].strip()
    return ast.literal_eval(raw)


def wait_for(predicate, description, timeout=10, interval=0.4):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = predicate()
            if last:
                return last
        except Exception as error:
            last = error
        time.sleep(interval)
    raise RuntimeError(f'timed out waiting for {description}: {last}')


def snapshot():
    raw = gs_get('runtime-preview-layout')
    if not raw:
        return {}
    value = ast.literal_eval(raw)
    if not value:
        return {}
    return json.loads(value)


def geometry_settled(layout):
    grid = layout.get('grid') or {}
    indicator = layout.get('pageIndicatorRect')
    if not grid or not isinstance(indicator, dict):
        return True
    center = indicator['x'] + indicator['width'] / 2
    grid_center = grid['x'] + grid['width'] / 2
    grid_bottom = grid['y'] + grid['height']
    return (abs(center - grid_center) <= 4 and
        grid_bottom - 2 <= indicator['y'] <= grid_bottom + 32)


def wait_for_settled_layout(timeout=12):
    def settled():
        layout = snapshot()
        if layout.get('settled') is True and geometry_settled(layout):
            return layout
        return None
    return wait_for(settled, 'settled overview geometry', timeout=timeout)


def parse_eval_output(raw):
    match = re.fullmatch(r'\((true|false), (.*)\)', raw.strip(), re.S)
    if not match:
        raise RuntimeError(f'unexpected Shell Eval output: {raw!r}')
    try:
        payload = ast.literal_eval(match.group(2))
    except (SyntaxError, ValueError) as error:
        raise RuntimeError(f'cannot parse Shell Eval payload: {raw!r}') from error
    return match.group(1) == 'true', payload


def eval_js(expression):
    EVAL_EXPR.write_text(expression, encoding='utf-8')
    result = run([str(EVAL_SCRIPT)])
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    ok, payload = parse_eval_output(result.stdout)
    if not ok:
        raise RuntimeError(payload or 'Shell Eval rejected the expression')
    for _ in range(2):
        if not isinstance(payload, str):
            break
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            break
    return payload


def live_properties():
    return eval_js('''
const g = Main.overview._overview._controls.appDisplay._grid;
const l = g.layout_manager;
JSON.stringify({
    fixedIconSize: l.fixed_icon_size,
    effectiveIconSize: l._iconSize,
    rows: l.rows_per_page,
    columns: l.columns_per_page,
    rowSpacing: l.row_spacing,
    columnSpacing: l.column_spacing,
    maxRowSpacing: l.max_row_spacing,
    maxColumnSpacing: l.max_column_spacing,
    pageValign: l.page_valign,
    pageHalign: l.page_halign,
    hasFixedRows: Object.hasOwn(l, '_fixedRows'),
    hasFixedColumns: Object.hasOwn(l, '_fixedCols'),
    gridModes: Array.isArray(g._gridModes)
        ? g._gridModes.map(mode => ({rows: mode.rows, columns: mode.columns}))
        : null,
});
''')


def live_pages():
    return eval_js('''
const l = Main.overview._overview._controls.appDisplay._grid.layout_manager;
JSON.stringify(l._pages.map(page =>
    page.visibleChildren.map(item => item.id ?? item.app?.get_id?.() ?? null)));
''')


def flattened(pages):
    return [item for page in pages for item in page]


def extension_state():
    return eval_js(f'''
const extension = Main.extensionManager.lookup({json.dumps(UUID)});
JSON.stringify({{
    state: extension?.state ?? null,
    error: extension?.error ?? null,
}});
''')


def extension_info():
    return extension_state()


def extension_active():
    return extension_state().get('state') == 1


def set_extension_enabled(enabled):
    action = 'enableExtension' if enabled else 'disableExtension'
    eval_js(f'Main.extensionManager.{action}({json.dumps(UUID)}); 1')
    if enabled:
        wait_for(
            lambda: extension_state().get('state') == 1,
            'extension enabled', timeout=8)
    else:
        wait_for(
            lambda: extension_state().get('state') != 1,
            'extension disabled', timeout=8)


def wait_for_config(icon_size, rows, columns):
    def matches():
        layout = snapshot()
        config = layout.get('config') or {}
        if (layout.get('settled') is True and
            config.get('iconSize') == icon_size and
            config.get('rows') == rows and
            config.get('columns') == columns and
            layout.get('diagnostics') and
            geometry_settled(layout)):
            return layout
        return None
    try:
        return wait_for(matches,
            f'config {icon_size}px {rows}x{columns}', timeout=20)
    except RuntimeError as error:
        try:
            layout = snapshot()
            overview = eval_js('Main.overview.visible')
        except Exception as detail:
            layout = {'eval_error': str(detail)}
            overview = None
        raise RuntimeError(
            f'{error}; active={extension_active()}; overview={overview}; '
            f'snapshot={json.dumps(layout)[:1500]}') from error


def check_enabled_layout():
    time.sleep(1.2)
    live = live_properties()
    check('enabled icon size', live['fixedIconSize'] == 64, live)
    check('enabled dimensions',
        live['rows'] == 3 and live['columns'] == 5, live)
    check('enabled gaps',
        live['rowSpacing'] == 8 and live['columnSpacing'] == 16, live)


def open_apps():
    eval_js('Main.overview.showApps()')
    if FORCE_APP_GRID:
        # Headless sessions do not advance overview animations, so showApps()
        # leaves the shell in the window picker. Select the app grid directly.
        eval_js('''
const controls = Main.overview._overview._controls;
if (controls._stateAdjustment) {
    controls._stateAdjustment.value = 2;
    controls._stateAdjustment.target = 2;
    controls.queue_relayout();
    global.stage.queue_relayout();
}
''')
    return wait_for_settled_layout()


def close_apps():
    try:
        eval_js('Main.overview.hide()')
    except Exception:
        pass


def snapshot_tool(*args):
    try:
        result = run([
            'gjs', '-m', str(SNAPSHOT_HELPER), str(EXTENSION_DIR), *args,
        ], timeout=90)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            f'snapshot helper timed out: {args}') from error
    if result.returncode:
        raise RuntimeError(
            result.stderr.strip() or result.stdout.strip())
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError('snapshot helper produced no output')
    return lines[-1]


def capture_layout(name, summary):
    return snapshot_tool('capture', name, json.dumps(summary)).strip()


def append_layout(snapshot):
    return snapshot_tool('append', json.dumps(snapshot)).strip()


def show_layout(snapshot_id):
    return json.loads(snapshot_tool('show', snapshot_id))


def list_layouts():
    return json.loads(snapshot_tool('list'))


def restore_layout(snapshot_id):
    snapshot_tool('restore', snapshot_id)


ATSPI = None


def atspi_module():
    global ATSPI
    if ATSPI is not None:
        return ATSPI
    try:
        import gi
        gi.require_version('Atspi', '2.0')
        from gi.repository import Atspi
    except (ImportError, ValueError) as error:
        raise RuntimeError(
            f'AT-SPI Python bindings are unavailable: {error}') from error
    Atspi.init()
    ATSPI = Atspi
    return ATSPI


def atspi_name(node):
    try:
        return node.get_name() or ''
    except Exception:
        return ''


def atspi_role(node):
    try:
        return node.get_role_name()
    except Exception:
        return ''


def atspi_actions(node):
    try:
        iface = node.get_action_iface()
        if not iface:
            return []
        names = []
        for index in range(iface.get_n_actions()):
            try:
                names.append(iface.get_action_name(index))
            except Exception:
                continue
        return names
    except Exception:
        return []


def atspi_children(node):
    try:
        count = node.get_child_count()
    except Exception:
        return []
    children = []
    for index in range(count):
        try:
            child = node.get_child_at_index(index)
        except Exception:
            continue
        if child:
            children.append(child)
    return children


def atspi_collect(root, predicate, depth=0):
    matches = []
    if depth > 50:
        return matches
    try:
        if predicate(root):
            matches.append(root)
    except Exception:
        pass
    for child in atspi_children(root):
        matches.extend(atspi_collect(child, predicate, depth + 1))
    return matches


def atspi_find(root, predicate, depth=0):
    if depth > 50:
        return None
    try:
        if predicate(root):
            return root
    except Exception:
        pass
    for child in atspi_children(root):
        found = atspi_find(child, predicate, depth + 1)
        if found:
            return found
    return None


def atspi_find_button(root, labels):
    labels = set(labels)
    return atspi_find(root, lambda node:
        atspi_role(node) in ('button', 'push button') and
        atspi_name(node) in labels)


def atspi_click(node, frame):
    Atspi = atspi_module()
    try:
        iface = node.get_action_iface()
        if iface:
            for index in range(iface.get_n_actions()):
                try:
                    action = iface.get_action_name(index)
                except Exception:
                    continue
                if action in ('click', 'activate'):
                    iface.do_action(index)
                    return
    except Exception:
        pass
    component = node.get_component_iface()
    if not component:
        raise RuntimeError(
            f'cannot click {atspi_role(node)} {atspi_name(node)!r}')
    origin = frame.get_component_iface().get_extents(
        Atspi.CoordType.SCREEN)
    extents = component.get_extents(Atspi.CoordType.WINDOW)
    x = origin.x + extents.x + extents.width // 2
    y = origin.y + extents.y + extents.height // 2
    Atspi.generate_mouse_event(x, y, 'b1c')


def atspi_invoke(node, action):
    try:
        iface = node.get_action_iface()
        if not iface:
            return False
        for index in range(iface.get_n_actions()):
            try:
                if iface.get_action_name(index) == action:
                    iface.do_action(index)
                    return True
            except Exception:
                continue
    except Exception:
        pass
    return False


def atspi_sensitive(node):
    try:
        return node.get_state_set().contains(
            atspi_module().StateType.SENSITIVE)
    except Exception:
        return False


def atspi_prefs_window():
    Atspi = atspi_module()

    def lookup():
        desktop = Atspi.get_desktop(0)
        for index in range(desktop.get_child_count()):
            try:
                app = desktop.get_child_at_index(index)
            except Exception:
                continue
            if not app:
                continue
            frame = atspi_find(app, lambda node:
                atspi_role(node) == 'frame' and
                atspi_name(node) == EXTENSION_NAME)
            if frame:
                return app, frame
        return None

    return wait_for(lookup, 'preferences window', timeout=30)


def launch_prefs_window():
    env = os.environ.copy()
    env['WAYLAND_DISPLAY'] = 'appgrid-qemu-probe'
    result = run(['gnome-extensions', 'prefs', UUID],
        env=env, timeout=60)
    if result.returncode:
        raise RuntimeError(
            f'could not open preferences (exit {result.returncode}): '
            f'{result.stderr.strip()[-1000:]}')
    return atspi_prefs_window()


def atspi_wait_label(app, text, timeout=10):
    return wait_for(
        lambda: atspi_find(app, lambda node:
            atspi_role(node) == 'label' and atspi_name(node) == text),
        f'preferences label {text!r}', timeout=timeout)


def atspi_status_texts(app):
    texts = []
    for node in atspi_collect(app, lambda item: (
        atspi_role(item) == 'label' and atspi_name(item) and (
            atspi_name(item).startswith((
                'No saved', 'Saved', 'Restored', 'Deleted',
                'Limit reached')) or '“' in atspi_name(item)))):
        texts.append(atspi_name(node))
    return texts


def atspi_set_snapshot_name(app, name):
    def is_entry(node):
        return (atspi_role(node) in ('text', 'entry') and
            node.get_editable_text_iface() is not None)

    entry = atspi_find(app, lambda node:
        is_entry(node) and atspi_name(node) == 'Snapshot name')
    if entry is None:
        entry = atspi_find(app, is_entry)
    if entry is None:
        raise RuntimeError('snapshot name entry not found')
    editable = entry.get_editable_text_iface()
    if not editable or not editable.set_text_contents(name):
        raise RuntimeError('could not set the snapshot name')


def atspi_find_dialog(app):
    return atspi_find(app, lambda node: atspi_role(node) == 'dialog')


def atspi_wait_dialog(app):
    return wait_for(lambda: atspi_find_dialog(app),
        'restore confirmation dialog', timeout=10)


def atspi_wait_dialog_closed(app):
    wait_for(lambda: atspi_find_dialog(app) is None,
        'confirmation dialog to close', timeout=10)


def atspi_choose_snapshot_file(title, button, path=None):
    atspi = atspi_module()
    dialog = wait_for(lambda: atspi_find(atspi.get_desktop(0), lambda node:
        atspi_role(node) in ('dialog', 'file chooser', 'frame') and
        atspi_name(node) == title), title, timeout=15)
    if path is None:
        atspi_click(prefs_button(dialog, (button,)), dialog)
        return
    item = wait_for(lambda: atspi_find(dialog, lambda node:
        atspi_name(node) == path.name and atspi_role(node) in
            ('table cell', 'table row', 'list item', 'label')), path.name, timeout=10)
    rect = item.get_component_iface().get_extents(atspi.CoordType.SCREEN)
    atspi.generate_mouse_event(rect.x + rect.width // 2, rect.y + rect.height // 2, 'b1d')


def snapshot_store():
    raw = ast.literal_eval(gs_get('layout-snapshots'))
    if not raw:
        return []
    return json.loads(raw)


def read_snapshot_settings():
    return {key: gs_get(key) for key in SNAPSHOT_SETTINGS_KEYS}


def write_snapshot_store(values):
    gs_set('layout-snapshots', json.dumps(values))


def prefs_button(app, labels):
    button = atspi_find_button(app, labels)
    if button is None:
        raise RuntimeError(f'preferences button not found: {labels}')
    return button


def prefs_click_button(app, labels, frame):
    atspi_click(prefs_button(app, labels), frame)


def main_item_ids():
    return eval_js('''
const ad = Main.overview._overview._controls.appDisplay;
const lm = ad._grid.layout_manager;
JSON.stringify((lm?._pages ?? []).flatMap(
    page => (page.visibleChildren ?? []).map(item => item.id)))
''')


def folder_state():
    return eval_js(f'''
const appDisplay = Main.overview._overview._controls.appDisplay;
const folder = appDisplay._folderIcons.find(
    icon => icon._id === {json.dumps(FOLDER_ID)});
const grid = folder?.view?._grid;
const lm = grid?.layout_manager;
const dialog = folder?._dialog;
const box = dialog?._viewBox;
const padding = lm?.page_padding;
let cssPadding = null;
try {{
    if (grid?.get_stage?.()) {{
        const node = grid.get_theme_node();
        cssPadding = {{
            top: node.get_length('page-padding-top'),
            right: node.get_length('page-padding-right'),
            bottom: node.get_length('page-padding-bottom'),
            left: node.get_length('page-padding-left'),
        }};
    }}
}} catch (error) {{}}
const items = (lm?._pages ?? []).flatMap(
    page => page.visibleChildren ?? []);
let cellSize = 0;
for (const item of items) {{
    try {{
        const [width, height] = item.get_preferred_size();
        cellSize = Math.max(cellSize, width, height);
    }} catch (error) {{}}
}}
const actorRect = actor => {{
    try {{
        const [x, y] = actor.get_transformed_position();
        const [width, height] = actor.get_transformed_size();
        return {{
            x: Math.round(x),
            y: Math.round(y),
            width: Math.round(width),
            height: Math.round(height),
        }};
    }} catch (error) {{
        return null;
    }}
}};
const itemRects = items.map(actorRect);
const fontPx = actor => {{
    try {{
        actor.ensure_style();
        const units = actor.get_theme_node().get_font().get_size();
        return units > 0 ? units / 1024 : null;
    }} catch (error) {{
        return null;
    }}
}};
let boxPosition = [0, 0];
try {{
    if (box)
        boxPosition = box.get_transformed_position();
}} catch (error) {{}}
let indicatorHeight = null;
try {{
    const view = dialog?._view;
    const scroll = view?._box?.get_first_child?.();
    if (view && scroll && view.height > scroll.height)
        indicatorHeight = Math.round(view.height - scroll.height);
}} catch (error) {{}}
JSON.stringify({{
    found: !!folder,
    open: dialog?.visible ?? false,
    fixedIconSize: lm?.fixed_icon_size ?? null,
    effectiveIconSize: lm?._iconSize ?? null,
    rows: lm?.rows_per_page ?? null,
    columns: lm?.columns_per_page ?? null,
    rowSpacing: lm?.row_spacing ?? null,
    columnSpacing: lm?.column_spacing ?? null,
    itemCount: items.length,
    pageCount: lm?._pages?.length ?? null,
    pageWidth: lm?._pageWidth ?? null,
    pageHeight: lm?._pageHeight ?? null,
    indicatorHeight,
    cellSize: cellSize > 0 ? Math.ceil(cellSize) : null,
    pagePadding: padding ? {{
        top: padding.top,
        right: padding.right,
        bottom: padding.bottom,
        left: padding.left,
    }} : null,
    cssPagePadding: cssPadding,
    dialog: box ? {{
        x: Math.round(boxPosition[0]),
        y: Math.round(boxPosition[1]),
        width: Math.round(box.width),
        height: Math.round(box.height),
        style: box.get_style(),
        titleHeight: Math.round(dialog._entryBox?.height ?? 0),
    }} : null,
    title: dialog ? {{
        label: actorRect(dialog._folderNameLabel),
        edit: actorRect(dialog._editButton),
        labelFont: fontPx(dialog._folderNameLabel),
        entryFont: fontPx(dialog._entry),
        editFont: fontPx(dialog._editButton),
        labelStyle: dialog._folderNameLabel.get_style(),
        entryStyle: dialog._entry.get_style(),
        editStyle: dialog._editButton.get_style(),
    }} : null,
    itemRects,
    folderTileLabel: folder?.icon?.label?.visible ?? null,
    mainLabels: [...appDisplay._grid].map(
        child => child.icon?.label?.visible ?? null),
    childLabels: grid
        ? [...grid].map(child => child.icon?.label?.visible ?? null)
        : [],
    childIcons: grid
        ? [...grid].map(child => child.icon?.iconSize ?? null)
        : [],
    itemIds: (lm?._pages ?? []).flatMap(
        page => (page.visibleChildren ?? []).map(item => item.id)),
}});
''')


def open_test_folder():
    eval_js(f'''
const appDisplay = Main.overview._overview._controls.appDisplay;
const folder = appDisplay._folderIcons.find(
    icon => icon._id === {json.dumps(FOLDER_ID)});
if (!folder)
    throw new Error('probe folder not found');
folder.open();
''')


def close_test_folder():
    try:
        eval_js(f'''
const appDisplay = Main.overview._overview._controls.appDisplay;
const folder = appDisplay._folderIcons.find(
    icon => icon._id === {json.dumps(FOLDER_ID)});
folder?._dialog?.popdown();
''')
    except Exception:
        pass


def app_installed(app_id):
    return bool(eval_js(
        f"!!Shell.AppSystem.get_default().lookup_app("
        f"{json.dumps(app_id)})"))


def wait_for_app(app_id, installed, description):
    try:
        return wait_for(
            lambda: app_installed(app_id) is installed,
            description, timeout=20)
    except RuntimeError:
        path = DATA_HOME / 'applications' / app_id
        try:
            gio_ids = eval_js('''
JSON.stringify(imports.gi.Gio.AppInfo.get_all()
    .map(app => app.get_id())
    .filter(id => id && id.includes('appgrid-test-9')))
''')
        except Exception as error:
            gio_ids = str(error)
        print(f'app diagnostic {app_id}: installed={installed} '
              f'file={path.exists()} lookup={app_installed(app_id)} '
              f'gio={gio_ids}')
        raise


def write_test_app(app_id, name='AppGrid Test 10'):
    path = DATA_HOME / 'applications' / app_id
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        Path('/usr/share/applications/appgrid-test-10.desktop')
            .read_text(encoding='utf-8').replace('Name=AppGrid Test 10', f'Name={name}'),
        encoding='utf-8')
    return path


def remove_test_app(app_id):
    path = DATA_HOME / 'applications' / app_id
    path.unlink(missing_ok=True)
    eval_js("Shell.AppSystem.get_default().emit('installed-changed'); 1")


def folder_children():
    return parse_strv(gs_get_at(
        'org.gnome.desktop.app-folders', 'folder-children'))


def remove_folder(folder_id, reset=False):
    children = folder_children()
    if folder_id in children:
        children.remove(folder_id)
        gs_set_at('org.gnome.desktop.app-folders', 'folder-children',
            str(children))
    if reset:
        output(['dconf', 'reset', '-f',
            f'/org/gnome/desktop/app-folders/folders/{folder_id}/'])


def create_extra_folder(apps):
    gs_set_at(EXTRA_FOLDER_SCHEMA, 'name', EXTRA_FOLDER_NAME)
    gs_set_at(EXTRA_FOLDER_SCHEMA, 'apps', str(apps))
    children = folder_children()
    if EXTRA_FOLDER_ID not in children:
        children.append(EXTRA_FOLDER_ID)
        gs_set_at('org.gnome.desktop.app-folders', 'folder-children',
            str(children))


def folder_settings_backup():
    raw_children = gs_get_at(
        'org.gnome.desktop.app-folders', 'folder-children')
    existed = FOLDER_ID in parse_strv(raw_children)
    return {
        'raw_children': raw_children,
        'existed': existed,
        'name': gs_get_at(FOLDER_SCHEMA, 'name') if existed else None,
        'apps': gs_get_at(FOLDER_SCHEMA, 'apps') if existed else None,
    }


def create_test_folder(backup):
    gs_set_at(FOLDER_SCHEMA, 'name', FOLDER_NAME)
    gs_set_at(FOLDER_SCHEMA, 'apps', str(FOLDER_APPS))
    if not backup['existed']:
        children = parse_strv(backup['raw_children'])
        children.append(FOLDER_ID)
        gs_set_at('org.gnome.desktop.app-folders', 'folder-children',
            str(children))


def restore_test_folder(backup):
    if backup['existed']:
        gs_set_at(FOLDER_SCHEMA, 'name', backup['name'])
        gs_set_at(FOLDER_SCHEMA, 'apps', backup['apps'])
    else:
        for key in ('name', 'apps'):
            run(['gsettings', 'reset', FOLDER_SCHEMA, key])
    gs_set_at('org.gnome.desktop.app-folders', 'folder-children',
        backup['raw_children'])


def dialog_fit_metrics(state):
    dialog = state.get('dialog') or {}
    padding = state.get('pagePadding') or {}
    if not any(isinstance(value, (int, float)) and value > 0
               for value in padding.values()):
        padding = state.get('cssPagePadding') or padding
    paged = (state.get('pageCount') or 0) > 1
    indicator_height = state.get('indicatorHeight') if paged else 0
    values = [
        state.get('rows'), state.get('columns'), state.get('cellSize'),
        dialog.get('width'), dialog.get('height'),
        dialog.get('titleHeight'), state.get('pageHeight'),
        padding.get('top'), padding.get('right'),
        padding.get('bottom'), padding.get('left'),
    ]
    if any(not isinstance(value, (int, float)) for value in values):
        return None
    if paged and not isinstance(indicator_height, (int, float)):
        return None
    row_spacing = state.get('rowSpacing')
    column_spacing = state.get('columnSpacing')
    if not isinstance(row_spacing, (int, float)):
        row_spacing = FOLDER_ROW_SPACING
    if not isinstance(column_spacing, (int, float)):
        column_spacing = FOLDER_COLUMN_SPACING
    content_width = (state['columns'] * state['cellSize'] +
        max(0, state['columns'] - 1) * column_spacing +
        padding['left'] + padding['right'])
    content_height = (state['rows'] * state['cellSize'] +
        max(0, state['rows'] - 1) * row_spacing +
        padding['top'] + padding['bottom'])
    natural_width = content_width + 2
    natural_height = (dialog['titleHeight'] + content_height +
        (indicator_height if paged else 0))
    expected_width = natural_width
    if not paged and state['rows'] == state['columns']:
        expected_width = max(natural_width, natural_height)
    return {
        'expectedWidth': round(expected_width),
        'expectedHeight': round(natural_height),
        'widthDelta': round(dialog['width'] - expected_width),
        'heightDelta': round(dialog['height'] - natural_height),
        'pageHeightDelta': round(state['pageHeight'] - content_height),
        'paged': paged,
        'indicatorHeight': indicator_height,
        'style': dialog.get('style'),
    }


def folder_dialog_fits(state):
    metrics = dialog_fit_metrics(state)
    return bool(metrics and
        abs(metrics['widthDelta']) <= 6 and
        abs(metrics['heightDelta']) <= 6 and
        abs(metrics['pageHeightDelta']) <= 2 and
        (metrics['style'] or '').strip())


def check_folder_dialog_fit(state, label):
    metrics = dialog_fit_metrics(state)
    check(f'folder dialog fits content ({label})',
        folder_dialog_fits(state),
        {'metrics': metrics, 'state': state})
    return metrics


def folder_padding_matches(state, value):
    padding = state.get('pagePadding') or {}
    return all(padding.get(side) == value for side in (
        'top', 'right', 'bottom', 'left'))


def folder_page_padding_matches(state):
    return folder_padding_matches(state, FOLDER_PAGE_PADDING)


def folder_visible_item_rects(state):
    dialog = state.get('dialog') or {}
    rects = [rect for rect in state.get('itemRects') or [] if rect]
    keys = ('x', 'y', 'width', 'height')
    if not rects or not all(isinstance(dialog.get(key), (int, float))
            for key in keys):
        return []
    return [
        rect for rect in rects
        if rect['x'] >= dialog['x'] - 2 and
        rect['y'] >= dialog['y'] - 2 and
        rect['x'] + rect['width'] <= dialog['x'] + dialog['width'] + 2 and
        rect['y'] + rect['height'] <= dialog['y'] + dialog['height'] + 2
    ]


def folder_horizontal_margins(state):
    dialog = state.get('dialog') or {}
    rects = folder_visible_item_rects(state)
    if not rects or not all(
            isinstance(dialog.get(key), (int, float))
            for key in ('x', 'width')):
        return None
    left = min(rect['x'] for rect in rects) - dialog['x']
    right = (dialog['x'] + dialog['width']) - max(
        rect['x'] + rect['width'] for rect in rects)
    return {'left': round(left), 'right': round(right)}


def folder_vertical_margins(state):
    dialog = state.get('dialog') or {}
    rects = folder_visible_item_rects(state)
    if not rects or not all(isinstance(dialog.get(key), (int, float))
            for key in ('x', 'y', 'width', 'height')):
        return None
    return {
        'items': len(rects),
        'top': round(min(rect['y'] for rect in rects) - dialog['y']),
        'bottom': round(dialog['y'] + dialog['height'] -
            max(rect['y'] + rect['height'] for rect in rects)),
    }


def folder_margins_balanced(state):
    margins = folder_horizontal_margins(state)
    return bool(margins and
        margins['left'] >= 20 and
        margins['right'] >= 20 and
        abs(margins['left'] - margins['right']) <= 4)


def folder_title_inside(state):
    dialog = state.get('dialog') or {}
    title = state.get('title') or {}
    label = title.get('label') or {}
    edit = title.get('edit') or {}
    values = [
        dialog.get('x'), dialog.get('width'),
        label.get('x'), label.get('width'),
        edit.get('x'), edit.get('width'),
    ]
    if any(not isinstance(value, (int, float)) for value in values):
        return False
    left = dialog['x']
    right = dialog['x'] + dialog['width']
    center = dialog['x'] + dialog['width'] / 2
    label_center = label['x'] + label['width'] / 2
    return (label['x'] >= left and
        label['x'] + label['width'] <= right and
        edit['x'] >= left and
        edit['x'] + edit['width'] <= right and
        abs(label_center - center) <= 4)


def folder_title_size_matches(state, size):
    title = state.get('title') or {}
    label = title.get('labelFont')
    entry = title.get('entryFont')
    return (isinstance(label, (int, float)) and
        isinstance(entry, (int, float)) and
        abs(label - size) <= 1 and abs(entry - size) <= 1)


def folder_edit_scales_with_title(state):
    title = state.get('title') or {}
    edit = title.get('edit') or {}
    label_font = title.get('labelFont')
    edit_font = title.get('editFont')
    width = edit.get('width')
    return (isinstance(label_font, (int, float)) and
        isinstance(edit_font, (int, float)) and
        edit_font < label_font and
        isinstance(width, (int, float)) and
        width < FOLDER_TITLE_BUTTON_FALLBACK)


def folder_title_follows_theme(state, custom_size):
    title = state.get('title') or {}
    label_font = title.get('labelFont')
    return (isinstance(label_font, (int, float)) and
        label_font > custom_size + 2 and
        not (title.get('labelStyle') or '').strip() and
        not (title.get('entryStyle') or '').strip() and
        not (title.get('editStyle') or '').strip())


def check_folder_icon_sizes():
    gs_set('folder-rows', FOLDER_ROWS)
    gs_set('folder-columns', FOLDER_COLUMNS)
    gs_set('folder-row-spacing', FOLDER_ROW_SPACING)
    gs_set('folder-column-spacing', FOLDER_COLUMN_SPACING)
    gs_set('folder-title-size', FOLDER_TITLE_SIZE)
    gs_set('folder-edge-padding-auto', False)
    gs_set('folder-edge-padding', FOLDER_PAGE_PADDING)
    dialog_heights = {}
    for size in (32, 96):
        gs_set('custom-icon-size', size)
        wait_for_config(size, 2, 3)
        open_test_folder()
        try:
            state = wait_for(
                lambda: (state := folder_state()) and
                    state.get('open') and
                    state.get('effectiveIconSize') == size and
                    state.get('rows') == FOLDER_ROWS and
                    state.get('columns') == FOLDER_COLUMNS and
                    state.get('rowSpacing') == FOLDER_ROW_SPACING and
                    state.get('columnSpacing') == FOLDER_COLUMN_SPACING and
                    folder_title_size_matches(state, FOLDER_TITLE_SIZE) and
                    folder_page_padding_matches(state) and
                    len(state.get('childIcons') or []) == len(FOLDER_APPS) and
                    all(icon == size for icon in state['childIcons']) and
                    state.get('dialog') and
                    state['dialog']['width'] > 0 and
                    state['dialog']['height'] > 0 and
                    folder_dialog_fits(state) and
                    folder_margins_balanced(state) and
                    folder_title_inside(state) and
                    state,
                f'folder grid at {size}px')
        except RuntimeError as error:
            print(f'folder state at {size}px: {json.dumps(folder_state())}')
            raise error
        check(f'folder child icons follow {size}px setting',
            state['effectiveIconSize'] == size and
            all(icon == size for icon in state['childIcons']), state)
        check_folder_dialog_fit(state, f'{size}px icons')
        check(f'folder dialog is smaller than the default at {size}px',
            state['dialog']['height'] < 700, state['dialog'])
        dialog_heights[size] = state['dialog']['height']
        time.sleep(0.5)

    check('folder grid keeps the configured rows and columns',
        state.get('rows') == FOLDER_ROWS and
        state.get('columns') == FOLDER_COLUMNS and
        state.get('rowSpacing') == FOLDER_ROW_SPACING and
        state.get('columnSpacing') == FOLDER_COLUMN_SPACING,
        state)
    check('folder page padding is uniform around the grid',
        folder_page_padding_matches(state), state.get('pagePadding'))
    margins = folder_horizontal_margins(state)
    check('folder dialog side margins are balanced',
        folder_margins_balanced(state), margins)
    check('folder title and edit button stay inside and centered',
        folder_title_inside(state),
        {'title': state.get('title'), 'dialog': state.get('dialog')})
    check('folder dialog height follows the icon size',
        dialog_heights[32] < dialog_heights[96], dialog_heights)
    check('folder title uses the configured size',
        folder_title_size_matches(state, FOLDER_TITLE_SIZE),
        state.get('title'))
    check('folder edit button scales with the title size',
        folder_edit_scales_with_title(state), state.get('title'))

    named_height = state['dialog']['height']
    gs_set('show-app-names', False)
    hidden = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('childLabels') and
            all(value is False for value in state['childLabels']) and
            state.get('mainLabels') and
            all(value is False for value in state['mainLabels']
                if value is not None) and
            state.get('dialog') and
            state['dialog']['height'] < named_height - 8 and
            folder_dialog_fits(state) and
            state,
        'app names hidden')
    check('app names hide in grid and folders',
        all(value is False for value in hidden['childLabels']) and
        all(value is False for value in hidden['mainLabels']
            if value is not None), hidden)
    check_folder_dialog_fit(hidden, 'labels hidden')

    gs_set('show-app-names', True)
    shown = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('childLabels') and
            all(value is True for value in state['childLabels']) and
            state.get('mainLabels') and
            all(value is True for value in state['mainLabels']
                if value is not None) and
            state.get('dialog') and
            state['dialog']['height'] >= named_height - 2 and
            folder_dialog_fits(state) and
            state,
        'app names shown')
    check('app names show again',
        all(value is True for value in shown['childLabels']) and
        all(value is True for value in shown['mainLabels']
            if value is not None), shown)
    check_folder_dialog_fit(shown, 'labels shown')

    gs_set('folder-columns', 3)
    square = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == FOLDER_ROWS and
            state.get('columns') == 3 and
            state.get('itemCount') == len(FOLDER_APPS) and
            state.get('pageCount') == 1 and
            folder_page_padding_matches(state) and
            state.get('dialog') and
            abs(state['dialog']['width'] - state['dialog']['height']) <= 2 and
            folder_dialog_fits(state) and
            folder_title_inside(state) and
            state,
        'square folder panel')
    check('square folder grids use a square panel',
        abs(square['dialog']['width'] - square['dialog']['height']) <= 2,
        square['dialog'])
    gs_set('folder-columns', FOLDER_COLUMNS)
    wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == FOLDER_ROWS and
            state.get('columns') == FOLDER_COLUMNS and
            state.get('itemCount') == len(FOLDER_APPS) and
            folder_dialog_fits(state) and
            state,
        'restored rectangular folder panel')

    expanded_apps = FOLDER_APPS + [
        'appgrid-test-14.desktop',
        'appgrid-test-15.desktop',
    ]
    gs_set_at(FOLDER_SCHEMA, 'apps', str(expanded_apps))
    expanded = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('itemCount') == len(expanded_apps) and
            state.get('rows') == FOLDER_ROWS and
            state.get('columns') == FOLDER_COLUMNS and
            state.get('pageCount') == 1 and
            state.get('itemIds') == expanded_apps and
            folder_page_padding_matches(state) and
            folder_dialog_fits(state) and
            state,
        'six-app folder content fit')
    check('growing folder content merges into one page',
        expanded['rows'] == FOLDER_ROWS and
        expanded['columns'] == FOLDER_COLUMNS and
        expanded['pageCount'] == 1 and
        expanded['itemIds'] == expanded_apps, expanded)
    check_folder_dialog_fit(expanded, 'six apps')

    gs_set('folder-rows', 2)
    gs_set('folder-columns', 2)
    paged = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == 2 and
            state.get('columns') == 2 and
            state.get('pageCount') == 2 and
            state.get('itemCount') == len(expanded_apps) and
            state.get('itemIds') == expanded_apps and
            state.get('dialog') and
            state,
        'paged six-app folder', timeout=30)
    try:
        wait_for(lambda: folder_dialog_fits(folder_state()),
            'paged six-app fit', timeout=10)
    except RuntimeError:
        pass
    paged = folder_state()
    check('shrinking folder capacity reflows into pages',
        paged['rows'] == 2 and paged['columns'] == 2 and
        paged['pageCount'] == 2 and
        paged['itemIds'] == expanded_apps,
        paged)
    check_folder_dialog_fit(paged, 'paged six apps')
    vertical = folder_vertical_margins(paged)
    check('paged folder grid is vertically centered',
        bool(vertical and vertical['items'] == 4 and
            vertical['top'] >= 20 and vertical['bottom'] >= 20 and
            abs(vertical['top'] - vertical['bottom']) <= 100),
        vertical)
    horizontal = folder_horizontal_margins(paged)
    check('paged folder side margins stay tight',
        bool(horizontal and horizontal['left'] >= 20 and
            horizontal['right'] >= 20 and
            horizontal['left'] <= 140 and horizontal['right'] <= 140),
        horizontal)

    gs_set('folder-rows', FOLDER_ROWS)
    gs_set('folder-columns', FOLDER_COLUMNS)
    merged = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == FOLDER_ROWS and
            state.get('columns') == FOLDER_COLUMNS and
            state.get('pageCount') == 1 and
            state.get('itemIds') == expanded_apps and
            folder_page_padding_matches(state) and
            folder_dialog_fits(state) and
            state,
        'merged six-app folder')
    check('growing folder capacity merges pages again',
        merged['pageCount'] == 1 and merged['rows'] == FOLDER_ROWS and
        merged['columns'] == FOLDER_COLUMNS and
        merged['itemIds'] == expanded_apps, merged)
    check_folder_dialog_fit(merged, 'paged-to-fit')

    gs_set_at(FOLDER_SCHEMA, 'apps', str(FOLDER_APPS))
    shrunk = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('itemCount') == len(FOLDER_APPS) and
            state.get('itemIds') == FOLDER_APPS and
            state.get('rows') == FOLDER_ROWS and
            state.get('columns') == FOLDER_COLUMNS and
            state.get('pageCount') == 1 and
            folder_page_padding_matches(state) and
            folder_dialog_fits(state) and
            state,
        'restored four-app folder')
    check_folder_dialog_fit(shrunk, 'apps restored')

    set_extension_enabled(False)
    try:
        restored = wait_for(
            lambda: (state := folder_state()) and
                state.get('fixedIconSize') == -1 and
                (state.get('effectiveIconSize') or 0) > 0 and
                state.get('rows') == 3 and
                state.get('columns') == 3 and
                (state.get('rowSpacing') or 0) > 0 and
                state.get('rowSpacing') == state.get('columnSpacing') and
                state.get('rowSpacing') not in (8, 14) and
                state.get('dialog') and
                not (state['dialog'].get('style') or '').strip() and
                state['dialog']['height'] >= 500 and
                state,
            'folder adaptive layout restoration')
    except RuntimeError as error:
        print(f'folder state after disable: {json.dumps(folder_state())}')
        raise error
    check('folder restores adaptive layout on disable',
        restored['fixedIconSize'] == -1 and
        restored['rows'] == 3 and restored['columns'] == 3 and
        restored['rowSpacing'] > 0 and
        restored['rowSpacing'] == restored['columnSpacing'] and
        restored['rowSpacing'] not in (8, 14),
        restored)
    check('folder dialog restores the default size on disable',
        not (restored['dialog'].get('style') or '').strip() and
        restored['dialog']['height'] >= 500, restored['dialog'])
    check('folder title restores the system size on disable',
        folder_title_follows_theme(restored, FOLDER_TITLE_SIZE),
        restored.get('title'))
    set_extension_enabled(True)
    wait_for_config(96, 2, 3)
    try:
        reenabled = wait_for(
            lambda: (state := folder_state()) and
                state.get('open') and
                state.get('rows') == FOLDER_ROWS and
                state.get('columns') == FOLDER_COLUMNS and
                state.get('rowSpacing') == FOLDER_ROW_SPACING and
                state.get('columnSpacing') == FOLDER_COLUMN_SPACING and
                state.get('dialog') and
                folder_page_padding_matches(state) and
                folder_dialog_fits(state) and
                state,
            'folder dialog content fit after re-enable')
    except RuntimeError:
        print(f'folder state after re-enable: {json.dumps(folder_state())}')
        print(f'folder fit after re-enable: '
            f'{json.dumps(dialog_fit_metrics(folder_state()))}')
        print(f'folder settings after re-enable: '
            f'{gs_get("folder-row-spacing")} / '
            f'{gs_get("folder-column-spacing")} / '
            f'{gs_get("folder-rows")} / {gs_get("folder-columns")} / '
            f'{gs_get("custom-icon-size")}')
        raise
    check_folder_dialog_fit(reenabled, 're-enabled')
    check('folder spacing survives re-enable',
        reenabled.get('rowSpacing') == FOLDER_ROW_SPACING and
        reenabled.get('columnSpacing') == FOLDER_COLUMN_SPACING,
        reenabled)
    custom_edit_width = (reenabled.get('title') or {}).get('edit', {}).get(
        'width') or 0
    gs_set('folder-title-size', 0)
    auto_title = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            folder_title_follows_theme(state, FOLDER_TITLE_SIZE) and
            folder_dialog_fits(state) and
            state.get('title') and
            state['title']['edit']['width'] > custom_edit_width + 2 and
            state,
        'system folder title')
    check('folder title follows the system size at 0',
        folder_title_follows_theme(auto_title, FOLDER_TITLE_SIZE),
        auto_title.get('title'))
    check('folder edit button grows with the system title',
        auto_title['title']['edit']['width'] > custom_edit_width + 2,
        {'custom': custom_edit_width, 'title': auto_title.get('title')})
    close_test_folder()


def check_paged_folder_fit():
    expanded_apps = FOLDER_APPS + [
        f'appgrid-test-{index}.desktop' for index in range(14, 21)]
    gs_set_at(FOLDER_SCHEMA, 'apps', str(expanded_apps))
    gs_set('use-presets', True)
    gs_set('preset-level', 2)
    gs_set('folder-rows', 3)
    gs_set('folder-columns', 3)
    gs_set('folder-row-spacing', 12)
    gs_set('folder-column-spacing', 12)
    gs_set('folder-title-size', 20)
    gs_set('folder-edge-padding-auto', False)
    gs_set('folder-edge-padding', FOLDER_PAGE_PADDING)
    wait_for(lambda: folder_state().get('found'),
        'paged fit folder icon', timeout=30)
    open_test_folder()
    state = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == 3 and
            state.get('columns') == 3 and
            state.get('itemCount') == len(expanded_apps) and
            state.get('pageCount') == 2 and
            state.get('fixedIconSize') == 48 and
            state,
        'paged 3x3 folder', timeout=30)
    try:
        wait_for(lambda: folder_dialog_fits(folder_state()),
            'paged 3x3 folder fit', timeout=10)
    except RuntimeError:
        pass
    state = folder_state()
    check_folder_dialog_fit(state, 'paged 3x3 48px')
    horizontal = folder_horizontal_margins(state)
    vertical = folder_vertical_margins(state)
    margins = {**(horizontal or {}), **(vertical or {})}
    check('paged folder margins stay tight',
        bool(horizontal and vertical and
            min(horizontal['left'], horizontal['right'],
                vertical['top'], vertical['bottom']) >= 20 and
            max(horizontal['left'], horizontal['right'],
                vertical['top'], vertical['bottom']) <= 140),
        margins)
    close_test_folder()
    gs_set('folder-columns', 3)
    gs_set_at(FOLDER_SCHEMA, 'apps', str(FOLDER_APPS))


def check_folder_edge_padding():
    gs_set('use-presets', False)
    gs_set('custom-icon-size', 32)
    gs_set('folder-rows', FOLDER_ROWS)
    gs_set('folder-columns', FOLDER_COLUMNS)
    gs_set('folder-row-spacing', FOLDER_ROW_SPACING)
    gs_set('folder-column-spacing', FOLDER_COLUMN_SPACING)
    gs_set('folder-title-size', FOLDER_TITLE_SIZE)
    gs_set('folder-edge-padding-auto', True)
    wait_for_config(32, 2, 3)
    open_test_folder()
    auto = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('fixedIconSize') == 32 and
            state.get('pageCount') == 1 and
            folder_padding_matches(state, 12) and
            folder_dialog_fits(state) and
            state,
        'automatic folder edge padding at 32px')
    check('automatic edge padding follows a 32px icon',
        folder_padding_matches(auto, 12), auto.get('pagePadding'))
    check_folder_dialog_fit(auto, 'automatic edge 32px')
    auto_width = auto['dialog']['width']
    auto_height = auto['dialog']['height']

    gs_set('folder-edge-padding-auto', False)
    gs_set('folder-edge-padding', 40)
    manual = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            folder_padding_matches(state, 40) and
            state.get('dialog') and
            state['dialog']['width'] == auto_width + 56 and
            state['dialog']['height'] == auto_height + 56 and
            folder_dialog_fits(state) and
            state,
        'manual folder edge padding')
    check('manual edge padding overrides the automatic value',
        folder_padding_matches(manual, 40), manual.get('pagePadding'))
    check('manual edge padding resizes the dialog by both edges',
        manual['dialog']['width'] == auto_width + 56 and
        manual['dialog']['height'] == auto_height + 56,
        {'automatic': [auto_width, auto_height],
         'manual': [manual['dialog']['width'], manual['dialog']['height']]})
    check_folder_dialog_fit(manual, 'manual edge 40px')

    gs_set('custom-icon-size', 96)
    gs_set('folder-edge-padding-auto', True)
    wait_for_config(96, 2, 3)
    capped = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('fixedIconSize') == 96 and
            state.get('pageCount') == 1 and
            folder_padding_matches(state, 24) and
            folder_dialog_fits(state) and
            state,
        'automatic folder edge padding at 96px')
    check('automatic edge padding caps at 24 px for large icons',
        folder_padding_matches(capped, 24), capped.get('pagePadding'))
    check_folder_dialog_fit(capped, 'automatic edge 96px')

    gs_set('custom-icon-size', 32)
    wait_for_config(32, 2, 3)
    expanded_apps = FOLDER_APPS + [
        'appgrid-test-14.desktop',
        'appgrid-test-15.desktop',
    ]
    gs_set_at(FOLDER_SCHEMA, 'apps', str(expanded_apps))
    gs_set('folder-rows', 2)
    gs_set('folder-columns', 2)
    paged = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('pageCount') == 2 and
            state.get('itemCount') == len(expanded_apps) and
            (padding := state.get('pagePadding') or {}) and
            padding.get('top') == 12 and
            padding.get('bottom') == 12 and
            padding.get('left') == padding.get('right') and
            (padding.get('left') or 0) >= 40 and
            (state.get('indicatorHeight') or 0) > 0 and
            folder_dialog_fits(state) and
            state,
        'automatic paged edge padding')
    padding = paged.get('pagePadding') or {}
    check('automatic edge padding keeps arrow strips on paged folders',
        padding.get('top') == 12 and padding.get('bottom') == 12 and
        padding.get('left') == padding.get('right') and
        padding.get('left') >= 40, padding)
    check_folder_dialog_fit(paged, 'automatic paged edge')

    gs_set('folder-row-spacing', 0)
    gs_set('folder-edge-padding-auto', False)
    gs_set('folder-edge-padding', 96)
    wide = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('pageCount') == 2 and
            folder_padding_matches(state, 96) and
            folder_dialog_fits(state) and
            state,
        'manual paged edge padding')
    check('manual edge padding applies to paged folder margins',
        folder_padding_matches(wide, 96), wide.get('pagePadding'))
    check_folder_dialog_fit(wide, 'manual paged edge')

    close_test_folder()
    gs_set('folder-edge-padding-auto', True)
    gs_set('folder-edge-padding', FOLDER_PAGE_PADDING)
    gs_set('folder-rows', FOLDER_ROWS)
    gs_set('folder-columns', FOLDER_COLUMNS)
    gs_set('folder-row-spacing', FOLDER_ROW_SPACING)
    gs_set_at(FOLDER_SCHEMA, 'apps', str(FOLDER_APPS))
    wait_for(lambda: folder_state().get('found'), 'edge padding cleanup')


def set_snapshot_layout(icon_size, rows, columns, apps, folder_rows,
    folder_columns, show_names):
    gs_set('use-presets', False)
    gs_set('custom-icon-size', icon_size)
    gs_set('custom-rows', rows)
    gs_set('custom-columns', columns)
    gs_set('custom-row-spacing', 8)
    gs_set('custom-column-spacing', 14)
    gs_set('show-app-names', show_names)
    gs_set('folder-rows', folder_rows)
    gs_set('folder-columns', folder_columns)
    gs_set('folder-row-spacing', FOLDER_ROW_SPACING)
    gs_set('folder-column-spacing', FOLDER_COLUMN_SPACING)
    gs_set('folder-title-size', FOLDER_TITLE_SIZE)
    gs_set('folder-edge-padding-auto', True)
    gs_set_at(FOLDER_SCHEMA, 'apps', str(apps))
    open_apps()
    wait_for_config(icon_size, rows, columns)


def save_pages():
    open_apps()
    eval_js('Main.overview._overview._controls.appDisplay._savePages()')
    time.sleep(0.5)


def layout_summary(icon_size, rows, columns, folder_rows, folder_columns,
    show_names):
    return {
        'iconSize': icon_size,
        'rows': rows,
        'columns': columns,
        'folderRows': folder_rows,
        'folderColumns': folder_columns,
        'showNames': show_names,
        'pages': 1,
    }


def check_layout_snapshots():
    close_test_folder()
    layout_a_apps = list(FOLDER_APPS)
    layout_b_apps = [
        'appgrid-test-14.desktop',
        'appgrid-test-15.desktop',
        'appgrid-test-10.desktop',
        'appgrid-test-98.desktop',
    ]
    set_snapshot_layout(32, 3, 4, layout_a_apps, 3, 4, True)
    open_test_folder()
    wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == 3 and
            state.get('columns') == 4 and
            state.get('itemIds') == layout_a_apps,
        'snapshot layout A folder')
    save_pages()
    layout_a = capture_layout('Layout A', layout_summary(
        32, 3, 4, 3, 4, True))
    check('layout A is saved', bool(layout_a), layout_a)

    write_test_app('appgrid-test-99.desktop')
    write_test_app('appgrid-test-98.desktop')
    wait_for_app('appgrid-test-99.desktop', True, 'newly installed app')
    wait_for_app('appgrid-test-98.desktop', True,
        'folder app installed for uninstall checks')
    close_test_folder()
    open_apps()
    new_app_ids = wait_for(
        lambda: (ids := main_item_ids()) and
            'appgrid-test-99.desktop' in ids and ids,
        'new app in the grid', timeout=20)
    check('new app appears in the grid before restoring',
        'appgrid-test-99.desktop' in new_app_ids, new_app_ids[-6:])

    set_snapshot_layout(64, 2, 2, layout_b_apps, 2, 2, False)
    open_test_folder()
    wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == 2 and
            state.get('columns') == 2 and
            state.get('itemIds') == layout_b_apps,
        'snapshot layout B folder')
    save_pages()
    wait_for(
        lambda: 'appgrid-test-99.desktop' in
        gs_get_at('org.gnome.shell', 'app-picker-layout'),
        'new app in the saved picker', timeout=10)
    layout_b = capture_layout('Layout B', layout_summary(
        64, 2, 2, 2, 2, False))
    check('layout B is saved', bool(layout_b), layout_b)

    stored_ids = {item['id'] for item in list_layouts()}
    check('two independent layouts are stored',
        {layout_a, layout_b} <= stored_ids, stored_ids)
    snapshot_a = show_layout(layout_a)
    snapshot_b = show_layout(layout_b)
    folder_apps_a = parse_strv(
        snapshot_a['folders']['items'][FOLDER_ID]['apps']['value'])
    folder_apps_b = parse_strv(
        snapshot_b['folders']['items'][FOLDER_ID]['apps']['value'])
    check('layout A snapshot stores its folder children in order',
        folder_apps_a == layout_a_apps, folder_apps_a)
    check('layout B snapshot stores its folder children in order',
        folder_apps_b == layout_b_apps, folder_apps_b)
    check('layout A predates the newly installed app',
        'appgrid-test-99.desktop' not in
        snapshot_a['appPicker']['value'])
    check('layout B was captured with the newly installed app',
        'appgrid-test-99.desktop' in
        snapshot_b['appPicker']['value'])

    close_test_folder()
    open_apps()
    restore_layout(layout_a)
    wait_for_config(32, 3, 4)
    check('restore A restores app names',
        gs_get('show-app-names') == 'true', gs_get('show-app-names'))
    check('restore A restores folder apps',
        parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps')) == layout_a_apps,
        gs_get_at(FOLDER_SCHEMA, 'apps'))
    open_test_folder()
    state_a = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == 3 and
            state.get('columns') == 4 and
            state.get('itemIds') == layout_a_apps and
            state,
        'restored layout A folder', timeout=20)
    check('restore A shows its folder children in order',
        state_a.get('itemIds') == layout_a_apps, state_a.get('itemIds'))
    close_test_folder()
    open_apps()
    restored_pages = wait_for(
        lambda: (pages := live_pages()) and
            'appgrid-test-99.desktop' in flattened(pages) and pages,
        'new app after restoring layout A', timeout=20)
    restored_ids = flattened(restored_pages)
    # Shell assigns apps missing from the restored picker to page 1 and then
    # shifts them while placing saved items, so assert retention and the
    # untouched first page rather than an exact slot.
    new_apps = {'appgrid-test-98.desktop', 'appgrid-test-99.desktop'}
    check('restoring an older layout keeps newly installed apps',
        new_apps <= set(restored_ids), restored_ids[-6:])
    saved_order = [item for page in snapshot_a['appPickerPages']
        for item in page]
    saved_set = set(saved_order)
    check('restore keeps every saved top-level app',
        saved_set <= set(restored_ids),
        sorted(saved_set - set(restored_ids)))
    saved_available = [item for item in saved_order
        if item in restored_ids]
    check('restored first page follows the saved order',
        restored_pages[0] ==
        saved_available[:len(restored_pages[0])],
        {'saved': saved_available[:len(restored_pages[0])],
            'restored': restored_pages[0]})
    check('new apps are not placed on the first restored page',
        not (new_apps & set(restored_pages[0])), restored_pages[0])

    open_apps()
    restore_layout(layout_b)
    wait_for_config(64, 2, 2)
    check('restore B restores hidden app names',
        gs_get('show-app-names') == 'false', gs_get('show-app-names'))
    check('restore B restores folder apps',
        parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps')) == layout_b_apps,
        gs_get_at(FOLDER_SCHEMA, 'apps'))
    open_test_folder()
    state_b = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == 2 and
            state.get('columns') == 2 and
            state.get('itemIds') == layout_b_apps and
            state,
        'restored layout B folder', timeout=20)
    check('restore B shows its folder children in order',
        state_b.get('itemIds') == layout_b_apps, state_b.get('itemIds'))
    close_test_folder()

    snapshot_missing = copy.deepcopy(snapshot_a)
    snapshot_missing['id'] = f'missing-{int(time.time() * 1000)}'
    snapshot_missing['name'] = 'Layout missing app'
    snapshot_missing['created'] = datetime.now(timezone.utc) \
        .isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    missing_apps = parse_strv(
        snapshot_missing['folders']['items'][FOLDER_ID]['apps']
        ['value'])
    missing_apps.append('appgrid-missing.desktop')
    snapshot_missing['folders']['items'][FOLDER_ID]['apps']['value'] = \
        str(missing_apps)
    missing_id = append_layout(snapshot_missing)

    open_apps()
    restore_layout(missing_id)
    wait_for_config(32, 3, 4)
    restored_apps = parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps'))
    check('restore keeps a missing app id in the folder settings',
        'appgrid-missing.desktop' in restored_apps, restored_apps)
    open_test_folder()
    state_missing = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('itemIds') == layout_a_apps and
            state,
        'folder after restoring a missing app', timeout=20)
    check('restore skips a folder app that is not installed',
        state_missing.get('itemIds') == layout_a_apps,
        state_missing.get('itemIds'))
    check('extension stays active after restoring a missing app',
        extension_active())
    close_test_folder()

    remove_test_app('appgrid-test-98.desktop')
    wait_for_app('appgrid-test-98.desktop', False, 'app 98 uninstalled')
    open_apps()
    restore_layout(layout_b)
    wait_for_config(64, 2, 2)
    uninstalled_b_apps = parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps'))
    check('restore B keeps a really uninstalled folder app id',
        'appgrid-test-98.desktop' in uninstalled_b_apps,
        uninstalled_b_apps)
    open_test_folder()
    state_uninstalled = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('rows') == 2 and
            state.get('columns') == 2 and
            state.get('itemIds') == layout_b_apps[:-1] and
            state,
        'folder after a real uninstall', timeout=20)
    check('restored folder skips a really uninstalled app',
        state_uninstalled.get('itemIds') == layout_b_apps[:-1],
        state_uninstalled.get('itemIds'))
    check('extension stays active after a real folder uninstall',
        extension_active())
    close_test_folder()

    write_test_app('appgrid-test-98.desktop')
    wait_for_app('appgrid-test-98.desktop', True, 'app 98 reinstalled')
    open_test_folder()
    state_reinstalled = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('itemIds') == layout_b_apps and
            state,
        'folder after reinstalling the app', timeout=20)
    check('reinstalled app returns to its saved folder position',
        state_reinstalled.get('itemIds') == layout_b_apps,
        state_reinstalled.get('itemIds'))
    close_test_folder()

    remove_test_app('appgrid-test-99.desktop')
    wait_for_app('appgrid-test-99.desktop', False, 'app 99 uninstalled')
    open_apps()
    restore_layout(layout_b)
    wait_for_config(64, 2, 2)
    check('restored picker keeps a really uninstalled app id',
        'appgrid-test-99.desktop' in
        gs_get_at('org.gnome.shell', 'app-picker-layout'))
    ids_without_99 = wait_for(
        lambda: (ids := main_item_ids()) and
            'appgrid-test-99.desktop' not in ids and ids,
        'grid after a real top-level uninstall', timeout=20)
    check('restored grid skips a really uninstalled app',
        'appgrid-test-99.desktop' not in ids_without_99)
    check('extension stays active after a real top-level uninstall',
        extension_active())

    write_test_app('appgrid-test-99.desktop')
    wait_for_app('appgrid-test-99.desktop', True, 'app 99 reinstalled')
    ids_with_99 = wait_for(
        lambda: (ids := main_item_ids()) and
            'appgrid-test-99.desktop' in ids and ids,
        'grid after reinstalling the app', timeout=20)
    check('reinstalled top-level app returns to the saved grid',
        'appgrid-test-99.desktop' in ids_with_99)

    open_apps()
    wait_for_config(64, 2, 2)
    save_pages()
    same_capacity = capture_layout('Layout same capacity', layout_summary(
        64, 2, 2, 2, 2, False))
    same_snapshot = show_layout(same_capacity)
    gs_set('custom-icon-size', 48)
    gs_set('show-app-names', True)
    wait_for_config(48, 2, 2)
    open_apps()
    restore_layout(same_capacity)
    wait_for_config(64, 2, 2)
    same_pages = wait_for(
        lambda: (pages := live_pages()) and pages,
        'same-capacity restore', timeout=20)
    check('restore keeps page boundaries when the capacity matches',
        same_pages == same_snapshot['appPickerPages'],
        {'saved': same_snapshot['appPickerPages'],
            'restored': same_pages})
    check('restore still applies the saved label setting',
        gs_get('show-app-names') == 'false', gs_get('show-app-names'))

    write_test_app('appgrid-test-97.desktop')
    wait_for_app('appgrid-test-97.desktop', True,
        'desktop-id rename source installed')
    open_apps()
    wait_for(
        lambda: 'appgrid-test-97.desktop' in main_item_ids(),
        'rename source in the grid', timeout=20)
    save_pages()
    renamed_layout = capture_layout('Layout renamed id', layout_summary(
        64, 2, 2, 2, 2, False))
    renamed_snapshot = show_layout(renamed_layout)
    check('rename snapshot stores the old desktop id',
        'appgrid-test-97.desktop' in renamed_snapshot['appPicker']['value'],
        renamed_snapshot['appPicker']['value'][-200:])

    rename_source = DATA_HOME / 'applications' / 'appgrid-test-97.desktop'
    rename_source.rename(
        DATA_HOME / 'applications' / 'appgrid-test-96.desktop')
    eval_js("Shell.AppSystem.get_default().emit('installed-changed'); 1")
    wait_for_app('appgrid-test-97.desktop', False,
        'desktop id removed by rename')
    wait_for_app('appgrid-test-96.desktop', True,
        'desktop id added by rename')

    open_apps()
    restore_layout(renamed_layout)
    wait_for_config(64, 2, 2)
    check('restored picker keeps the renamed-away desktop id',
        'appgrid-test-97.desktop' in
        gs_get_at('org.gnome.shell', 'app-picker-layout'))
    renamed_pages = wait_for(
        lambda: (pages := live_pages()) and
            'appgrid-test-96.desktop' in flattened(pages) and pages,
        'grid after a desktop-id rename', timeout=20)
    renamed_ids = flattened(renamed_pages)
    check('desktop-id rename is not migrated',
        'appgrid-test-96.desktop' in renamed_ids and
        'appgrid-test-97.desktop' not in renamed_ids,
        renamed_ids[-6:])
    renamed_saved_order = [item for page in
        renamed_snapshot['appPickerPages'] for item in page]
    renamed_saved_set = set(renamed_saved_order)
    check('rename restore drops only the renamed-away id',
        renamed_saved_set - set(renamed_ids) ==
        {'appgrid-test-97.desktop'},
        sorted(renamed_saved_set - set(renamed_ids)))
    renamed_available = [item for item in renamed_saved_order
        if item in renamed_ids]
    check('rename restore keeps the saved first-page order',
        renamed_pages[0] ==
        renamed_available[:len(renamed_pages[0])],
        {'saved': renamed_available[:len(renamed_pages[0])],
            'restored': renamed_pages[0]})
    check('renamed app is not placed on the first restored page',
        'appgrid-test-96.desktop' not in renamed_pages[0], renamed_pages[0])
    check('extension stays active after a desktop-id rename',
        extension_active())

    close_test_folder()
    extra_apps = ['appgrid-test-11.desktop', 'appgrid-test-12.desktop']
    create_extra_folder(extra_apps)
    wait_for(
        lambda: EXTRA_FOLDER_ID in folder_children(),
        'extra folder created', timeout=10)
    open_apps()
    restore_layout(layout_b)
    wait_for_config(64, 2, 2)
    children_after_restore = folder_children()
    check('restoring a snapshot drops a folder created later',
        EXTRA_FOLDER_ID not in children_after_restore and
        FOLDER_ID in children_after_restore, children_after_restore)
    extra_name = ast.literal_eval(
        gs_get_at(EXTRA_FOLDER_SCHEMA, 'name'))
    extra_saved_apps = parse_strv(
        gs_get_at(EXTRA_FOLDER_SCHEMA, 'apps'))
    check('later folder settings stay orphaned after restore',
        extra_name == EXTRA_FOLDER_NAME and extra_saved_apps == extra_apps,
        {'name': extra_name, 'apps': extra_saved_apps})
    later_ids = wait_for(
        lambda: (ids := main_item_ids()) and
            set(extra_apps) <= set(ids) and ids,
        'apps from the later folder stay in the grid', timeout=20)
    check('apps from the later folder are not lost',
        set(extra_apps) <= set(later_ids), later_ids[-8:])

    close_test_folder()
    remove_folder(FOLDER_ID, reset=True)
    wait_for(
        lambda: FOLDER_ID not in folder_children(),
        'probe folder removed', timeout=10)
    open_apps()
    restore_layout(layout_b)
    wait_for_config(64, 2, 2)
    check('restoring a snapshot recreates a deleted folder',
        FOLDER_ID in folder_children(), folder_children())
    check('recreated folder restores its saved apps',
        parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps')) == layout_b_apps,
        gs_get_at(FOLDER_SCHEMA, 'apps'))
    open_test_folder()
    state_recreated = wait_for(
        lambda: (state := folder_state()) and
            state.get('open') and
            state.get('itemIds') == layout_b_apps and
            state,
        'recreated folder after restore', timeout=20)
    check('recreated folder opens with its saved children',
        state_recreated.get('itemIds') == layout_b_apps,
        state_recreated.get('itemIds'))
    close_test_folder()

    remove_folder(EXTRA_FOLDER_ID, reset=True)
    for app_id in ('appgrid-test-96.desktop', 'appgrid-test-98.desktop',
        'appgrid-test-99.desktop'):
        (DATA_HOME / 'applications' / f'{app_id}').unlink(
            missing_ok=True)
    try:
        eval_js(
            "Shell.AppSystem.get_default().emit('installed-changed'); 1")
    except Exception:
        pass


def check_grid_sort():
    def sort_grid(descending, position, name='', sort_folders=False, non_latin='mixed'):
        return ast.literal_eval(output([
            'gdbus', 'call', '--session', '--dest', 'org.gnome.Shell',
            '--object-path', '/org/gnome/Shell/Extensions/AppGridFit',
            '--method', 'org.gnome.Shell.Extensions.AppGridFit.SortGridWithOptions',
            str(descending).lower(), position, name, str(sort_folders).lower(), non_latin,
        ]))

    def expected_order(descending, position):
        return eval_js(f'''
const display = Main.overview._overview._controls.appDisplay;
const folders = new Set(display._folderIcons);
const groups = [[], []];
const collator = new Intl.Collator();
for (const item of display._grid.layout_manager._pages.flatMap(page => page.visibleChildren))
    groups[Number(folders.has(item))].push(item);
for (const group of groups)
    group.sort((left, right) => ({-1 if descending else 1}) *
        collator.compare(left.name, right.name));
JSON.stringify({"groups.reverse().flat()" if position == 'first' else 'groups.flat()'}
    .map(item => item.id));
''')

    def restore_grid(snapshot_id):
        return output([
            'gdbus', 'call', '--session', '--dest', 'org.gnome.Shell',
            '--object-path', '/org/gnome/Shell/Extensions/AppGridFit',
            '--method', 'org.gnome.Shell.Extensions.AppGridFit.RestoreLayout',
            snapshot_id,
        ]) == '(true,)'

    close_test_folder()
    open_apps()
    removed_ids = {'appgrid-test-96.desktop', 'appgrid-test-98.desktop',
        'appgrid-test-99.desktop'}
    wait_for(lambda: removed_ids.isdisjoint(main_item_ids()),
        'grid after the snapshot test apps are uninstalled', timeout=30)
    previous_store = gs_get('layout-snapshots')
    previous_folder_sort = gs_get('sort-folder-apps')
    previous_non_latin = gs_get('app-grid-non-latin-position')
    app_ids = parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps'))
    new_app = 'appgrid-sort-new.desktop'
    chinese_app = 'appgrid-sort-chinese.desktop'
    try:
        check('application ordering defaults to manual',
            gs_get('app-grid-sort-order') == "'manual'", gs_get('app-grid-sort-order'))
        check('folder sorting is off by default', previous_folder_sort == 'false')
        gs_set('layout-snapshots', '')
        folder_before = folder_state()['itemIds']
        ascending = expected_order(False, 'first')
        result = sort_grid(False, 'first')
        check('sorting without backup sorts across pages and puts folders first',
            result[0] in ('sorted', 'unchanged') and
            flattened(live_pages()) == ascending and not snapshot_store(),
            result)
        persisted_before = gs_get_at('org.gnome.shell', 'app-picker-layout')
        eval_js('''
const display = Main.overview._overview._controls.appDisplay;
display._moveItem(display._grid.getItemsAtPage(0)[1], 0, 0);
true;
''')
        before = live_pages()
        check('the live pre-sort layout differs from its saved order',
            flattened(before) != ascending and
            gs_get_at('org.gnome.shell', 'app-picker-layout') == persisted_before,
            before[0])
        size = len(before[0])
        descending = expected_order(True, 'last')
        check('sorting the grid with the switch off keeps the folder order',
            folder_state()['itemIds'] == folder_before, folder_before)
        result, snapshot_id = sort_grid(True, 'last', 'Before sorting', sort_folders=True)
        after = live_pages()
        check('descending sort fills pages with folders last',
            result == 'sorted' and len(after) > 1 and
            all(len(page) == size for page in after[:-1]) and
            flattened(after) == descending and
            parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps')) == app_ids,
            result)
        folder_descending = sorted(folder_before, reverse=True)
        wait_for(lambda: folder_state()['itemIds'] == folder_descending,
            'live folder uses descending order')
        check('folder ordering preserves manual membership and order in settings',
            parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps')) == app_ids)
        backup = show_layout(snapshot_id)
        check('the sort backup captures the live pre-sort pages',
            backup['appPickerPages'] == before, backup['appPickerPages'])
        picker = gs_get_at('org.gnome.shell', 'app-picker-layout')
        seed = snapshot_store()[0]
        write_snapshot_store([dict(seed, id=f'full-sort-{index}') for index in range(20)])
        result = sort_grid(False, 'first', 'Full backup')
        check('a full snapshot store preserves the current arrangement',
            result == ('full', '') and live_pages() == after and
            gs_get_at('org.gnome.shell', 'app-picker-layout') == picker and
            len(snapshot_store()) == 20 and gs_get('sort-folder-apps') == 'true', result)
        write_snapshot_store([seed])
        check('Shell accepts a request to restore the sort backup', restore_grid(snapshot_id))
        restored = live_pages()
        check('restoring a sorted backup restores each page and turns sorting off',
            restored == before and gs_get('app-grid-sort-order') == "'manual'",
            {'before': before, 'restored': restored, 'mode': gs_get('app-grid-sort-order')})
        wait_for(lambda: folder_state()['itemIds'] == folder_before,
            'restoring the sort backup restores the manual folder order')

        legacy = dict(seed, id='legacy-sort-backup', settings={
            key: value for key, value in seed['settings'].items()
            if key not in ('app-grid-sort-order', 'app-grid-folder-position', 'sort-folder-apps')})
        write_snapshot_store([legacy])
        eval_js('''
const display = Main.overview._overview._controls.appDisplay;
display._moveItem(display._grid.getItemsAtPage(0)[1], 0, 0);
true;
''')
        check('repro live order differs even when the saved picker matches the backup',
            live_pages() != before and
            gs_get_at('org.gnome.shell', 'app-picker-layout') == backup['appPicker']['value'],
            live_pages()[0])
        check('restoring an older snapshot rebuilds the grid and returns to manual',
            restore_grid(legacy['id']) and live_pages() == before and
            gs_get('app-grid-sort-order') == "'manual'", gs_get('app-grid-sort-order'))

        gs_set('layout-snapshots', '')
        sort_grid(True, 'last')
        gs_set('app-grid-sort-order', 'manual')
        before_ui = live_pages()
        app, frame = launch_prefs_window()
        try:
            sorting_row = wait_for(lambda: atspi_find(app, lambda node:
                atspi_role(node) == 'list item' and
                atspi_name(node) == 'Application sorting'), 'Application sorting row')
            atspi_click(sorting_row, frame)
            sort_labels = ('Sort…', 'Sort by name…')
            wait_for(lambda: atspi_find_button(app, sort_labels), 'sort button')
            consolidation = atspi_wait_label(app, 'Consolidate app pages')
            check('manual order allows changing the consolidation switch',
                atspi_sensitive(consolidation))
            prefs_click_button(app, sort_labels, frame)
            dialog = wait_for(lambda: atspi_find(app, lambda node:
                atspi_role(node) in ('dialog', 'frame') and
                atspi_name(node) == 'Sort by name'), 'sort dialog')
            manual = wait_for(lambda: atspi_find(dialog, lambda node:
                atspi_role(node) in ('radio button', 'check box') and
                atspi_name(node) == 'Manual order'), 'manual sort option')
            check('preferences defaults to the manual option',
                manual.get_state_set().contains(atspi_module().StateType.CHECKED))
            atspi_wait_label(dialog, 'Also sort apps inside folders')
            atspi_wait_label(dialog, 'Non-Latin names')
            ascending_option = wait_for(lambda: atspi_find(dialog, lambda node:
                atspi_role(node) in ('radio button', 'check box') and
                atspi_name(node) == 'A → Z'), 'ascending sort option')
            atspi_click(ascending_option, dialog)
            sort_action = wait_for(lambda: atspi_find_button(dialog, ('Sort',)), 'apply alphabetical sort')
            atspi_click(sort_action, dialog)
            wait_for(lambda: atspi_find_button(app, ('View backup',)), 'view sort backup button')
            atspi_wait_label(app, 'Automatically enabled when sorting by name')
            layout_config = wait_for(lambda: (config := snapshot().get('config')) and
                config.get('consolidate') and config, 'effective page consolidation')
            page_counts = [len(page) for page in live_pages()]
            check('sorting enables consolidation without overwriting the manual preference',
                gs_get('consolidate-pages') == 'false' and all(
                    count == layout_config['rows'] * layout_config['columns']
                    for count in page_counts[:-1]), page_counts)
            check('preferences omits the successful sort message',
                atspi_find(app, lambda node: atspi_name(node) == 'App grid sorted') is None)
            store = snapshot_store()
            check('preferences sort saves a backup by default',
                len(store) == 1 and live_pages() != before_ui and
                show_layout(store[0]['id'])['appPickerPages'] == before_ui, store)
            prefs_click_button(app, ('View backup',), frame)
            atspi_wait_label(app, 'Saved layouts: 1')
            prefs_button(app, ('Save',))
            restore_detail = 'This replaces the current layout settings, app order and folder contents.'
            prefs_click_button(app, ('Restore',), frame)
            confirmation = atspi_wait_dialog(app)
            atspi_wait_label(confirmation,
                restore_detail + '\n\n' +
                'Restoring automatically switches to manual order and turns off automatic sorting.')
            prefs_click_button(confirmation, ('Restore',), frame)
            atspi_wait_dialog_closed(app)
            status = f'Restored “{store[0]["name"]}”'
            try:
                atspi_wait_label(app, status)
            except RuntimeError:
                print('restore status:', [atspi_name(node) for node in
                    atspi_collect(app, lambda node: atspi_name(node).startswith('Could not restore'))])
                raise
            restored_ui = live_pages()
            check('preferences restores the backed-up arrangement and manual mode',
                restored_ui == before_ui and gs_get('app-grid-sort-order') == "'manual'",
                {'before': before_ui, 'restored': restored_ui,
                    'mode': gs_get('app-grid-sort-order'),
                    'saved mode': store[0]['settings'].get('app-grid-sort-order')})
            prefs_click_button(app, ('Restore',), frame)
            confirmation = atspi_wait_dialog(app)
            atspi_wait_label(confirmation, restore_detail)
            prefs_click_button(confirmation, ('Cancel',), frame)
            atspi_wait_dialog_closed(app)
            prefs_click_button(app, ('Back',), frame)
            wait_for(lambda: atspi_find_button(app, sort_labels), 'return to sorting controls')
            check('restoring the backup re-enables the manual consolidation switch',
                atspi_sensitive(consolidation))
        finally:
            atspi_invoke(frame, 'window.close')

        sort_grid(True, 'last', sort_folders=True)
        write_test_app(new_app, 'ZZZZ AppGrid Sort Probe')
        wait_for_app(new_app, True, 'new app installed with auto-sort enabled')
        wait_for(lambda: main_item_ids()[0] == new_app, 'new app sorted to the first position')
        check('auto-sort applies the selected order to new apps',
            main_item_ids()[0] == new_app and gs_get('app-grid-sort-order') == "'descending'")
        gs_set_at(FOLDER_SCHEMA, 'apps', str([*app_ids, new_app]))
        wait_for(lambda: folder_state()['itemIds'] == [new_app, *folder_descending],
            'new folder member follows the selected order')
        gs_set('sort-folder-apps', False)
        wait_for(lambda: folder_state()['itemIds'] == [*folder_before, new_app],
            'switching off folder sorting restores the manual folder order')
        sort_grid(False, 'first', sort_folders=True)
        wait_for(lambda: folder_state()['itemIds'] == [*sorted(folder_before), new_app],
            'live folder uses ascending order')
        sort_grid(False, 'mixed', sort_folders=True, non_latin='first')
        write_test_app(chinese_app, '中文排序测试')
        wait_for_app(chinese_app, True, 'new Chinese-named app installed')
        wait_for(lambda: main_item_ids()[0] == chinese_app,
            'new Chinese-named app goes to the first group')
        sort_grid(True, 'mixed', sort_folders=True, non_latin='last')
        check('descending sorting puts the Chinese-named app in the last group',
            main_item_ids()[-1] == chinese_app and
            gs_get('app-grid-non-latin-position') == "'last'")
        gs_set_at(FOLDER_SCHEMA, 'apps', str([*app_ids, new_app, chinese_app]))
        wait_for(lambda: folder_state()['itemIds'] == [new_app, *folder_descending, chinese_app],
            'folder sorting also keeps the Chinese-named app in the last group')
        gs_set('app-grid-sort-order', 'manual')
        wait_for(lambda: folder_state()['itemIds'] == [*folder_before, new_app, chinese_app],
            'manual mode restores the manual folder order')
    finally:
        gs_set_at(FOLDER_SCHEMA, 'apps', str(app_ids))
        gs_set('sort-folder-apps', previous_folder_sort)
        gs_set('app-grid-non-latin-position', previous_non_latin)
        for app_id in (new_app, chinese_app):
            if (DATA_HOME / 'applications' / app_id).exists():
                remove_test_app(app_id)
        gs_set('layout-snapshots', previous_store)


def check_prefs_ui():
    gs_set('layout-snapshots', '')
    saved_settings = read_snapshot_settings()
    saved_folder_apps = parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps'))
    app, frame = launch_prefs_window()
    try:
        home_key, end_key, down_key, return_key = 0xff50, 0xff57, 0xff54, 0xff0d

        def choose_language(current, choice, expected, keys):
            atspi_click(atspi_wait_label(app, current), frame)
            atspi_wait_label(app, choice)
            atspi = atspi_module()
            for key in (*keys, return_key):
                atspi.generate_keyboard_event(key, None, atspi.KeySynthType.SYM)
            wait_for(lambda: gs_get('prefs-language') == repr(expected),
                f'preferences language {expected}')

        choose_language('Follow system', 'Svenska', 'sv', (end_key,))
        atspi_wait_label(app, 'Visa appnamn')
        choose_language('Svenska', '简体中文', 'zh_CN', (home_key, down_key, down_key))
        atspi_wait_label(app, '显示应用名称')
        choose_language('简体中文', 'English', 'en', (home_key, down_key))
        atspi_wait_label(app, 'Show application names')
        choose_language('English', 'Follow system', 'system', (home_key,))
        check('preferences switch languages in place',
            atspi_name(atspi_wait_label(app, 'Show application names')) == 'Show application names')
        row = wait_for(
            lambda: atspi_find(app, lambda node:
                atspi_role(node) == 'list item' and
                atspi_name(node) == 'Layout snapshots'),
            'Layout snapshots row', timeout=20)
        atspi_click(row, frame)
        status = atspi_wait_label(app, 'No saved layouts yet')
        check('prefs UI opens with no saved layouts',
            atspi_name(status) == 'No saved layouts yet',
            atspi_status_texts(app))

        atspi_set_snapshot_name(app, 'Prefs E2E')
        prefs_click_button(app, ('Save', 'Save current layout'), frame)
        status = atspi_wait_label(app, 'Saved “Prefs E2E”')
        check('prefs UI save reports the saved layout',
            atspi_name(status) == 'Saved “Prefs E2E”',
            atspi_status_texts(app))
        store = snapshot_store()
        check('prefs UI save stores the named layout',
            len(store) == 1 and store[0].get('name') == 'Prefs E2E',
            store)
        stored_settings = store[0].get('settings', {})
        check('prefs UI save stores every setting',
            all(stored_settings.get(key, {}).get('value') == value
                for key, value in saved_settings.items()),
            stored_settings)
        folder_item = store[0].get('folders', {}).get('items', {}) \
            .get(FOLDER_ID, {})
        stored_folder_apps = parse_strv(
            folder_item.get('apps', {}).get('value', '[]'))
        check('prefs UI save stores folder contents',
            stored_folder_apps == saved_folder_apps,
            {'expected': saved_folder_apps,
                'actual': stored_folder_apps})
        atspi_wait_label(app, 'Prefs E2E')
        check('prefs UI save shows the saved name and enables its actions',
            all(atspi_sensitive(prefs_button(app, (label,)))
                for label in ('Restore', 'Delete')))

        prefs_click_button(app, ('Export…',), frame)
        atspi_choose_snapshot_file('Export layout snapshot', 'Save')
        atspi_wait_label(app, 'Exported “Prefs E2E”', timeout=15)
        recent = ElementTree.parse(DATA_HOME / 'recently-used.xbel')
        exported = next(Path(unquote(urlparse(bookmark.attrib['href']).path))
            for bookmark in recent.findall('bookmark')
            if bookmark.attrib['href'].endswith('/appgrid-fit-layout.json'))
        file_data = json.loads(exported.read_text(encoding='utf-8'))
        check('prefs exports the selected snapshot', file_data.get('snapshot') == store[0])
        prefs_click_button(app, ('Delete',), frame)
        atspi_wait_label(app, 'Deleted “Prefs E2E”')
        bad_file = exported.with_name('invalid-layout.json')
        bad_data = copy.deepcopy(file_data)
        bad_data['snapshot']['settings']['custom-rows']['value'] = '21'
        bad_file.write_text(json.dumps(bad_data), encoding='utf-8')
        prefs_click_button(app, ('Import…',), frame)
        atspi_choose_snapshot_file('Import layout snapshot', 'Open', bad_file)
        atspi_wait_label(app, 'This file is not a valid or compatible AppGrid Fit layout.')
        check('prefs rejects an out-of-range snapshot file', snapshot_store() == [])
        gs_set('custom-rows', 4)
        gs_set('preset-width-percent', 95)
        prefs_click_button(app, ('Import…',), frame)
        atspi_choose_snapshot_file('Import layout snapshot', 'Open', exported)
        atspi_wait_label(app, 'Imported “Prefs E2E”', timeout=15)
        imported = snapshot_store()
        check('prefs import keeps layout data and assigns a fresh id',
            len(imported) == 1 and imported[0]['id'] != store[0]['id'] and
            dict(imported[0], id=store[0]['id']) == store[0])
        check('prefs import waits for restore before applying settings',
            gs_get('custom-rows') == '4' and gs_get('preset-width-percent') == '95')

        for key, value in (
            ('use-presets', True), ('preset-level', 0),
            ('consolidate-pages', True), ('custom-icon-size', 96),
            ('custom-rows', 5), ('custom-columns', 7),
            ('custom-row-spacing', 24), ('custom-column-spacing', 30),
            ('folder-rows', 4), ('folder-columns', 5),
            ('folder-row-spacing', 20), ('folder-column-spacing', 22),
            ('folder-title-size', 34), ('folder-edge-padding-auto', False),
            ('folder-edge-padding', 48), ('show-app-names', True),
        ):
            gs_set(key, value)
        mutated_folder_apps = ['appgrid-test-10.desktop']
        gs_set_at(FOLDER_SCHEMA, 'apps', str(mutated_folder_apps))
        time.sleep(0.8)
        mutated_settings = read_snapshot_settings()
        check('prefs UI mutation changes the stored layout',
            mutated_settings != saved_settings, mutated_settings)

        prefs_click_button(app, ('Restore',), frame)
        dialog = atspi_wait_dialog(app)
        check('prefs UI restore asks for confirmation',
            dialog is not None, atspi_status_texts(app))
        atspi_click(prefs_button(dialog, ('Cancel',)), frame)
        atspi_wait_dialog_closed(app)
        time.sleep(0.5)
        check('prefs UI cancel keeps the mutated layout',
            read_snapshot_settings() == mutated_settings,
            read_snapshot_settings())
        check('prefs UI cancel keeps the folder contents',
            parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps')) ==
            mutated_folder_apps, gs_get_at(FOLDER_SCHEMA, 'apps'))

        prefs_click_button(app, ('Restore',), frame)
        dialog = atspi_wait_dialog(app)
        atspi_click(prefs_button(dialog, ('Restore',)), frame)
        atspi_wait_dialog_closed(app)
        status = atspi_wait_label(app, 'Restored “Prefs E2E”')
        check('prefs UI confirmation restores every setting',
            read_snapshot_settings() == saved_settings,
            read_snapshot_settings())
        check('prefs UI confirmation restores folder contents',
            parse_strv(gs_get_at(FOLDER_SCHEMA, 'apps')) ==
            saved_folder_apps, gs_get_at(FOLDER_SCHEMA, 'apps'))
        check('prefs UI confirmation reports success',
            atspi_name(status) == 'Restored “Prefs E2E”',
            atspi_status_texts(app))

        prefs_click_button(app, ('Delete',), frame)
        status = atspi_wait_label(app, 'Deleted “Prefs E2E”')
        check('prefs UI delete removes the saved layout',
            snapshot_store() == [], snapshot_store())
        check('prefs UI delete reports the deletion',
            atspi_name(status) == 'Deleted “Prefs E2E”',
            atspi_status_texts(app))
        restore_button = prefs_button(app, ('Restore',))
        delete_button = prefs_button(app, ('Delete',))
        check('prefs UI delete disables snapshot actions',
            not atspi_sensitive(restore_button) and not atspi_sensitive(delete_button),
            {'restore': atspi_sensitive(restore_button),
                'delete': atspi_sensitive(delete_button)})

        seeds = []
        for index in range(20):
            seed = copy.deepcopy(store[0])
            seed['id'] = f'prefs-e2e-{index}'
            seed['name'] = f'Seed {index}'
            seed['created'] = f'2026-01-01T00:00:{index:02d}.000Z'
            seeds.append(seed)
        write_snapshot_store(seeds)
        status = atspi_wait_label(app, 'Saved layouts: 20', timeout=10)
        check('prefs UI shows the seeded snapshot limit',
            atspi_name(status) == 'Saved layouts: 20',
            atspi_status_texts(app))
        prefs_click_button(app, ('Save', 'Save current layout'), frame)
        status = atspi_wait_label(
            app, 'Limit reached (20); delete a snapshot first',
            timeout=10)
        check('prefs UI refuses to save beyond the limit',
            atspi_name(status) ==
            'Limit reached (20); delete a snapshot first' and
            len(snapshot_store()) == 20,
            {'status': atspi_name(status),
                'count': len(snapshot_store())})
    finally:
        try:
            atspi_invoke(frame, 'window.close')
        except Exception:
            pass
        gs_set('prefs-language', 'system')
        gs_set('layout-snapshots', '')


def check_theme_layout(css_row, css_column, css_max_row, css_max_column):
    properties = eval_js(f'''
const g = Main.overview._overview._controls.appDisplay._grid;
const n = g.get_theme_node();
JSON.stringify({{
    rowSpacing: n.get_length('row-spacing'),
    columnSpacing: n.get_length('column-spacing'),
    maxRowSpacing: n.lookup_length('max-row-spacing', false),
    maxColumnSpacing: n.lookup_length('max-column-spacing', false),
}});
''')
    check('theme row spacing', properties['rowSpacing'] == css_row,
        properties)
    check('theme column spacing', properties['columnSpacing'] == css_column,
        properties)
    check('theme max row spacing',
        properties['maxRowSpacing'] == [True, css_max_row], properties)
    check('theme max column spacing',
        properties['maxColumnSpacing'] == [True, css_max_column], properties)


def rect_contains(outer, inner, padding=8):
    return (inner['x'] >= outer['x'] - padding and
        inner['y'] >= outer['y'] - padding and
        inner['x'] + inner['width'] <=
            outer['x'] + outer['width'] + padding and
        inner['y'] + inner['height'] <=
            outer['y'] + outer['height'] + padding)


def ordered_axis(items, axis):
    values = [item[axis] for item in items]
    return values == sorted(values)


def check_overview_geometry(layout):
    grid = layout.get('grid') or {}
    indicator = layout.get('pageIndicatorRect')
    dash_rect = layout.get('dashRect')
    dash_items = layout.get('dashItems') or []
    dash_visible = layout.get('dashVisible')

    check('dash visibility reported', isinstance(dash_visible, bool),
        dash_visible)
    check('current page item count',
        layout.get('itemCount') == len(layout.get('items') or []),
        layout.get('itemCount'))

    if grid and isinstance(indicator, dict):
        center = indicator['x'] + indicator['width'] / 2
        grid_center = grid['x'] + grid['width'] / 2
        grid_bottom = grid['y'] + grid['height']
        check('page indicator centered under grid',
            abs(center - grid_center) <= 4,
            {'indicator': indicator, 'grid': grid})
        check('page indicator below grid',
            grid_bottom - 2 <= indicator['y'] <= grid_bottom + 32,
            {'indicator': indicator, 'gridBottom': grid_bottom})

    if not dash_visible or not dash_rect:
        return

    check('dock items measured', bool(dash_items), dash_rect)
    check('dock items inside dock',
        all(rect_contains(dash_rect, item) for item in dash_items),
        {'dashRect': dash_rect, 'items': dash_items})

    if dash_rect['height'] > dash_rect['width']:
        check('vertical dock anchored left', dash_rect['x'] <= 8, dash_rect)
        check('vertical dock spans grid',
            dash_rect['y'] <= 64 and
            dash_rect['height'] >= (grid.get('height') or 0), dash_rect)
        check('vertical dock items ordered',
            ordered_axis(dash_items, 'y'), dash_items)
    else:
        grid_bottom = grid['y'] + grid['height']
        check('horizontal dash below grid',
            dash_rect['y'] >= grid_bottom - 8, dash_rect)
        check('horizontal dash items ordered',
            ordered_axis(dash_items, 'x'), dash_items)


def check_localization():
    metadata = json.loads((EXTENSION_DIR / 'metadata.json').read_text())
    domain = metadata.get('gettext-domain')
    check('gettext domain declared', domain == UUID,
        {'expected': UUID, 'actual': domain})
    if not domain:
        return
    localedir = EXTENSION_DIR / 'locale'
    catalog = localedir / 'zh_CN/LC_MESSAGES' / f'{domain}.mo'
    check('Chinese catalog packaged', catalog.is_file(), str(catalog))
    if not catalog.is_file():
        return
    try:
        translation = gettext.translation(
            domain, localedir=str(localedir), languages=['zh_CN'])
    except Exception as error:
        check('Chinese catalog loads', False, str(error))
        return
    check('Chinese UI translation',
        translation.gettext('Folder dialog') == '文件夹弹窗',
        translation.gettext('Folder dialog'))
    check('Chinese placeholders preserved',
        translation.gettext('Fit {rows}×{columns}') ==
        '适配 {rows}×{columns}',
        translation.gettext('Fit {rows}×{columns}'))
    try:
        swedish = gettext.translation(
            domain, localedir=str(localedir), languages=['sv'])
    except Exception as error:
        check('Swedish catalog loads', False, str(error))
        return
    check('Swedish UI translation',
        swedish.gettext('Folder dialog') == 'Mappdialog',
        swedish.gettext('Folder dialog'))
    check('Swedish placeholders preserved',
        swedish.gettext('Fit {rows}×{columns}') ==
        'Anpassa till {rows}×{columns}',
        swedish.gettext('Fit {rows}×{columns}'))


def main():
    EVAL_SCRIPT.write_text(
        '#!/bin/bash\n'
        f'export DBUS_SESSION_BUS_ADDRESS={shlex.quote(BUS_ADDRESS)}\n'
        'exec gdbus call --session --dest org.gnome.Shell '
        '--object-path /org/gnome/Shell --method org.gnome.Shell.Eval '
        f'"$(cat {EVAL_EXPR})"\n',
        encoding='utf-8')
    EVAL_SCRIPT.chmod(0o755)

    try:
        eval_js('1 + 1')
    except Exception as error:
        print(f'Shell Eval is unavailable: {error}')
        print('Enable Looking Glass unsafe mode before running the probe')
        return 2

    if not extension_active():
        print('Extension is not ACTIVE; enable it before running the probe')
        return 2

    settings_backup = output([
        'dconf', 'dump', '/org/gnome/shell/extensions/appgrid-size/',
    ])
    picker_backup = output([
        'gsettings', 'get', 'org.gnome.shell', 'app-picker-layout',
    ])
    live_picker = None
    theme_loaded = False

    try:
        check('Shell Eval', eval_js('1 + 1') == 2)
        check('extension active', extension_active(), extension_info())
        check_localization()

        open_apps()
        eval_js('Main.overview._overview._controls.appDisplay._savePages()')
        live_picker = output([
            'gsettings', 'get', 'org.gnome.shell', 'app-picker-layout',
        ])
        layout = wait_for_settled_layout()
        diagnostics = layout.get('diagnostics') or {}
        live = live_properties()
        check('settled snapshot', layout.get('settled') is True, layout)
        check(f'{LAYOUT_MODE} layout detected',
            diagnostics.get('mode') == LAYOUT_MODE, diagnostics)
        if LAYOUT_MODE == 'adaptive':
            check('Ubuntu grid API',
                diagnostics.get('hasSetGridModes') is False and
                diagnostics.get('hasAdaptToSize') is True, diagnostics)
            check('adaptive grid modes absent',
                live.get('gridModes') is None, live)
        else:
            check('upstream grid API',
                diagnostics.get('hasSetGridModes') is True and
                diagnostics.get('hasGridModes') is True, diagnostics)
            check('upstream grid mode pinned',
                isinstance(live.get('gridModes'), list) and
                len(live['gridModes']) == 1, live)
        check('page indicator measured',
            isinstance(layout.get('pageIndicatorRect'), dict) and
            layout['pageIndicatorRect']['width'] > 0,
            layout.get('pageIndicatorRect'))
        check_overview_geometry(layout)

        for level, preset in enumerate(PRESETS):
            gs_set('use-presets', True)
            gs_set('preset-level', level)
            wait_for(lambda: (
                ((layout := snapshot()).get('config') or {}).get(
                    'iconSize') == preset['iconSize'] and
                (layout.get('diagnostics') or {}).get(
                    'fixedIconSize') == preset['iconSize'] and
                (layout.get('diagnostics') or {}).get(
                    'rowSpacing') == preset['gap'] and
                (layout.get('diagnostics') or {}).get(
                    'columnSpacing') == preset['gap']),
                f'preset {level} layout')
            layout = snapshot()
            diagnostics = layout.get('diagnostics') or {}
            cap = diagnostics.get('rows', 0) * diagnostics.get('columns', 0)
            check(f'preset {level} icon',
                diagnostics.get('fixedIconSize') == preset['iconSize'],
                diagnostics)
            check(f'preset {level} gap',
                diagnostics.get('rowSpacing') == preset['gap'] and
                diagnostics.get('columnSpacing') == preset['gap'],
                diagnostics)
            check(f'preset {level} fixed dimensions',
                diagnostics.get('hasFixedRows') is
                    (LAYOUT_MODE == 'adaptive') and
                diagnostics.get('hasFixedColumns') is
                    (LAYOUT_MODE == 'adaptive'),
                diagnostics)
            check(f'preset {level} capacity',
                cap >= 4 and max(layout.get('pageItemCounts') or [0]) <= cap,
                layout.get('pageItemCounts'))

        columns = layout['config']['columns']
        gs_set('preset-width-percent', 50)
        narrow = wait_for(lambda: (current if
            (current := snapshot()).get('config', {}).get('columns', columns) < columns
            else None), 'narrow preset width')
        gs_set('preset-width-percent', 100)
        wide = wait_for(lambda: (current if
            (current := snapshot()).get('config', {}).get('columns', columns) > columns
            else None), 'wide preset width')
        check('preset width changes actual columns without changing rows',
            narrow['diagnostics']['columns'] < wide['diagnostics']['columns'] and
            narrow['diagnostics']['rows'] == wide['diagnostics']['rows'],
            [narrow['diagnostics'], wide['diagnostics']])
        gs_set('preset-width-percent', 80)

        gs_set('use-presets', False)
        gs_set('custom-icon-size', 64)
        gs_set('custom-rows', 3)
        gs_set('custom-columns', 5)
        gs_set('custom-row-spacing', 8)
        gs_set('custom-column-spacing', 16)
        wait_for_config(64, 3, 5)
        layout = snapshot()
        diagnostics = layout.get('diagnostics') or {}
        check('custom icon size', diagnostics.get('fixedIconSize') == 64,
            diagnostics)
        check('custom dimensions', diagnostics.get('rows') == 3 and
            diagnostics.get('columns') == 5, diagnostics)
        check('custom gaps', diagnostics.get('rowSpacing') == 8 and
            diagnostics.get('columnSpacing') == 16, diagnostics)

        original_pages = live_pages()
        gs_set('custom-rows', 2)
        gs_set('custom-columns', 3)
        wait_for_config(64, 2, 3)
        reflowed_pages = live_pages()
        check('reflow keeps page order',
            flattened(reflowed_pages) == flattened(original_pages),
            {'before': original_pages, 'after': reflowed_pages})
        check('reflow respects capacity',
            max((len(page) for page in reflowed_pages), default=0) <= 6,
            reflowed_pages)

        gs_set('custom-rows', 3)
        gs_set('custom-columns', 5)
        wait_for_config(64, 3, 5)
        check('growing capacity keeps page order',
            flattened(live_pages()) == flattened(original_pages),
            live_pages())

        set_extension_enabled(False)
        time.sleep(1.5)
        disabled = live_properties()
        check('disable restores icon size',
            disabled['fixedIconSize'] == -1, disabled)
        if LAYOUT_MODE == 'adaptive':
            check('disable removes fixed dimensions',
                disabled['hasFixedRows'] is False and
                disabled['hasFixedColumns'] is False, disabled)
        else:
            check('disable restores grid modes',
                isinstance(disabled.get('gridModes'), list) and
                len(disabled['gridModes']) > 1 and
                disabled['hasFixedRows'] is False, disabled)
        check('disable restores alignment',
            disabled['pageValign'] == 0 and disabled['pageHalign'] == 0,
            disabled)
        check('disable restores native spacing',
            disabled['rowSpacing'] > 0 and disabled['columnSpacing'] > 0,
            disabled)
        check('disable restores native dimensions',
            disabled['rows'] >= 2 and disabled['columns'] >= 2, disabled)

        set_extension_enabled(True)
        wait_for_config(64, 3, 5)
        check_enabled_layout()

        Path('/tmp/appgrid-theme.css').write_text(
            '.icon-grid {\n'
            '  row-spacing: 50px;\n'
            '  column-spacing: 60px;\n'
            '  max-row-spacing: 70px;\n'
            '  max-column-spacing: 80px;\n'
            '}\n', encoding='utf-8')
        eval_js('''
const g = Main.overview._overview._controls.appDisplay._grid;
const theme = g.get_theme_node().get_theme();
const file = Gio.File.new_for_path('/tmp/appgrid-theme.css');
global.__appgridThemeFile = file;
theme.load_stylesheet(file);
''')
        theme_loaded = True
        time.sleep(2)
        check_theme_layout(50, 60, 70, 80)
        themed = live_properties()
        check('theme does not override gaps',
            themed['rowSpacing'] == 8 and themed['columnSpacing'] == 16,
            themed)

        set_extension_enabled(False)
        time.sleep(1.5)
        disabled = live_properties()
        check('themed disable keeps native icon size',
            disabled['fixedIconSize'] == -1 and
            disabled['effectiveIconSize'] > 0, disabled)
        if LAYOUT_MODE == 'adaptive':
            check('themed disable restores adaptive spacing',
                abs(disabled['rowSpacing'] -
                    disabled['effectiveIconSize'] * 0.5) <= 0.5 and
                abs(disabled['columnSpacing'] -
                    disabled['effectiveIconSize'] * 0.5) <= 0.5, disabled)
        else:
            check('themed disable restores CSS spacing',
                disabled['rowSpacing'] == 50 and
                disabled['columnSpacing'] == 60, disabled)
        check('themed disable restores CSS limits',
            disabled['maxRowSpacing'] == 70 and
            disabled['maxColumnSpacing'] == 80, disabled)

        set_extension_enabled(True)
        wait_for_config(64, 3, 5)
        check_enabled_layout()
        eval_js('''
const g = Main.overview._overview._controls.appDisplay._grid;
const theme = g.get_theme_node().get_theme();
theme.unload_stylesheet(global.__appgridThemeFile);
delete global.__appgridThemeFile;
''')
        theme_loaded = False
        time.sleep(2)
        default_limits = eval_js('''
const g = Main.overview._overview._controls.appDisplay._grid;
const n = g.get_theme_node();
JSON.stringify({
    maxRowSpacing: n.lookup_length('max-row-spacing', false),
    maxColumnSpacing: n.lookup_length('max-column-spacing', false),
});
''')
        set_extension_enabled(False)
        time.sleep(1.5)
        disabled = live_properties()
        expected_max_row = (default_limits['maxRowSpacing'][1]
            if default_limits['maxRowSpacing'][0] else -1)
        expected_max_column = (default_limits['maxColumnSpacing'][1]
            if default_limits['maxColumnSpacing'][0] else -1)
        check('default theme limits restored',
            disabled['maxRowSpacing'] == expected_max_row and
            disabled['maxColumnSpacing'] == expected_max_column, disabled)
        set_extension_enabled(True)
        wait_for_config(64, 3, 5)
        check_enabled_layout()

        before_consolidation = live_pages()
        gs_set('consolidate-pages', True)
        gs_set('custom-rows', 2)
        gs_set('custom-columns', 3)
        wait_for_config(64, 2, 3)
        consolidated = live_pages()
        check('consolidation preserves item order',
            flattened(consolidated) == flattened(before_consolidation),
            {'before': before_consolidation, 'after': consolidated})
        check('consolidation fills pages',
            all(len(page) == 6 for page in consolidated[:-1]) and
            len(consolidated[-1]) <= 6,
            consolidated)

        gs_set('consolidate-pages', False)
        time.sleep(1)
        output(['gsettings', 'set', 'org.gnome.shell',
            'app-picker-layout', live_picker])
        if LAYOUT_MODE == 'adaptive':
            restored = wait_for(
                lambda: (pages := live_pages()) and
                    flattened(pages) == flattened(before_consolidation) and
                    pages,
                'saved layout restoration')
            check('saved layout restoration preserves item order',
                flattened(restored) == flattened(before_consolidation),
                {'before': before_consolidation, 'after': restored})
        else:
            # Upstream Shell applies an externally changed picker layout on
            # the next display cycle; verify the stored value without relying
            # on a live PageManager reload.
            restored_picker = output([
                'gsettings', 'get', 'org.gnome.shell', 'app-picker-layout',
            ])
            check('saved layout setting restored',
                restored_picker == live_picker,
                {'expected': live_picker, 'actual': restored_picker})

        if TEST_FOLDER:
            folder_backup = folder_settings_backup()
            try:
                create_test_folder(folder_backup)
                open_apps()
                wait_for(lambda: folder_state().get('found'),
                    'probe folder icon')
                close_test_folder()
                gs_set('use-presets', False)
                gs_set('custom-rows', 2)
                gs_set('custom-columns', 3)
                gs_set('custom-icon-size', 32)
                wait_for_config(32, 2, 3)
                check_folder_icon_sizes()
                check_paged_folder_fit()
                check_folder_edge_padding()
                check_layout_snapshots()
                check_grid_sort()
                check_prefs_ui()
            finally:
                close_test_folder()
                restore_test_folder(folder_backup)
    finally:
        if theme_loaded:
            try:
                eval_js('''
const g = Main.overview._overview._controls.appDisplay._grid;
const theme = g.get_theme_node().get_theme();
if (global.__appgridThemeFile)
    theme.unload_stylesheet(global.__appgridThemeFile);
delete global.__appgridThemeFile;
''')
            except Exception:
                pass
        try:
            gs_set('consolidate-pages', False)
        except Exception:
            pass
        if live_picker is not None:
            try:
                output(['gsettings', 'set', 'org.gnome.shell',
                    'app-picker-layout', live_picker])
            except Exception:
                pass
        else:
            try:
                output(['gsettings', 'set', 'org.gnome.shell',
                    'app-picker-layout', picker_backup])
            except Exception:
                pass
        try:
            output(['dconf', 'reset', '-f',
                '/org/gnome/shell/extensions/appgrid-size/'])
            if settings_backup:
                run(['dconf', 'load',
                    '/org/gnome/shell/extensions/appgrid-size/'],
                    input=settings_backup)
        except Exception:
            pass
        try:
            set_extension_enabled(True)
        except Exception:
            pass
        close_apps()

    if failures:
        print(f'\n{len(failures)} check(s) failed')
        return 1
    print('\nAll compatibility checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
