"""K13. Regresión de Viewport para Shift+A en 1160x610 con escala 1.5 y 1.0."""
import os
from pathlib import Path
import traceback

import bpy
from bl_ext.user_default.sketch_mode_core import add_menu, hierarchy as h, shortcuts as keys, viewport_overlay as overlay

profile = Path(os.environ["BLENDER_USER_RESOURCES"]).resolve()
assert (profile / ".blendsketch-qa").is_file()
assert Path(h.__file__).resolve().is_relative_to(profile)
assert not bpy.app.background and not bpy.data.filepath
ctx = bpy.context
kernel = h.KERNEL
window = ctx.window_manager.windows[0]
area = next(a for a in window.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')


def event(kind, value, xy, **mods):
    window.event_simulate(type=kind, value=value, x=round(xy[0]), y=round(xy[1]), **mods)


def key(kind, xy, **mods):
    event(kind, "PRESS", xy, **mods)
    mods.pop("unicode", None)
    event(kind, "RELEASE", xy, **mods)


def move(xy):
    event("MOUSEMOVE", "NOTHING", xy)


def run():
    print("WINDOW", window.x, window.y, window.width, window.height,
          "UI", ctx.preferences.system.ui_scale, flush=True)
    bpy.data.objects["Cube"].hide_set(True)
    cid = kernel.create_context()
    obj = h.create_sketch_group_object(ctx, "K13Menu", cid)
    h.enter_sketch_context(ctx, obj)
    ctx.preferences.view.smooth_view = 0
    bpy.ops.view3d.view_axis(type='TOP')
    area.tag_redraw()
    yield
    yield
    center = (region.x + region.width // 2, region.y + region.height // 2)
    move(center)
    yield

    # 1) Abrir Shift+A y cancelar con ESC
    key("A", center, shift=True)
    yield
    assert add_menu._ACTIVE_DRAW_HANDLERS, "El menú modal Shift+A no registró su draw handler"
    key("ESC", center)
    yield
    assert not add_menu._ACTIVE_DRAW_HANDLERS
    assert not keys._RECENT_DRAWINGS

    def search(word, tool, jitter=False):
        key("A", center, shift=True)
        yield
        for letter in word:
            if letter == " ":
                key("SPACE", center, unicode=" ")
            elif letter.isdigit():
                code = ("ZERO", "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE")[int(letter)]
                key(code, center, unicode=letter)
            else:
                key(letter.upper(), center, unicode=letter)
            yield
            if jitter:
                move((center[0] + 1, center[1]))
                yield
        key("RET", center)
        yield
        yield
        actual = h.get_current_view3d_tool_id(ctx)
        print("K13 SEARCH", word, actual, list(keys._RECENT_DRAWINGS), flush=True)
        assert actual == "sketch_mode." + tool + "_tool", (word, actual, tool)
        assert not overlay.OVERLAY_STATE.modal_active
        assert not add_menu._ACTIVE_DRAW_HANDLERS

    # 2) Secuencia completa incluyendo el caso que fallaba en 1160x610 escala 1.5 ("arco")
    yield from search("plano", "rectangle")
    yield from search("circulo", "circle")
    yield from search("arco", "arc", jitter=True)
    yield from search("arco 3", "arc_3pt")
    # Incluso con arc_3pt en Recientes, "arco" debe seguir eligiendo arc_tool (fila 0)
    yield from search("arco", "arc", jitter=True)
    yield from search("rect", "rectangle")
    yield from search("rotado", "rotated_rectangle")
    yield from search("center", "arc_center")
    yield from search("diametro", "circle_2pt")
    yield from search("polygon", "circle")

    # 3) Navegación con flechas + Backspace
    key("A", center, shift=True)
    yield
    for ch in "arcox":
        key(ch.upper(), center, unicode=ch)
        yield
    key("BACK_SPACE", center)
    yield
    key("DOWN_ARROW", center)
    yield
    key("RET", center)
    yield
    yield
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.arc_center_tool"
    print("K13 BACKSPACE + DOWN_ARROW OK", flush=True)

    # 4) Selección por clic directo sobre una herramienta en modo exploración (2 columnas)
    ui = ctx.preferences.system.ui_scale
    use_overlap = ctx.preferences.system.use_region_overlap
    bounds = add_menu.compute_safe_region_bounds(area, region, use_overlap)
    anchor_local = (center[0] - region.x, center[1] - region.y)
    lay = add_menu.compute_add_menu_layout(
        bounds, anchor_local, ui, "", keys._DRAW_SECTIONS, keys._RECENT_DRAWINGS, h.get_current_view3d_tool_id(ctx)
    )
    assert lay["columns"] == 2
    target_row = next(r for r in lay["rows"] if r["key"] == "tape")
    click_xy = (
        region.x + 0.5 * (target_row["rect"][0] + target_row["rect"][2]),
        region.y + 0.5 * (target_row["rect"][1] + target_row["rect"][3]),
    )
    key("A", center, shift=True)
    yield
    move(click_xy)
    yield
    key("LEFTMOUSE", click_xy)
    yield
    yield
    assert h.get_current_view3d_tool_id(ctx) == "sketch_mode.tape_tool"
    assert not add_menu._ACTIVE_DRAW_HANDLERS
    print("K13 CLICK IN 2-COL BROWSE OK", flush=True)

    # 5) Al salir del grupo CAD, Shift+A vuelve a llegar al menú Add nativo de Blender
    h.exit_all_sketch_contexts(ctx)
    assert not bpy.ops.sketch_mode.choose_drawing.poll()
    yield
    # Usar "monkey" (coincidencia única en Add nativo) para verificar el retorno al menú
    # nativo de Blender incluso en 1160x610 escala 1.5 sin caer en el bug de fila 2 de 5.2.
    move(center)
    yield
    key("A", center, shift=True)
    yield
    for ch in "monkey":
        key(ch.upper(), center, unicode=ch)
        yield
    key("RET", center)
    yield
    assert ctx.active_object.type == 'MESH' and ctx.active_object.name.startswith("Suzanne")
    print("PASS K13 Shift+A modal 2-col, search focus immunity, click, arrows and native Shift+A", flush=True)


steps = run()


def tick():
    try:
        with ctx.temp_override(window=window, area=area, region=region):
            next(steps)
        return 0.27
    except StopIteration:
        print("BLENDSKETCH VIEWPORT PASS", flush=True)
    except Exception:
        traceback.print_exc()
        print("BLENDSKETCH VIEWPORT FAIL", flush=True)
    bpy.ops.wm.quit_blender()
    return None


bpy.app.timers.register(tick, first_interval=1.0)
