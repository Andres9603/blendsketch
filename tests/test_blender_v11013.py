"""K13. Menú Shift+A temático, foco inmune al hover estático y layout compacto en 2 columnas."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import add_menu, hierarchy as h, shortcuts


def check_search_ranking():
    sec = shortcuts._DRAW_SECTIONS
    all_items = add_menu.filter_draw_entries("", sec)
    assert len(all_items) == 13
    assert len({i["key"] for i in all_items}) == 13

    # Consultas ES/EN con y sin tildes (las mismas de viewport_draw.py + casos ambiguos)
    expected_top = {
        "plano": "rectangle",
        "circulo": "circle",
        "círculo": "circle",
        "arco": "arc",
        "arc": "arc",
        "circle": "circle",
        "rotado": "rotated_rectangle",
        "center": "arc_center",
        "polygon": "circle",
        "diametro": "circle_2pt",
        "diameter": "circle_2pt",
        "poligono": "circle",
        "rect": "rectangle",
        "rectangulo": "rectangle",
        "linea": "line",
        "line": "line",
        "cota": "dimension",
        "guia": "tape",
        "cinta": "tape",
        "seccion": "section",
        "arco 3": "arc_3pt",
        "arco centro": "arc_center",
        "3pt": "arc_3pt",
    }
    for q, key in expected_top.items():
        res = add_menu.filter_draw_entries(q, sec)
        assert res and res[0]["key"] == key, (q, [r["key"] for r in res])

    # "arco" debe listar solo los 3 arcos reales, sin ruido ni duplicados de Recientes
    arco_keys = [r["key"] for r in add_menu.filter_draw_entries("arco", sec)]
    assert arco_keys == ["arc", "arc_center", "arc_3pt"], arco_keys

    # Subsecuencia difusa solo como respaldo cuando no hay coincidencia directa
    assert add_menu.filter_draw_entries("crcl", sec)[0]["key"] == "circle"
    assert add_menu.filter_draw_entries("zzzzz", sec) == []
    print("PASS K13 search normalization, ranking and deduplication")


def check_layout_and_clamping():
    sec = shortcuts._DRAW_SECTIONS
    # Geometría exacta reproducida en ventana 1160x610 con BS_QA_UI_SCALE=1.5 (sys_scale=1.875)
    bounds_610 = (0.0, 947.0, 0.0, 461.0)
    center = (473.0, 230.0)
    for recents in ([], ["arc_3pt", "circle", "rectangle"]):
        for ui in (1.0, 1.25, 1.5, 1.875, 2.0):
            lay = add_menu.compute_add_menu_layout(
                bounds_610, center, ui, "", sec, recents, "sketch_mode.circle_tool"
            )
            bx0, by0, bx1, by1 = lay["box"]
            assert bx0 >= bounds_610[0] and bx1 <= bounds_610[1], (ui, lay["box"])
            assert by0 >= bounds_610[2] and by1 <= bounds_610[3], (ui, lay["box"])
            assert lay["columns"] == 2
            # Todas las 13 herramientas base visibles en 2 columnas sin recortarse en 461 px
            if ui <= 1.875:
                row_keys = [r["key"] for r in lay["rows"]]
                assert set(row_keys) == set(shortcuts._DRAW_ENTRIES), (ui, len(row_keys))
                assert len(row_keys) == 13 + len(recents)
            # Ninguna fila se solapa dentro de la misma columna
            for col_i in (0, 1):
                col_rows = [r["rect"] for r in lay["rows"] if r["col"] == col_i]
                for a, b in zip(col_rows, col_rows[1:]):
                    assert a[1] >= b[3] - 0.5, (ui, col_i, a, b)

    # Modo búsqueda "arco" a escala 1.875 en 947x461
    slay = add_menu.compute_add_menu_layout(
        bounds_610, center, 1.875, "arco", sec, ["arc_3pt", "circle"], "sketch_mode.circle_tool"
    )
    assert slay["mode"] == "SEARCH" and slay["columns"] == 1
    assert [r["key"] for r in slay["rows"]] == ["arc", "arc_center", "arc_3pt"]
    bx0, by0, bx1, by1 = slay["box"]
    assert bx0 >= 0.0 and bx1 <= 947.0 and by0 >= 0.0 and by1 <= 461.0
    assert (by1 - by0) < 300.0, (by1 - by0)

    # Región estrecha con paneles T y N superpuestos -> 1 columna dentro de márgenes seguros
    area_mock = NS(
        regions=[
            NS(type="TOOLS", x=0, y=0, width=70, height=460),
            NS(type="UI", x=450, y=0, width=150, height=460),
            NS(type="HEADER", x=0, y=420, width=600, height=40),
        ]
    )
    reg_mock = NS(x=0, y=0, width=600, height=460)
    safe = add_menu.compute_safe_region_bounds(area_mock, reg_mock, True)
    assert safe == (70.0, 450.0, 0.0, 420.0), safe
    nlay = add_menu.compute_add_menu_layout(safe, (250.0, 200.0), 1.5, "", sec, [], "")
    assert nlay["columns"] == 1
    assert nlay["box"][0] >= 70.0 and nlay["box"][2] <= 450.0
    assert nlay["box"][1] >= 0.0 and nlay["box"][3] <= 420.0
    print("PASS K13 layout bounds, 2-column browse, compact search and narrow fallback")


def check_modal_focus_immunity():
    sec = shortcuts._DRAW_SECTIONS
    recents = ["arc_3pt", "circle"]
    bounds = (0.0, 947.0, 0.0, 461.0)
    center = (473.0, 230.0)
    committed = []

    def make_op():
        op = NS(
            _area=NS(tag_redraw=lambda: None),
            _region=NS(x=0, y=0, width=947, height=461),
            _sections=sec,
            _recents=recents,
            _query="",
            _active_index=0,
            _anchor=center,
            _hover_anchor=center,
            _hover_locked=True,
            _closed=False,
            _draw_handle=None,
            _layout=None,
        )

        def refresh(_ctx):
            op._layout = add_menu.compute_add_menu_layout(
                bounds, op._anchor, 1.875, op._query, sec, recents, "sketch_mode.select_tool"
            )
            rows = op._layout["rows"]
            if not rows:
                op._active_index = -1
            elif op._active_index < 0 or op._active_index >= len(rows):
                op._active_index = 0
            return op._layout

        op._refresh_layout = refresh
        op._refresh_layout(None)
        return op

    def ev(etype, value="PRESS", xy=center, unicode="", shift=False, ctrl=False, alt=False, is_repeat=False):
        return NS(
            type=etype,
            value=value,
            mouse_region_x=xy[0],
            mouse_region_y=xy[1],
            unicode=unicode,
            shift=shift,
            ctrl=ctrl,
            alt=alt,
            oskey=False,
            is_repeat=is_repeat,
        )

    def commit(_ctx, key):
        committed.append(key)
        return {"FINISHED"}

    # 1) Escribir "arco" con el cursor inmóvil exactamente sobre la fila 2 -> debe elegir "arc" (fila 0)
    op = make_op()
    # Ignorar auto-repetición de Shift+A al abrir
    assert add_menu.modal_add_menu(op, None, ev("A", shift=True, unicode="A", is_repeat=True), lambda _: True, commit) == {"RUNNING_MODAL"}
    assert op._query == ""
    for ch in "arco":
        assert add_menu.modal_add_menu(op, None, ev(ch.upper(), unicode=ch), lambda _: True, commit) == {"RUNNING_MODAL"}
        assert add_menu.modal_add_menu(op, None, ev(ch.upper(), value="RELEASE"), lambda _: True, commit) == {"RUNNING_MODAL"}
        # Un MOUSEMOVE en el mismo punto (o microtemblor < 3*ui) NO debe robar el foco
        assert add_menu.modal_add_menu(op, None, ev("MOUSEMOVE", value="NOTHING", xy=(center[0] + 1.0, center[1])), lambda _: True, commit) == {"RUNNING_MODAL"}
        assert op._active_index == 0

    # 2) Mover deliberadamente el ratón al centro de la fila 2 ("arc_3pt") -> sí cambia el foco
    row2_rect = op._layout["rows"][2]["rect"]
    row2_pt = (0.5 * (row2_rect[0] + row2_rect[2]), 0.5 * (row2_rect[1] + row2_rect[3]))
    # Asegurar desplazamiento real >= 3*ui
    far_pt = (row2_pt[0] + 40.0, row2_pt[1])
    assert add_menu.modal_add_menu(op, None, ev("MOUSEMOVE", value="NOTHING", xy=far_pt), lambda _: True, commit) == {"RUNNING_MODAL"}
    assert op._active_index == 2

    # 3) Backspace vuelve a fijar foco en fila 0 y bloquea el hover estático en far_pt
    assert add_menu.modal_add_menu(op, None, ev("BACK_SPACE", xy=far_pt), lambda _: True, commit) == {"RUNNING_MODAL"}
    assert op._query == "arc" and op._active_index == 0 and op._hover_locked
    assert add_menu.modal_add_menu(op, None, ev("MOUSEMOVE", value="NOTHING", xy=far_pt), lambda _: True, commit) == {"RUNNING_MODAL"}
    assert op._active_index == 0

    # 4) Flechas abajo/arriba y Enter confirman "arc"
    assert add_menu.modal_add_menu(op, None, ev("DOWN_ARROW", xy=far_pt), lambda _: True, commit) == {"RUNNING_MODAL"}
    assert op._active_index == 1
    assert add_menu.modal_add_menu(op, None, ev("UP_ARROW", xy=far_pt), lambda _: True, commit) == {"RUNNING_MODAL"}
    assert op._active_index == 0
    assert add_menu.modal_add_menu(op, None, ev("RET", xy=far_pt), lambda _: True, commit) == {"FINISHED"}
    assert committed == ["arc"] and op._closed

    # 5) Clic en una fila en modo exploración confirma esa herramienta
    committed.clear()
    op2 = make_op()
    rect_row = next(r for r in op2._layout["rows"] if r["key"] == "rotated_rectangle")
    pt = (0.5 * (rect_row["rect"][0] + rect_row["rect"][2]), 0.5 * (rect_row["rect"][1] + rect_row["rect"][3]))
    assert add_menu.modal_add_menu(op2, None, ev("LEFTMOUSE", xy=pt), lambda _: True, commit) == {"FINISHED"}
    assert committed == ["rotated_rectangle"] and op2._closed

    # 6) Esc y clic fuera cancelan sin confirmar
    committed.clear()
    op3 = make_op()
    assert add_menu.modal_add_menu(op3, None, ev("ESC"), lambda _: True, commit) == {"CANCELLED"}
    assert not committed and op3._closed
    op4 = make_op()
    assert add_menu.modal_add_menu(op4, None, ev("LEFTMOUSE", xy=(2.0, 2.0)), lambda _: True, commit) == {"CANCELLED"}
    assert not committed and op4._closed
    print("PASS K13 modal focus immunity, keyboard nav, mouse click and cancellation")


def check_two_column_native_menu(ctx):
    assert len(addon.CLASSES) == 100, len(addon.CLASSES)
    assert len(addon.TOOLS) == 28, len(addon.TOOLS)
    cid = h.KERNEL.create_context()
    obj = h.create_sketch_group_object(ctx, "K13Menu", cid)
    h.enter_sketch_context(ctx, obj)
    shortcuts._RECENT_DRAWINGS[:] = ["arc_3pt", "circle"]
    assert bpy.ops.sketch_mode.choose_drawing(shape="circle") == {"FINISHED"}

    class MockCol:
        def __init__(self):
            self.ops = []
            self.labels = []

        def operator(self, op, **props):
            res = NS(op=op, **props)
            self.ops.append(res)
            return res

        def label(self, **props):
            self.labels.append(props.get("text", ""))

        def separator(self):
            pass

    class MockRow:
        def __init__(self):
            self.cols = []

        def column(self):
            c = MockCol()
            self.cols.append(c)
            return c

    class MockRoot(MockCol):
        def __init__(self):
            super().__init__()
            self.rows = []

        def row(self):
            r = MockRow()
            self.rows.append(r)
            return r

    root = MockRoot()
    shortcuts.VIEW3D_MT_sketch_add.draw(NS(layout=root, bl_idname="VIEW3D_MT_sketch_add"), ctx)
    assert len(root.rows) == 1 and len(root.rows[0].cols) == 2
    left_ops = [o for o in root.rows[0].cols[0].ops if o.op == "sketch_mode.choose_drawing"]
    right_ops = [o for o in root.rows[0].cols[1].ops if o.op == "sketch_mode.choose_drawing"]
    assert len(left_ops) == 8, len(left_ops)
    assert len(right_ops) == 7, len(right_ops)  # 2 recientes + 5 curvas
    all_shapes = {o.shape for o in left_ops + right_ops}
    assert all_shapes == set(shortcuts._DRAW_ENTRIES)
    assert all(o.interactive is False for o in left_ops + right_ops)
    assert {o.shape for o in left_ops + right_ops if o.depress} == {"circle"}
    assert not add_menu._ACTIVE_DRAW_HANDLERS
    h.exit_all_sketch_contexts(ctx)
    print("PASS K13 2-column VIEW3D_MT_sketch_add and class count preserved")


addon.register()
try:
    check_search_ranking()
    check_layout_and_clamping()
    check_modal_focus_immunity()
    area = next(a for a in bpy.context.screen.areas if a.type == "VIEW_3D")
    region = next(r for r in area.regions if r.type == "WINDOW")
    with bpy.context.temp_override(area=area, region=region):
        check_two_column_native_menu(bpy.context)
finally:
    addon.unregister()
    assert not add_menu._ACTIVE_DRAW_HANDLERS
print("V1.10.13 PASSED")
