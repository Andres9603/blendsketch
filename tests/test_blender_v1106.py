"""K6. Numeric display, cursor bounds, region ownership and cancellation."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon import viewport_overlay as hud


def run():
    settings = bpy.context.scene.sketch_snaps
    assert settings.measure_display == "LIVE"
    state = hud.OverlayState()
    assert hud._measure_content(state, 'LIVE') is None
    state.modal_active = True
    state.track_measurement(NS(region=NS(type='WINDOW', as_pointer=lambda: 123)),
                            NS(mouse_region_x=90, mouse_region_y=55))
    assert state.measure_cursor == (123, 90, 55)
    state.measurement = ("Longitud", "1.2345 m")
    assert hud._measure_content(state, 'LIVE') == ("Longitud", "1.2345 m", False)
    assert hud._measure_content(state, 'TYPED') is None
    for title, raw, label in [
        ("Longitud", '1/2"', "Longitud"), ("Radio", "50cm", "Radio"),
        ("Ancho × alto", "2", "Ancho"), ("Ancho × alto", "2,150cm", "Alto"),
        ("Ángulo", "-90", "Ángulo"), ("Ángulo", "1:12", "Pendiente"),
        ("Radio", "6p", "Lados"), ("Flecha", "24s", "Segmentos"),
        ("Serie", "*5", "Serie"), ("Distancia", "/4", "Serie"), ("Escala", "0", "Escala"),
    ]:
        state.measurement = (title, "")
        state.typed_buffer = raw
        for mode in ("LIVE", "TYPED"):
            assert hud._measure_content(state, mode) == (label, raw, True)
        assert hud._measure_content(state, "CLASSIC") is None
    state.clear()
    assert not state.measure_cursor and not state.typed_buffer and state.measurement == ("", "")
    assert hud._measure_content(state, 'LIVE') is None

    region = NS(x=20, y=50, width=1000, height=540)
    left = NS(type="TOOLS", x=20, y=50, width=66, height=540)
    right = NS(type="UI", x=780, y=50, width=240, height=540)
    bounds = hud._measure_bounds(NS(region=region, area=NS(regions=[left, right])))
    assert bounds == (66,760,540)
    for ui in (.75, 1., 1.25, 1.5, 2.):
        w, h = 210*ui, 28*ui
        for x in (-10, 66, 150, 520, 760, 999):
            for y in (0, 12, 120, 520, 540):
                a,b = hud._measure_position(bounds, (x,y), (w,h), ui)
                assert a >= 66 and a+w <= 760 and b >= 0 and b+h <= 540
                assert b+h < y or b > y
    assert hud._measure_position((0,80,20), (10,10), (120,28), 1.) is None
    print("PASS K6 live, typed, classic, units, arrays, cleanup and 150 cursor positions")


addon.register()
try:
    run()
finally:
    addon.unregister()
