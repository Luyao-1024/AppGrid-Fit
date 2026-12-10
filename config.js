export const TILE_PADDING = 24
export const UNCONSTRAINED_SPACING = -1
export const MIN_GRID_DIMENSION = 2
export const PRESET_WIDTH_KEY = 'preset-width-percent'
export const PRESET_WIDTH_DEFAULT = 80
export const PRESET_WIDTH_MIN = 50
export const PRESET_WIDTH_MAX = 100
export const PREVIEW_LAYOUT_KEY = 'runtime-preview-layout'
export const CONSOLIDATE_PAGES_KEY = 'consolidate-pages'
export const SORT_ORDER_KEY = 'app-grid-sort-order'
export const FOLDER_POSITION_KEY = 'app-grid-folder-position'
export const NON_LATIN_POSITION_KEY = 'app-grid-non-latin-position'
export const SORT_FOLDER_APPS_KEY = 'sort-folder-apps'
export const DEFAULT_PAGE_CAPACITY = 24
export const FALLBACK_PREVIEW_TILE_OVERHEAD = 53

export const SETTINGS_KEYS = [
    'use-presets', 'preset-level', PRESET_WIDTH_KEY, CONSOLIDATE_PAGES_KEY,
    'custom-icon-size', 'custom-rows', 'custom-columns',
    'custom-row-spacing', 'custom-column-spacing',
    'folder-rows', 'folder-columns',
    'folder-row-spacing', 'folder-column-spacing',
    'folder-title-size', 'folder-edge-padding-auto',
    'folder-edge-padding', 'show-app-names',
]

export const SNAPSHOT_SETTINGS_KEYS = [
    ...SETTINGS_KEYS, SORT_ORDER_KEY, FOLDER_POSITION_KEY, SORT_FOLDER_APPS_KEY,
    NON_LATIN_POSITION_KEY,
]

export function shouldConsolidateAppPages(settings) {
    return settings.get_string(SORT_ORDER_KEY) !== 'manual' ||
        settings.get_boolean(CONSOLIDATE_PAGES_KEY)
}

export const FOLDER_MIN_DIMENSION = 2
export const FOLDER_MAX_DIMENSION = 6
export const FOLDER_MAX_SPACING = 64
export const FOLDER_MAX_TITLE_SIZE = 48
export const FOLDER_DIALOG_PAGE_PADDING = 24
export const FOLDER_EDGE_PADDING_MAX = 96
export const FOLDER_EDGE_PADDING_AUTO_MIN = 12
export const FOLDER_EDGE_PADDING_AUTO_MAX = 24

export const PRESETS = [
    {iconSize: 96, rows: 4, columns: 6, gap: 24},
    {iconSize: 64, rows: 6, columns: 9, gap: 18},
    {iconSize: 48, rows: 8, columns: 12, gap: 14},
    {iconSize: 32, rows: 12, columns: 16, gap: 10},
]

export function computeGridFit({
    width,
    height,
    iconSize,
    tileSize = null,
    rowGap,
    columnGap,
    widthRatio = 1,
}) {
    const cellSize = Number.isFinite(tileSize) && tileSize > 0
        ? Math.max(iconSize, tileSize)
        : iconSize + TILE_PADDING
    const effectiveWidth = Math.round(Math.max(0, width) * widthRatio)
    return {
        rows: Math.max(MIN_GRID_DIMENSION,
            Math.floor((Math.max(0, height) + rowGap) / (cellSize + rowGap))),
        columns: Math.max(MIN_GRID_DIMENSION,
            Math.floor((effectiveWidth + columnGap) / (cellSize + columnGap))),
        cellSize,
        effectiveWidth,
    }
}

export function computeGridPixelSize(rows, columns, cellSize, rowGap, columnGap) {
    return {
        width: columns * cellSize + Math.max(0, columns - 1) * columnGap,
        height: rows * cellSize + Math.max(0, rows - 1) * rowGap,
    }
}

export function readFolderConfig(settings) {
    return {
        rows: settings.get_int('folder-rows'),
        columns: settings.get_int('folder-columns'),
        rowSpacing: settings.get_int('folder-row-spacing'),
        columnSpacing: settings.get_int('folder-column-spacing'),
        titleSize: settings.get_int('folder-title-size'),
        edgePaddingAuto: settings.get_boolean('folder-edge-padding-auto'),
        edgePadding: settings.get_int('folder-edge-padding'),
        showNames: settings.get_boolean('show-app-names'),
    }
}

export function autoFolderEdgePadding(iconSize) {
    const size = Number.isFinite(Number(iconSize))
        ? Math.max(0, Number(iconSize)) : 0
    return Math.max(FOLDER_EDGE_PADDING_AUTO_MIN,
        Math.min(FOLDER_EDGE_PADDING_AUTO_MAX, Math.round(size / 4)))
}

export function resolveFolderEdgePadding(iconSize, auto, padding) {
    if (auto)
        return autoFolderEdgePadding(iconSize)
    const value = Number.isFinite(Number(padding)) ? Number(padding) : 0
    return Math.max(0, Math.min(FOLDER_EDGE_PADDING_MAX, Math.round(value)))
}

export function computePreviewTileSize(iconSize, measuredTileSize = null) {
    const safeIconSize = Math.max(0, iconSize)
    if (Number.isFinite(measuredTileSize) && measuredTileSize > 0)
        return Math.max(safeIconSize, measuredTileSize)
    return safeIconSize + FALLBACK_PREVIEW_TILE_OVERHEAD
}

export function computePreviewColorIndex(key, colorCount, variation = 0) {
    if (!Number.isInteger(colorCount) || colorCount < 1)
        return 0
    const value = `${String(key ?? '')}:${variation}`
    let hash = 2166136261
    for (let index = 0; index < value.length; index++) {
        hash ^= value.charCodeAt(index)
        hash = Math.imul(hash, 16777619)
    }
    hash ^= hash >>> 16
    return (hash >>> 0) % colorCount
}

export function splitPageItemCounts(pageItemCounts,
    capacity = DEFAULT_PAGE_CAPACITY) {
    if (!Array.isArray(pageItemCounts) ||
        !Number.isInteger(capacity) || capacity < 1 ||
        pageItemCounts.some(count => !Number.isInteger(count) || count < 0))
        return []

    const result = []
    for (const count of pageItemCounts) {
        let remaining = count
        while (remaining > capacity) {
            result.push(capacity)
            remaining -= capacity
        }
        if (remaining > 0)
            result.push(remaining)
    }
    return result.length ? result : [0]
}

export function splitPageItems(pages, capacity = DEFAULT_PAGE_CAPACITY) {
    if (!Array.isArray(pages) || pages.some(page => !Array.isArray(page)) ||
        !Number.isInteger(capacity) || capacity < 1)
        return []

    const result = []
    for (const page of pages) {
        for (let start = 0; start < page.length; start += capacity)
            result.push(page.slice(start, start + capacity))
    }
    return result.length ? result : [[]]
}

export function resolvePreviewPages(pages, consolidate,
    capacity = DEFAULT_PAGE_CAPACITY) {
    if (!Array.isArray(pages) || pages.some(page => !Array.isArray(page)))
        return []
    if (consolidate)
        return pages.length ? pages : [[]]
    return splitPageItems(pages, capacity)
}

export function decodePreviewLayout(value) {
    try {
        const layout = JSON.parse(value)
        const values = [
            layout?.monitor?.width,
            layout?.monitor?.height,
            layout?.grid?.x,
            layout?.grid?.y,
            layout?.grid?.width,
            layout?.grid?.height,
            layout?.grid?.paddingTop,
            layout?.grid?.paddingRight,
            layout?.grid?.paddingBottom,
            layout?.grid?.paddingLeft,
            layout?.itemCount,
        ]
        if (![1, 2].includes(layout?.version) ||
            values.some(v => !Number.isFinite(v)) ||
            layout.monitor.width <= 0 || layout.monitor.height <= 0 ||
            layout.grid.width <= 0 || layout.grid.height <= 0 ||
            layout.itemCount < 0)
            return null
        if (layout.version === 2) {
            const validRect = rect => rect === null || rect === undefined ||
                ['x', 'y', 'width', 'height'].every(key =>
                    Number.isFinite(rect?.[key])) &&
                rect.width >= 0 && rect.height >= 0
            const rectLists = [layout.items, layout.workspaceRects, layout.dashItems]
            const hasInvalidRectList = rectLists.some(list => {
                if (list === undefined)
                    return false
                return !Array.isArray(list) ||
                    list.some(item => !validRect(item?.tile ?? item))
            })
            if (!validRect(layout.searchRect) || !validRect(layout.dashRect) ||
                !validRect(layout.panelRect) ||
                !validRect(layout.pageIndicatorRect) ||
                hasInvalidRectList ||
                layout.items?.some(item => !validRect(item.icon)) ||
                (layout.dashVisible !== undefined &&
                    typeof layout.dashVisible !== 'boolean') ||
                layout.config?.tileSize !== undefined &&
                    (!Number.isFinite(layout.config.tileSize) ||
                        layout.config.tileSize <= 0) ||
                layout.config?.consolidate !== undefined &&
                    typeof layout.config.consolidate !== 'boolean' ||
                layout.pageItemCounts !== undefined &&
                    (!Array.isArray(layout.pageItemCounts) ||
                        layout.pageItemCounts.some(count =>
                            !Number.isInteger(count) || count < 0)) ||
                layout.pageCount !== undefined &&
                    (!Number.isInteger(layout.pageCount) || layout.pageCount < 1) ||
                layout.currentPage !== undefined &&
                    (!Number.isInteger(layout.currentPage) ||
                        layout.currentPage < 0 ||
                        layout.currentPage >= (layout.pageCount ?? 1)))
                return null
        }
        return layout
    } catch (_error) {
        return null
    }
}
