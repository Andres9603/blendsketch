"""K7. Exact drawing lengths and rectangle separators."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import blender_addon as addon
from blender_addon.operators.input import drawing_length, rectangle_lengths, rectangle_character


def run():
    assert drawing_length('50cm') == 0.5
    assert drawing_length('1/2"') == 0.0127
    for raw in ['0','-2','1c','2/0','','9'*80]:
        assert drawing_length(raw) is None, raw
    for raw, expected in [('2', (2,2)), ('2,3', (2,3)), ('2,150cm', (2,1.5)),
                          ('2,5;1,2', (2.5,1.2)), ('1.5;35mm', (1.5,0.035))]:
        assert rectangle_lengths(raw) == expected, (raw,rectangle_lengths(raw))
    for raw in ['2,', ',3', '2;', '2,3,4', '1;2;3', '1,0', '2,150c']:
        assert rectangle_lengths(raw) is None, raw
    ev = NS(value='PRESS', ctrl=False, alt=False, oskey=False, shift=True, type='COMMA', unicode=';')
    assert rectangle_character(ev,'2,5') == ';'
    ev.shift,ev.type,ev.unicode = False,'NUMPAD_PERIOD',','
    assert rectangle_character(ev,'2') == '.'
    ev.ctrl = True
    assert rectangle_character(ev,'2') is None
    print('PASS K7 lengths, fractions, decimal commas, separators and invalid dimensions')


addon.register()
try:
    run()
finally:
    addon.unregister()
