"""Menú modal temático de Blender para Shift+A (Añadir geometría · BlendSketch).

Reemplaza la apertura dependiente de `ui_searchbox` de Blender 5.2 en `Shift+A`
para evitar el robo de foco por hover cuando el popup se recorta en ventanas
compactas con escalas de interfaz altas (ej. 1160 × 610 a escala 1.5), sin
modificar `viewport_overlay.py`, `materials.py`, `rust_core/` ni las etiquetas,
orden o atajos de las 13 herramientas de dibujo.
"""

from __future__ import annotations

import math
import unicodedata

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader


_ACTIVE_DRAW_HANDLERS: list = []

_FALLBACK_KEY_CHARS = {
    "SPACE": " ",
    "ZERO": "0",
    "ONE": "1",
    "TWO": "2",
    "THREE": "3",
    "FOUR": "4",
    "FIVE": "5",
    "SIX": "6",
    "SEVEN": "7",
    "EIGHT": "8",
    "NINE": "9",
    "NUMPAD_0": "0",
    "NUMPAD_1": "1",
    "NUMPAD_2": "2",
    "NUMPAD_3": "3",
    "NUMPAD_4": "4",
    "NUMPAD_5": "5",
    "NUMPAD_6": "6",
    "NUMPAD_7": "7",
    "NUMPAD_8": "8",
    "NUMPAD_9": "9",
}


def cleanup_add_menu_handlers():
    """Elimina cualquier draw handler activo del menú Shift+A (seguro en unregister)."""
    while _ACTIVE_DRAW_HANDLERS:
        handle = _ACTIVE_DRAW_HANDLERS.pop()
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")
        except Exception:
            pass


def normalize_search_text(text: str) -> str:
    """Normaliza mayúsculas, tildes y espacios repetidos para búsqueda ES/EN."""
    decomposed = unicodedata.normalize("NFKD", (text or "").casefold())
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.split())


def split_draw_aliases(label: str) -> tuple[str, str, tuple[str, ...]]:
    """Separa una etiqueta bilingüe `ES · EN` en partes visibles y alias normalizados."""
    parts = [p.strip() for p in label.split(" · ", 1)]
    es_part = parts[0]
    en_part = parts[1] if len(parts) > 1 else ""
    aliases: list[str] = []
    for side in (es_part, en_part):
        if not side:
            continue
        for seg in side.split("/"):
            norm = normalize_search_text(seg)
            if norm and norm not in aliases:
                aliases.append(norm)
            if "(" in seg:
                base = normalize_search_text(seg.split("(", 1)[0])
                if base and base not in aliases:
                    aliases.append(base)
    return es_part, en_part, tuple(aliases)


def _is_subsequence(needle: str, haystack: str) -> bool:
    it = iter(haystack)
    return all(ch in it for ch in needle)


def filter_draw_entries(query: str, sections) -> list[dict]:
    """Filtra y ordena de forma determinista las herramientas únicas de dibujo.

    Nunca duplica entradas desde `_RECENT_DRAWINGS`. La prioridad es:
    0) alias exacto (`arco`, `arc`, `plano`, `circulo`, `circle`, `polygon`)
    1) prefijo de alias (`rect` -> `Plano / Rectángulo` antes que `Rectángulo rotado`)
    2) prefijo de cualquier palabra de alias (`rotado`, `center`, `cinta`)
    3) subcadena contigua en la etiqueta normalizada
    4) coincidencia de todos los tokens separados por espacio (`arco 3`, `arco centro`)
    5) coincidencia en clave interna (`arc_3pt`, `3pt`)
    6) subsecuencia difusa (solo si no hubo coincidencias exactas en 0..5)
    """
    qn = normalize_search_text(query)
    catalog: list[dict] = []
    order_idx = 0
    for heading, entries in sections:
        for key, label, icon in entries:
            es_part, en_part, aliases = split_draw_aliases(label)
            if key == "circle":
                aliases += ("polygon", "poligono")
            elif key == "circle_2pt":
                aliases += ("diametro", "diameter", "2pt", "circulo dos puntos")
            catalog.append(
                {
                    "key": key,
                    "label": label,
                    "es": es_part,
                    "en": en_part,
                    "icon": icon,
                    "section": heading,
                    "aliases": aliases,
                    "order": order_idx,
                }
            )
            order_idx += 1

    if not qn:
        return catalog

    tokens = qn.split()
    direct_matches: list[tuple[tuple[int, int, int], dict]] = []
    fuzzy_matches: list[tuple[tuple[int, int, int], dict]] = []

    for item in catalog:
        aliases = item["aliases"]
        full_norm = normalize_search_text(item["label"])
        key_norm = normalize_search_text(item["key"].replace("_", " "))
        idx = item["order"]

        exact_lens = [len(a) for a in aliases if a == qn]
        if exact_lens:
            direct_matches.append(((0, min(exact_lens), idx), item))
            continue

        prefix_lens = [len(a) for a in aliases if a.startswith(qn)]
        if prefix_lens:
            direct_matches.append(((1, min(prefix_lens), idx), item))
            continue

        word_lens = [
            len(w)
            for a in aliases
            for w in a.split()
            if w.startswith(qn)
        ]
        if word_lens:
            direct_matches.append(((2, min(word_lens), idx), item))
            continue

        if qn in full_norm:
            direct_matches.append(((3, len(full_norm), idx), item))
            continue

        if len(tokens) > 1 and all(tok in full_norm or tok in key_norm for tok in tokens):
            direct_matches.append(((4, len(full_norm), idx), item))
            continue

        if qn in key_norm:
            direct_matches.append(((5, len(key_norm), idx), item))
            continue

        compact_q = qn.replace(" ", "")
        if len(compact_q) >= 2 and _is_subsequence(compact_q, full_norm.replace(" ", "")):
            fuzzy_matches.append(((6, len(full_norm), idx), item))

    ranked = direct_matches if direct_matches else fuzzy_matches
    ranked.sort(key=lambda pair: pair[0])
    return [item for _, item in ranked]


def extract_search_char(event) -> str | None:
    """Devuelve el carácter escribible de un evento `PRESS` sin modificadores de comando."""
    if getattr(event, "value", "") != "PRESS":
        return None
    if getattr(event, "ctrl", False) or getattr(event, "alt", False) or getattr(event, "oskey", False):
        return None
    uni = getattr(event, "unicode", "") or ""
    if len(uni) == 1 and uni.isprintable():
        return uni
    etype = getattr(event, "type", "")
    if etype in _FALLBACK_KEY_CHARS:
        return _FALLBACK_KEY_CHARS[etype]
    if len(etype) == 1 and "A" <= etype <= "Z":
        return etype if getattr(event, "shift", False) else etype.lower()
    return None


def compute_safe_region_bounds(area, region, use_overlap: bool) -> tuple[float, float, float, float]:
    """Calcula `(left, right, bottom, top)` seguros en coordenadas locales de `region`."""
    rw = float(getattr(region, "width", 800) or 800)
    rh = float(getattr(region, "height", 600) or 600)
    left = 0.0
    right = rw
    bottom = 0.0
    top = rh
    if not use_overlap or area is None:
        return left, right, bottom, top

    rx = float(getattr(region, "x", 0))
    ry = float(getattr(region, "y", 0))
    for reg in getattr(area, "regions", ()):
        rtype = getattr(reg, "type", "")
        w = float(getattr(reg, "width", 0))
        h = float(getattr(reg, "height", 0))
        if w <= 1.0 or h <= 1.0:
            continue
        if rtype == "TOOLS":
            if float(getattr(reg, "x", 0)) <= rx + rw * 0.5:
                left = max(left, float(getattr(reg, "x", 0)) + w - rx)
            else:
                right = min(right, float(getattr(reg, "x", 0)) - rx)
        elif rtype == "UI":
            if float(getattr(reg, "x", 0)) >= rx + rw * 0.5:
                right = min(right, float(getattr(reg, "x", 0)) - rx)
            else:
                left = max(left, float(getattr(reg, "x", 0)) + w - rx)
        elif rtype in {"HEADER", "TOOL_HEADER", "ASSET_SHELF_HEADER"}:
            reg_y = float(getattr(reg, "y", 0))
            if reg_y >= ry + rh * 0.5:
                top = min(top, reg_y - ry)
            else:
                bottom = max(bottom, reg_y + h - ry)

    if right - left < 180.0:
        left, right = 0.0, rw
    if top - bottom < 120.0:
        bottom, top = 0.0, rh
    return left, right, bottom, top


def _browse_display_label(es_part: str, key: str) -> str:
    if key == "arc":
        return "Arco (2 puntos)"
    return es_part


def compute_add_menu_layout(
    bounds: tuple[float, float, float, float],
    anchor: tuple[float, float],
    ui_scale: float,
    query: str,
    sections,
    recents,
    active_tool_id: str,
) -> dict:
    """Calcula la geometría completa del popup en coordenadas locales de región.

    Devuelve un diccionario puro (`box`, `search_box`, `headers`, `rows`,
    `dividers`, `mode`, `columns`, `ui`, `font_size`, `header_font_size`,
    `hint_font_size`) apto tanto para render GPU como para pruebas sin GPU.
    """
    ui = max(0.75, float(ui_scale or 1.0))
    left, right, bottom, top = bounds
    margin = round(6.0 * ui)
    avail_w = max(180.0, (right - left) - 2.0 * margin)
    avail_h = max(110.0, (top - bottom) - 2.0 * margin)

    pad_x = round(8.0 * ui)
    pad_y = round(6.0 * ui)
    search_h = round(22.0 * ui)
    search_gap = round(5.0 * ui)
    footer_h = round(13.0 * ui)
    header_h = round(14.0 * ui)
    sec_gap = round(5.0 * ui)
    row_h = round(19.0 * ui)

    qn = normalize_search_text(query)
    entry_map = {k: (k, lbl, ic, h) for h, entries in sections for k, lbl, ic in entries}

    headers: list[dict] = []
    rows: list[dict] = []
    dividers: list[tuple[float, float, float, float]] = []

    if qn:
        mode = "SEARCH"
        columns = 1
        matches = filter_draw_entries(query, sections)
        visible_matches = matches[:10]
        box_w = min(round(360.0 * ui), avail_w)

        body_rows = max(1, len(visible_matches))
        fixed_h = 2.0 * pad_y + search_h + search_gap + footer_h
        max_row_h = (avail_h - fixed_h) / body_rows if avail_h > fixed_h + 10.0 else row_h
        eff_row_h = max(round(14.0 * ui), min(row_h, math.floor(max_row_h)))
        box_h = min(avail_h, fixed_h + body_rows * eff_row_h)

        # Anclar cerca del cursor y recortar siempre dentro de los límites seguros
        bx0 = min(max(anchor[0] - box_w * 0.25, left + margin), right - margin - box_w)
        by1 = min(max(anchor[1] + search_h * 0.5 + pad_y, bottom + margin + box_h), top - margin)
        by0 = by1 - box_h
        if by0 < bottom + margin:
            by0 = bottom + margin
            by1 = by0 + box_h

        sx0 = bx0 + pad_x
        sx1 = bx0 + box_w - pad_x
        sy1 = by1 - pad_y
        sy0 = sy1 - search_h

        cursor_y = sy0 - search_gap
        for idx, item in enumerate(visible_matches):
            ry1 = cursor_y
            ry0 = ry1 - eff_row_h
            rows.append(
                {
                    "index": idx,
                    "col": 0,
                    "key": item["key"],
                    "label": item["label"],
                    "section": item["section"],
                    "icon": item["icon"],
                    "is_active_tool": active_tool_id == f"sketch_mode.{item['key']}_tool",
                    "rect": (sx0, ry0, sx1, ry1),
                }
            )
            cursor_y = ry0
    else:
        mode = "BROWSE"
        use_two_cols = avail_w >= round(310.0 * ui)
        columns = 2 if use_two_cols else 1

        sec_by_name = {heading: entries for heading, entries in sections}
        recent_items = [
            (k, entry_map[k][1], entry_map[k][2])
            for k in recents
            if k in entry_map
        ][:3]

        if use_two_cols:
            col_blocks = [
                [
                    ("Dibujo", sec_by_name.get("Dibujo", ())),
                    ("Construcción", sec_by_name.get("Construcción", ())),
                ],
                (
                    ([("Recientes", tuple(recent_items))] if recent_items else [])
                    + [("Curvas", sec_by_name.get("Curvas", ()))]
                ),
            ]
            col_gap = round(10.0 * ui)
            desired_w = round(392.0 * ui)
            box_w = min(desired_w, avail_w)
            col_w = (box_w - 2.0 * pad_x - col_gap) * 0.5
        else:
            col_blocks = [
                (
                    ([("Recientes", tuple(recent_items))] if recent_items else [])
                    + [(h, entries) for h, entries in sections]
                )
            ]
            col_gap = 0.0
            box_w = min(round(270.0 * ui), avail_w)
            col_w = box_w - 2.0 * pad_x

        def _col_units(blocks):
            n_headers = len(blocks)
            n_gaps = max(0, len(blocks) - 1)
            n_rows = sum(len(entries) for _, entries in blocks)
            return n_headers, n_gaps, n_rows

        max_headers = max(_col_units(b)[0] for b in col_blocks)
        max_gaps = max(_col_units(b)[1] for b in col_blocks)
        max_rows = max(_col_units(b)[2] for b in col_blocks)

        fixed_h = (
            2.0 * pad_y
            + search_h
            + search_gap
            + footer_h
            + max_headers * header_h
            + max_gaps * sec_gap
        )
        eff_header_h = header_h
        eff_sec_gap = sec_gap
        eff_row_h = row_h
        if fixed_h + max_rows * eff_row_h > avail_h and max_rows > 0:
            # Compactar suavemente si la región 3D es muy baja (ej. vista dividida)
            eff_header_h = max(round(11.0 * ui), round(header_h * 0.85))
            eff_sec_gap = max(round(3.0 * ui), round(sec_gap * 0.7))
            fixed_h = (
                2.0 * pad_y
                + search_h
                + search_gap
                + footer_h
                + max_headers * eff_header_h
                + max_gaps * eff_sec_gap
            )
            eff_row_h = max(
                round(12.0 * ui),
                min(row_h, math.floor((avail_h - fixed_h) / max_rows)),
            )

        body_h = max(
            len(b) * eff_header_h
            + max(0, len(b) - 1) * eff_sec_gap
            + sum(len(entries) for _, entries in b) * eff_row_h
            for b in col_blocks
        )
        box_h = min(avail_h, 2.0 * pad_y + search_h + search_gap + footer_h + body_h)

        bx0 = min(max(anchor[0] - box_w * 0.22, left + margin), right - margin - box_w)
        by1 = min(max(anchor[1] + search_h * 0.5 + pad_y, bottom + margin + box_h), top - margin)
        by0 = by1 - box_h
        if by0 < bottom + margin:
            by0 = bottom + margin
            by1 = by0 + box_h

        sx0 = bx0 + pad_x
        sx1 = bx0 + box_w - pad_x
        sy1 = by1 - pad_y
        sy0 = sy1 - search_h

        if use_two_cols:
            div_x = bx0 + pad_x + col_w + col_gap * 0.5
            dividers.append((div_x, by0 + pad_y + footer_h, div_x, sy0 - search_gap))

        row_idx = 0
        for col_i, blocks in enumerate(col_blocks):
            cx0 = bx0 + pad_x + col_i * (col_w + col_gap)
            cx1 = cx0 + col_w
            cursor_y = sy0 - search_gap
            for b_i, (heading, entries) in enumerate(blocks):
                if b_i > 0:
                    cursor_y -= eff_sec_gap
                    dividers.append((cx0, cursor_y + eff_sec_gap * 0.5, cx1, cursor_y + eff_sec_gap * 0.5))
                hy1 = cursor_y
                hy0 = hy1 - eff_header_h
                headers.append({"text": heading, "rect": (cx0, hy0, cx1, hy1), "col": col_i})
                cursor_y = hy0
                for key, label, icon in entries:
                    es_part, _, _ = split_draw_aliases(label)
                    disp = _browse_display_label(es_part, key)
                    ry1 = cursor_y
                    ry0 = ry1 - eff_row_h
                    if ry0 >= by0 + footer_h - 1.0:
                        rows.append(
                            {
                                "index": row_idx,
                                "col": col_i,
                                "key": key,
                                "label": disp,
                                "section": heading,
                                "icon": icon,
                                "is_active_tool": active_tool_id == f"sketch_mode.{key}_tool",
                                "rect": (cx0, ry0, cx1, ry1),
                            }
                        )
                        row_idx += 1
                    cursor_y = ry0

    font_size = max(10.0, min(11.5 * ui, eff_row_h * 0.62))
    return {
        "mode": mode,
        "columns": columns,
        "ui": ui,
        "box": (bx0, by0, bx0 + box_w, by1),
        "search_box": (sx0, sy0, sx1, sy1),
        "footer_rect": (bx0 + pad_x, by0 + round(2.0 * ui), bx0 + box_w - pad_x, by0 + footer_h),
        "headers": headers,
        "rows": rows,
        "dividers": dividers,
        "font_size": font_size,
        "header_font_size": max(9.0, font_size * 0.84),
        "hint_font_size": max(8.5, font_size * 0.78),
        "query": query,
    }


def _theme_colors(context) -> dict:
    """Lee los colores del tema activo de Blender con valores seguros de respaldo."""
    bg = (0.11, 0.11, 0.12, 0.97)
    outline = (0.28, 0.28, 0.30, 1.0)
    search_bg = (0.08, 0.08, 0.09, 1.0)
    sel_bg = (0.28, 0.45, 0.70, 0.95)
    active_bg = (0.22, 0.35, 0.56, 0.45)
    text = (0.92, 0.92, 0.94, 1.0)
    text_sel = (1.0, 1.0, 1.0, 1.0)
    muted = (0.62, 0.64, 0.68, 1.0)
    try:
        ui_theme = context.preferences.themes[0].user_interface
        mb = ui_theme.wcol_menu_back
        mi = ui_theme.wcol_menu_item
        ti = ui_theme.wcol_text
        bg = (mb.inner[0], mb.inner[1], mb.inner[2], max(0.95, float(mb.inner[3])))
        outline = (mb.outline[0], mb.outline[1], mb.outline[2], 1.0)
        search_bg = (ti.inner[0], ti.inner[1], ti.inner[2], 1.0)
        sel_bg = (mi.inner_sel[0], mi.inner_sel[1], mi.inner_sel[2], max(0.92, float(mi.inner_sel[3])))
        active_bg = (mi.inner_sel[0], mi.inner_sel[1], mi.inner_sel[2], 0.38)
        text = (mb.text[0], mb.text[1], mb.text[2], 1.0)
        text_sel = (mi.text_sel[0], mi.text_sel[1], mi.text_sel[2], 1.0)
        muted = (
            mb.text[0] * 0.65 + mb.inner[0] * 0.35,
            mb.text[1] * 0.65 + mb.inner[1] * 0.35,
            mb.text[2] * 0.65 + mb.inner[2] * 0.35,
            1.0,
        )
    except Exception:
        pass
    return {
        "bg": bg,
        "outline": outline,
        "search_bg": search_bg,
        "sel_bg": sel_bg,
        "active_bg": active_bg,
        "text": text,
        "text_sel": text_sel,
        "muted": muted,
    }


def _rounded_rect_verts(x0: float, y0: float, x1: float, y1: float, radius: float, segs: int = 4) -> list[tuple[float, float]]:
    r = max(0.0, min(radius, (x1 - x0) * 0.5, (y1 - y0) * 0.5))
    if r <= 0.5:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    corners = (
        (x1 - r, y0 + r, -math.pi * 0.5, 0.0),
        (x1 - r, y1 - r, 0.0, math.pi * 0.5),
        (x0 + r, y1 - r, math.pi * 0.5, math.pi),
        (x0 + r, y0 + r, math.pi, math.pi * 1.5),
    )
    pts: list[tuple[float, float]] = []
    for cx, cy, a0, a1 in corners:
        for i in range(segs + 1):
            a = a0 + (a1 - a0) * (i / segs)
            pts.append((cx + math.cos(a) * r, cy + math.sin(a) * r))
    return pts


def _draw_rounded_fill(shader, x0: float, y0: float, x1: float, y1: float, radius: float, color):
    ring = _rounded_rect_verts(x0, y0, x1, y1, radius)
    cx = (x0 + x1) * 0.5
    cy = (y0 + y1) * 0.5
    verts = [(cx, cy)] + ring + [ring[0]]
    shader.uniform_float("color", color)
    batch_for_shader(shader, "TRI_FAN", {"pos": verts}).draw(shader)


def _draw_rounded_outline(shader, x0: float, y0: float, x1: float, y1: float, radius: float, color):
    ring = _rounded_rect_verts(x0, y0, x1, y1, radius)
    ring.append(ring[0])
    shader.uniform_float("color", color)
    batch_for_shader(shader, "LINE_STRIP", {"pos": ring}).draw(shader)


def _draw_tool_glyph(shader, key: str, cx: float, cy: float, half: float, color):
    """Dibuja un icono vectorial limpio y minimalista para cada herramienta de dibujo."""
    h = half
    lines: list[tuple[float, float]] = []

    def seg(ax, ay, bx, by):
        lines.append((cx + ax * h, cy + ay * h))
        lines.append((cx + bx * h, cy + by * h))

    if key == "line":
        seg(-0.8, -0.7, 0.8, 0.7)
    elif key == "rectangle":
        for a, b in (((-0.8, -0.6), (0.8, -0.6)), ((0.8, -0.6), (0.8, 0.6)),
                     ((0.8, 0.6), (-0.8, 0.6)), ((-0.8, 0.6), (-0.8, -0.6))):
            seg(a[0], a[1], b[0], b[1])
    elif key == "rotated_rectangle":
        pts = [(-0.85, -0.25), (0.25, -0.8), (0.85, 0.25), (-0.25, 0.8)]
        for i in range(4):
            seg(pts[i][0], pts[i][1], pts[(i + 1) % 4][0], pts[(i + 1) % 4][1])
    elif key == "freehand":
        pts = [(-0.8, -0.5), (-0.3, 0.5), (0.2, -0.2), (0.8, 0.6)]
        for i in range(len(pts) - 1):
            seg(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
    elif key in {"circle", "circle_2pt"}:
        n = 16
        for i in range(n):
            a0 = 2.0 * math.pi * i / n
            a1 = 2.0 * math.pi * (i + 1) / n
            seg(math.cos(a0) * 0.78, math.sin(a0) * 0.78, math.cos(a1) * 0.78, math.sin(a1) * 0.78)
        if key == "circle_2pt":
            seg(-.55, -.55, .55, .55)
    elif key == "arc":
        n = 10
        for i in range(n):
            a0 = math.pi * i / n
            a1 = math.pi * (i + 1) / n
            seg(math.cos(a0) * 0.8, math.sin(a0) * 0.8 - 0.3, math.cos(a1) * 0.8, math.sin(a1) * 0.8 - 0.3)
    elif key == "arc_3pt":
        n = 10
        for i in range(n):
            a0 = -0.25 * math.pi + 1.15 * math.pi * i / n
            a1 = -0.25 * math.pi + 1.15 * math.pi * (i + 1) / n
            seg(math.cos(a0) * 0.78, math.sin(a0) * 0.78 - 0.1, math.cos(a1) * 0.78, math.sin(a1) * 0.78 - 0.1)
        seg(-0.65, -0.55, -0.45, -0.55)
        seg(0.05, 0.62, 0.25, 0.62)
    elif key == "arc_center":
        n = 9
        for i in range(n):
            a0 = 0.0 + 0.8 * math.pi * i / n
            a1 = 0.0 + 0.8 * math.pi * (i + 1) / n
            seg(math.cos(a0) * 0.78, math.sin(a0) * 0.78 - 0.25, math.cos(a1) * 0.78, math.sin(a1) * 0.78 - 0.25)
        seg(0.0, -0.25, 0.78, -0.25)
        seg(0.0, -0.25, math.cos(0.8 * math.pi) * 0.78, math.sin(0.8 * math.pi) * 0.78 - 0.25)
    elif key == "tape":
        seg(-0.8, -0.6, 0.8, 0.6)
        seg(-0.5, -0.1, -0.25, -0.4)
        seg(0.0, 0.25, 0.25, -0.05)
    elif key == "protractor":
        n = 8
        for i in range(n):
            a0 = math.pi * i / n
            a1 = math.pi * (i + 1) / n
            seg(math.cos(a0) * 0.8, math.sin(a0) * 0.8 - 0.45, math.cos(a1) * 0.8, math.sin(a1) * 0.8 - 0.45)
        seg(-0.8, -0.45, 0.8, -0.45)
        seg(0.0, -0.45, 0.55, 0.45)
    elif key == "dimension":
        seg(-0.8, 0.0, 0.8, 0.0)
        seg(-0.8, -0.45, -0.8, 0.45)
        seg(0.8, -0.45, 0.8, 0.45)
    elif key == "section":
        for a, b in (((-0.75, -0.55), (0.75, -0.55)), ((0.75, -0.55), (0.75, 0.55)),
                     ((0.75, 0.55), (-0.75, 0.55)), ((-0.75, 0.55), (-0.75, -0.55))):
            seg(a[0], a[1], b[0], b[1])
        seg(-0.85, 0.0, 0.85, 0.0)
    else:
        # Lupa (search icon)
        n = 10
        for i in range(n):
            a0 = 2.0 * math.pi * i / n
            a1 = 2.0 * math.pi * (i + 1) / n
            seg(math.cos(a0) * 0.5 - 0.15, math.sin(a0) * 0.5 + 0.15,
                math.cos(a1) * 0.5 - 0.15, math.sin(a1) * 0.5 + 0.15)
        seg(0.22, -0.22, 0.78, -0.78)

    if lines:
        shader.uniform_float("color", color)
        batch_for_shader(shader, "LINES", {"pos": lines}).draw(shader)


def _fit_text(font_id: int, text: str, max_width: float) -> str:
    if max_width <= 6.0 or not text:
        return ""
    if blf.dimensions(font_id, text)[0] <= max_width:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if blf.dimensions(font_id, text[:mid] + ell)[0] <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + ell) if lo > 0 else ell


def _draw_add_menu_overlay(op, context):
    if getattr(op, "_closed", False):
        return
    region = getattr(context, "region", None)
    if region is None or region != getattr(op, "_region", None):
        return
    layout = op._refresh_layout(context)
    colors = _theme_colors(context)
    ui = layout["ui"]
    bx0, by0, bx1, by1 = layout["box"]
    sx0, sy0, sx1, sy1 = layout["search_box"]

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")
    gpu.state.line_width_set(max(1.0, round(ui)))
    shader.bind()

    # Sombra suave
    shadow_off = round(3.0 * ui)
    _draw_rounded_fill(
        shader,
        bx0 - shadow_off,
        by0 - shadow_off * 1.4,
        bx1 + shadow_off,
        by1 + shadow_off * 0.6,
        round(7.0 * ui),
        (0.0, 0.0, 0.0, 0.34),
    )

    # Fondo principal y borde del popup
    radius = round(5.0 * ui)
    _draw_rounded_fill(shader, bx0, by0, bx1, by1, radius, colors["bg"])
    _draw_rounded_outline(shader, bx0, by0, bx1, by1, radius, colors["outline"])

    # Caja de búsqueda
    s_rad = round(3.5 * ui)
    _draw_rounded_fill(shader, sx0, sy0, sx1, sy1, s_rad, colors["search_bg"])
    _draw_rounded_outline(shader, sx0, sy0, sx1, sy1, s_rad, colors["sel_bg"])

    # Lupa dentro de la caja de búsqueda
    gpu.state.line_width_set(max(1.0, ui * 0.8))
    icon_half = max(3.8, min(6.2 * ui, (sy1 - sy0) * 0.25))
    _draw_tool_glyph(shader, "__search__", sx0 + round(10.5 * ui), (sy0 + sy1) * 0.5, icon_half, colors["muted"])

    # Separadores
    gpu.state.line_width_set(1.0)
    if layout["dividers"]:
        div_verts = []
        for ax, ay, bx, by in layout["dividers"]:
            div_verts.append((ax, ay))
            div_verts.append((bx, by))
        shader.uniform_float("color", (colors["outline"][0], colors["outline"][1], colors["outline"][2], 0.55))
        batch_for_shader(shader, "LINES", {"pos": div_verts}).draw(shader)

    # Resaltado de filas (herramienta activa + fila seleccionada)
    rows = layout["rows"]
    active_idx = op._active_index if 0 <= op._active_index < len(rows) else -1
    row_rad = round(3.0 * ui)
    gpu.state.line_width_set(max(1.0, ui * 0.8))
    for row in rows:
        rx0, ry0, rx1, ry1 = row["rect"]
        is_sel = row["index"] == active_idx
        if is_sel:
            _draw_rounded_fill(shader, rx0, ry0 + 0.5, rx1, ry1 - 0.5, row_rad, colors["sel_bg"])
        elif row["is_active_tool"]:
            _draw_rounded_fill(shader, rx0, ry0 + 0.5, rx1, ry1 - 0.5, row_rad, colors["active_bg"])

        glyph_color = colors["text_sel"] if is_sel else colors["text"]
        gh = max(3.8, min(6.0 * ui, (ry1 - ry0) * 0.24))
        _draw_tool_glyph(shader, row["key"], rx0 + round(10.5 * ui), (ry0 + ry1) * 0.5, gh, glyph_color)

    # Textos con BLF
    font_id = 0
    # 1) Texto o placeholder de búsqueda
    blf.size(font_id, int(round(layout["font_size"])))
    qtext = op._query
    search_text_x = sx0 + round(20.0 * ui)
    search_max_w = (sx1 - search_text_x) - round(6.0 * ui)
    if qtext:
        disp_q = _fit_text(font_id, qtext, search_max_w)
        tw, th = blf.dimensions(font_id, disp_q)
        ty = sy0 + ((sy1 - sy0) - th) * 0.5
        blf.color(font_id, *colors["text_sel"])
        blf.position(font_id, search_text_x, ty, 0.0)
        blf.draw(font_id, disp_q)
        # Cursor vertical
        cx = min(sx1 - round(4.0 * ui), search_text_x + tw + round(1.5 * ui))
        shader.bind()
        shader.uniform_float("color", colors["text_sel"])
        batch_for_shader(
            shader,
            "LINES",
            {"pos": [(cx, sy0 + round(3.0 * ui)), (cx, sy1 - round(3.0 * ui))]},
        ).draw(shader)
    else:
        placeholder = _fit_text(font_id, "Buscar geometría… · BlendSketch", search_max_w)
        _, th = blf.dimensions(font_id, placeholder)
        ty = sy0 + ((sy1 - sy0) - th) * 0.5
        blf.color(font_id, *colors["muted"])
        blf.position(font_id, search_text_x, ty, 0.0)
        blf.draw(font_id, placeholder)

    # 2) Encabezados de sección
    blf.size(font_id, int(round(layout["header_font_size"])))
    blf.color(font_id, *colors["muted"])
    for hdr in layout["headers"]:
        hx0, hy0, hx1, hy1 = hdr["rect"]
        htext = _fit_text(font_id, hdr["text"], hx1 - hx0 - round(4.0 * ui))
        _, th = blf.dimensions(font_id, htext)
        blf.position(font_id, hx0 + round(3.0 * ui), hy0 + ((hy1 - hy0) - th) * 0.5, 0.0)
        blf.draw(font_id, htext)

    # 3) Filas o estado sin resultados
    blf.size(font_id, int(round(layout["font_size"])))
    if not rows:
        msg = _fit_text(font_id, f"Sin resultados para «{op._query}»", sx1 - sx0 - round(8.0 * ui))
        _, th = blf.dimensions(font_id, msg)
        blf.color(font_id, *colors["muted"])
        blf.position(font_id, sx0 + round(6.0 * ui), sy0 - round(16.0 * ui) - th * 0.5, 0.0)
        blf.draw(font_id, msg)
    else:
        text_pad_l = round(20.0 * ui)
        text_pad_r = round(5.0 * ui)
        for row in rows:
            rx0, ry0, rx1, ry1 = row["rect"]
            is_sel = row["index"] == active_idx
            sec_w = 0.0
            sec_text = ""
            if layout["mode"] == "SEARCH" and row["section"]:
                blf.size(font_id, int(round(layout["header_font_size"])))
                sec_text = row["section"]
                sec_w = blf.dimensions(font_id, sec_text)[0] + round(10.0 * ui)
                blf.size(font_id, int(round(layout["font_size"])))

            max_w = (rx1 - rx0) - text_pad_l - text_pad_r - sec_w
            label_disp = _fit_text(font_id, row["label"], max_w)
            _, th = blf.dimensions(font_id, label_disp)
            ty = ry0 + ((ry1 - ry0) - th) * 0.5
            blf.color(font_id, *(colors["text_sel"] if is_sel else colors["text"]))
            blf.position(font_id, rx0 + text_pad_l, ty, 0.0)
            blf.draw(font_id, label_disp)

            if sec_text:
                blf.size(font_id, int(round(layout["header_font_size"])))
                sw, sh = blf.dimensions(font_id, sec_text)
                blf.color(font_id, *(colors["text_sel"] if is_sel else colors["muted"]))
                blf.position(font_id, rx1 - text_pad_r - sw, ry0 + ((ry1 - ry0) - sh) * 0.5, 0.0)
                blf.draw(font_id, sec_text)
                blf.size(font_id, int(round(layout["font_size"])))

    # 4) Pie discreto
    fx0, fy0, fx1, fy1 = layout["footer_rect"]
    blf.size(font_id, int(round(layout["hint_font_size"])))
    hint = _fit_text(font_id, "Escribe para buscar · Enter confirmar · Esc cancelar", fx1 - fx0)
    _, th = blf.dimensions(font_id, hint)
    blf.color(font_id, *colors["muted"])
    blf.position(font_id, fx0, fy0 + ((fy1 - fy0) - th) * 0.5, 0.0)
    blf.draw(font_id, hint)

    gpu.state.line_width_set(1.0)
    gpu.state.blend_set("NONE")


def _point_in_rect(px: float, py: float, rect: tuple[float, float, float, float]) -> bool:
    return rect[0] <= px <= rect[2] and rect[1] <= py <= rect[3]


def _row_at_point(rows: list[dict], px: float, py: float) -> int | None:
    for row in rows:
        if _point_in_rect(px, py, row["rect"]):
            return row["index"]
    return None


def _neighbor_column_index(rows: list[dict], current_idx: int, target_col: int) -> int:
    if not rows or not (0 <= current_idx < len(rows)):
        return 0
    cur = rows[current_idx]
    cur_cy = 0.5 * (cur["rect"][1] + cur["rect"][3])
    candidates = [r for r in rows if r["col"] == target_col]
    if not candidates:
        return current_idx
    best = min(candidates, key=lambda r: abs(0.5 * (r["rect"][1] + r["rect"][3]) - cur_cy))
    return best["index"]


def invoke_add_menu_modal(op, context, event, sections, recents, get_active_tool_fn):
    """Inicializa el estado modal y registra el draw handler para `Shift+A`."""
    cleanup_add_menu_handlers()
    area = getattr(context, "area", None)
    region = getattr(context, "region", None)
    if area is None or region is None:
        return {"CANCELLED"}

    op._area = area
    op._region = region
    op._sections = sections
    op._recents = recents
    op._get_active_tool_fn = get_active_tool_fn
    op._query = ""
    op._active_index = 0
    op._anchor = (float(event.mouse_region_x), float(event.mouse_region_y))
    op._hover_anchor = op._anchor
    op._hover_locked = True
    op._closed = False
    op._layout = None

    def _refresh_layout(ctx):
        ui_scale = float(getattr(ctx.preferences.system, "ui_scale", 1.0))
        use_overlap = bool(getattr(ctx.preferences.system, "use_region_overlap", False))
        bounds = compute_safe_region_bounds(op._area, op._region, use_overlap)
        active_tool = op._get_active_tool_fn(ctx)
        op._layout = compute_add_menu_layout(
            bounds=bounds,
            anchor=op._anchor,
            ui_scale=ui_scale,
            query=op._query,
            sections=op._sections,
            recents=op._recents,
            active_tool_id=active_tool,
        )
        rows = op._layout["rows"]
        if not rows:
            op._active_index = -1
        elif op._active_index < 0 or op._active_index >= len(rows):
            op._active_index = 0
        return op._layout

    op._refresh_layout = _refresh_layout
    op._refresh_layout(context)

    op._draw_handle = bpy.types.SpaceView3D.draw_handler_add(
        _draw_add_menu_overlay, (op, context), "WINDOW", "POST_PIXEL"
    )
    _ACTIVE_DRAW_HANDLERS.append(op._draw_handle)
    # Ocultar temporalmente el icono del cursor CAD mientras el menú está visible
    try:
        from .viewport_overlay import OVERLAY_STATE
        op._saved_cursor = (OVERLAY_STATE.cursor_tool_key, OVERLAY_STATE.cursor_badge)
        OVERLAY_STATE.cursor_tool_key = ""
        OVERLAY_STATE.cursor_badge = ""
    except Exception:
        op._saved_cursor = None
    context.window_manager.modal_handler_add(op)
    area.tag_redraw()
    return {"RUNNING_MODAL"}


def _close_add_menu(op, restore_cursor: bool = False):
    op._closed = True
    handle = getattr(op, "_draw_handle", None)
    if handle is not None:
        if handle in _ACTIVE_DRAW_HANDLERS:
            _ACTIVE_DRAW_HANDLERS.remove(handle)
        try:
            bpy.types.SpaceView3D.draw_handler_remove(handle, "WINDOW")
        except Exception:
            pass
        op._draw_handle = None
    saved = getattr(op, "_saved_cursor", None)
    op._saved_cursor = None
    if restore_cursor and saved is not None:
        try:
            from .viewport_overlay import OVERLAY_STATE
            OVERLAY_STATE.cursor_tool_key, OVERLAY_STATE.cursor_badge = saved
        except Exception:
            pass
    area = getattr(op, "_area", None)
    if area is not None:
        try:
            area.tag_redraw()
        except Exception:
            pass


def modal_add_menu(op, context, event, can_draw_fn, commit_fn):
    """Gestiona teclado, foco inmune al hover estático y clic del menú `Shift+A`."""
    if not can_draw_fn(context) or event.type == "WINDOW_DEACTIVATE":
        _close_add_menu(op, restore_cursor=True)
        return {"CANCELLED"}

    layout = op._refresh_layout(context)
    rows = layout["rows"]
    ui = layout["ui"]
    mx = float(event.mouse_region_x)
    my = float(event.mouse_region_y)

    if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
        dist = math.hypot(mx - op._hover_anchor[0], my - op._hover_anchor[1])
        if op._hover_locked:
            if dist >= 3.0 * ui:
                op._hover_locked = False
        if not op._hover_locked:
            hit = _row_at_point(rows, mx, my)
            if hit is not None and hit != op._active_index:
                op._active_index = hit
                if op._area is not None:
                    op._area.tag_redraw()
        return {"RUNNING_MODAL"}

    if event.value != "PRESS":
        return {"RUNNING_MODAL"}

    if event.type in {"ESC", "RIGHTMOUSE"}:
        _close_add_menu(op, restore_cursor=True)
        return {"CANCELLED"}

    if event.type == "LEFTMOUSE":
        hit = _row_at_point(rows, mx, my)
        if hit is not None:
            chosen_key = rows[hit]["key"]
            _close_add_menu(op)
            return commit_fn(context, chosen_key)
        if _point_in_rect(mx, my, layout["search_box"]):
            return {"RUNNING_MODAL"}
        _close_add_menu(op, restore_cursor=True)
        return {"CANCELLED"}

    if event.type in {"RET", "NUMPAD_ENTER"}:
        if rows and 0 <= op._active_index < len(rows):
            chosen_key = rows[op._active_index]["key"]
            _close_add_menu(op)
            return commit_fn(context, chosen_key)
        _close_add_menu(op, restore_cursor=True)
        return {"CANCELLED"}

    # Ignorar auto-repetición de Shift+A justo al abrir el menú
    if (
        event.type == "A"
        and event.shift
        and not event.ctrl
        and not event.alt
        and getattr(event, "is_repeat", False)
        and not op._query
    ):
        return {"RUNNING_MODAL"}

    if event.type == "BACK_SPACE":
        if event.ctrl:
            op._query = ""
        elif op._query:
            op._query = op._query[:-1]
        op._active_index = 0
        op._hover_anchor = (mx, my)
        op._hover_locked = True
        op._refresh_layout(context)
        if op._area is not None:
            op._area.tag_redraw()
        return {"RUNNING_MODAL"}

    if event.type in {"UP_ARROW", "WHEELUPMOUSE"}:
        if rows:
            op._active_index = (op._active_index - 1) % len(rows)
            op._hover_anchor = (mx, my)
            op._hover_locked = True
            if op._area is not None:
                op._area.tag_redraw()
        return {"RUNNING_MODAL"}

    if event.type in {"DOWN_ARROW", "WHEELDOWNMOUSE"}:
        if rows:
            op._active_index = (op._active_index + 1) % len(rows)
            op._hover_anchor = (mx, my)
            op._hover_locked = True
            if op._area is not None:
                op._area.tag_redraw()
        return {"RUNNING_MODAL"}

    if event.type == "TAB":
        if rows:
            step = -1 if event.shift else 1
            op._active_index = (op._active_index + step) % len(rows)
            op._hover_anchor = (mx, my)
            op._hover_locked = True
            if op._area is not None:
                op._area.tag_redraw()
        return {"RUNNING_MODAL"}

    if event.type in {"LEFT_ARROW", "RIGHT_ARROW"} and layout["columns"] == 2 and rows:
        target_col = 0 if event.type == "LEFT_ARROW" else 1
        op._active_index = _neighbor_column_index(rows, op._active_index, target_col)
        op._hover_anchor = (mx, my)
        op._hover_locked = True
        if op._area is not None:
            op._area.tag_redraw()
        return {"RUNNING_MODAL"}

    ch = extract_search_char(event)
    if ch is not None:
        if ch == " " and not op._query:
            return {"RUNNING_MODAL"}
        op._query += ch
        op._active_index = 0
        op._hover_anchor = (mx, my)
        op._hover_locked = True
        op._refresh_layout(context)
        if op._area is not None:
            op._area.tag_redraw()
        return {"RUNNING_MODAL"}

    return {"RUNNING_MODAL"}


def cancel_add_menu(op):
    _close_add_menu(op)
