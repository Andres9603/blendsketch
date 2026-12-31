"""Teclado, unidades VCB, pendientes y bloqueos de ejes."""
import math


NAVIGATION_EVENTS = {
    'MIDDLEMOUSE',
    'WHEELUPMOUSE',
    'WHEELDOWNMOUSE',
    'WHEELINMOUSE',
    'WHEELOUTMOUSE',
    'TRACKPADPAN',
    'TRACKPADZOOM',
    'MOUSEROTATE',
    'NDOF_MOTION',
}


DIGIT_KEY_MAP = {
    'ZERO': '0', 'ONE': '1', 'TWO': '2', 'THREE': '3', 'FOUR': '4',
    'FIVE': '5', 'SIX': '6', 'SEVEN': '7', 'EIGHT': '8', 'NINE': '9',
    'NUMPAD_0': '0', 'NUMPAD_1': '1', 'NUMPAD_2': '2', 'NUMPAD_3': '3',
    'NUMPAD_4': '4', 'NUMPAD_5': '5', 'NUMPAD_6': '6', 'NUMPAD_7': '7',
    'NUMPAD_8': '8', 'NUMPAD_9': '9',
    'PERIOD': '.', 'NUMPAD_PERIOD': '.',
    'MINUS': '-', 'NUMPAD_MINUS': '-',
}


SCALE_UNIT_KEY_MAP = {
    'M': 'm',
    'C': 'c',
}


def _parse_simple_or_mixed_fraction(expr: str) -> float | None:
    """Convierte `'3.5'`, `'1/2'`, `'3 1/2'` o `'3-1/2'` a flotante."""
    t = expr.strip().replace(",", ".")
    if not t:
        return None
    sign = -1.0 if t.startswith("-") else 1.0
    if t[0] in "+-":
        t = t[1:].strip()
    if not t:
        return None
    if "/" in t:
        if " " in t:
            whole_s, frac_s = t.split(None, 1)
        elif "-" in t:
            whole_s, frac_s = t.split("-", 1)
        else:
            whole_s, frac_s = "0", t
        if "/" not in frac_s:
            return None
        num_s, den_s = frac_s.split("/", 1)
        try:
            whole_v = float(whole_s)
            num_v = float(num_s)
            den_v = float(den_s)
        except ValueError:
            return None
        if abs(den_v) <= 1e-12:
            return None
        return sign * (whole_v + num_v / den_v)
    try:
        return sign * float(t)
    except ValueError:
        return None


def has_explicit_vcb_unit(raw_buf: str) -> bool:
    s = raw_buf.strip().lower()
    return s.endswith(("mm", "cm", "m", "'", '"')) or ("'" in s) or ('"' in s)


def parse_vcb_length_meters(raw_buf: str) -> float | None:
    """Parser universal de longitudes VCB estilo SketchUp -> metros (`f64`):
    Soporta metros por defecto (`'2.5'`, `'2,5'`), `'2.5m'`, `'150cm'`, `'800mm'`,
    pies (`\"5'\"`), pulgadas (`'6\"'`, `'1/2\"'`, `'3-1/2\"'`) y pies+pulgadas (`\"5' 6\\\"\"`).
    """
    s = raw_buf.strip()
    if not s:
        return None
    sign = -1.0 if s.startswith("-") else 1.0
    body = s[1:].strip() if s[0] in "+-" else s
    if not body or body[0] in "+-" or not any(c.isdigit() for c in body):
        return None

    low = body.lower()
    # Pies y/o pulgadas (`'` = 0.3048 m, `"` = 0.0254 m)
    if "'" in low or '"' in low:
        total_m = 0.0
        rem = low
        if "'" in rem:
            ft_part, rem = rem.split("'", 1)
            ft_val = _parse_simple_or_mixed_fraction(ft_part)
            if ft_val is None:
                return None
            total_m += ft_val * 0.3048
            rem = rem.strip()
        if rem:
            if rem.endswith('"'):
                rem = rem[:-1].strip()
            if rem:
                in_val = _parse_simple_or_mixed_fraction(rem)
                if in_val is None:
                    return None
                total_m += in_val * 0.0254
        res = sign * total_m
        return res if math.isfinite(res) else None

    unit_mul = 1.0
    num_part = low
    if low.endswith("mm"):
        unit_mul = 0.001
        num_part = low[:-2].strip()
    elif low.endswith("cm"):
        unit_mul = 0.01
        num_part = low[:-2].strip()
    elif low.endswith("m"):
        unit_mul = 1.0
        num_part = low[:-1].strip()

    val = _parse_simple_or_mixed_fraction(num_part)
    if val is None:
        return None
    res = sign * val * unit_mul
    return res if math.isfinite(res) else None


def signed_vcb_length(raw: str) -> tuple[float | None, str]:
    """Valida una distancia VCB con signo distinta de cero representable en Blender."""
    if not raw:
        return None, ""
    value = parse_vcb_length_meters(raw)
    if value is None or not math.isfinite(value) or abs(value) > 3.4028234e38:
        return None, "Revisa la distancia"
    if abs(value) <= 1e-6:
        return None, "Distancia distinta de cero"
    return value, ""


def signed_vcb_angle_rad(raw: str) -> tuple[float | None, str]:
    """Valida un ángulo o pendiente VCB con signo distinto de cero."""
    if not raw:
        return None, ""
    rad = parse_vcb_angle_or_slope_rad(raw)
    if rad is None or not math.isfinite(rad) or abs(rad) > 1e6:
        return None, "Revisa el ángulo"
    if abs(rad) <= 1e-6:
        return None, "Ángulo distinto de cero"
    return rad, ""


def drawing_length(raw):
    """Positive distance representable by a Blender preview vector."""
    value = parse_vcb_length_meters(raw)
    if value is None or not 1e-6 < value <= 3.4028234e38:
        return None
    return value


def rectangle_lengths(raw):
    # A semicolon makes both decimal commas unambiguous. Keep 2,3 as 2 m by 3 m.
    fields = raw.split(';' if ';' in raw else ',')
    if len(fields) > 2:
        return None
    width = drawing_length(fields[0])
    height = drawing_length(fields[1]) if len(fields) == 2 else width
    if width is None or height is None:
        return None
    return width, height


def rectangle_character(event, raw):
    if event.value != 'PRESS' or event.ctrl or event.alt or event.oskey:
        return None
    char = getattr(event, "unicode", "")
    if char in (';', ',') and not event.type.startswith('NUMPAD_'):
        return char
    if event.type in {'COMMA', 'SEMI_COLON'}:
        return ',' if event.type == 'COMMA' else ';'
    field = raw.rsplit(';', 1)[-1].rsplit(',', 1)[-1]
    return vcb_length_char_from_event(event, field, allow_negative=False)


def vcb_length_char_from_event(event, current_buf: str, allow_negative: bool = True) -> str | None:
    """Extrae un carácter de entrada VCB con unidades (`0-9`, `.`, `-`, `m`, `cm`, `mm`, `'`, `\"`, `/`).
    Las letras de unidad (`m`, `c`, `'`, `\"`, `/`) solo se capturan cuando `current_buf` ya empezó con dígitos,
    evitando cualquier conflicto con atajos de herramienta como `M` o `C`.
    """
    if event.value != 'PRESS' or event.ctrl or event.alt or event.oskey:
        return None
    if event.type in DIGIT_KEY_MAP or event.type == 'COMMA':
        if event.type == 'EIGHT' and event.shift:
            return None
        ch = '.' if event.type == 'COMMA' else DIGIT_KEY_MAP[event.type]
        if ch == '-':
            if not allow_negative:
                return None
            # Permitir `-` al inicio o para pulgadas mixtas `3-1/2"`
            if current_buf and not current_buf[-1].isdigit():
                return None
        return ch

    if not current_buf or not any(c.isdigit() for c in current_buf):
        return None

    if event.type == 'M' and not event.shift:
        return 'm'
    if event.type == 'C' and not event.shift:
        return 'c'
    if event.type == 'QUOTE':
        return '"' if event.shift else "'"
    if event.type in {'SLASH', 'NUMPAD_SLASH'} and not event.shift:
        return '/'
    if event.type == 'SPACE' and not event.shift and ("'" in current_buf or current_buf[-1].isdigit()):
        return ' '
    return None


def parse_vcb_angle_or_slope_rad(raw_buf: str) -> float | None:
    """Convierte grados (`'30'`, `'-45'`), pendiente (`'1:12'`, `'4:12'`) o porcentaje (`'25%'`) a radianes."""
    s = raw_buf.strip().lower().replace(",", ".")
    if not s:
        return None
    if ":" in s:
        rise_s, run_s = s.split(":", 1)
        run_clean = run_s.strip()
        if not run_clean or any(c in "+-" for c in run_clean[1:]):
            return None
        try:
            rise = float(rise_s.strip())
            run = float(run_clean)
        except ValueError:
            return None
        if not (math.isfinite(rise) and math.isfinite(run)) or abs(run) <= 1e-9:
            return None
        rad = math.atan2(rise, run)
        return rad if math.isfinite(rad) else None
    if s.endswith("%"):
        try:
            pct = float(s[:-1].strip())
        except ValueError:
            return None
        if not math.isfinite(pct):
            return None
        rad = math.atan(pct * 0.01)
        return rad if math.isfinite(rad) else None
    if s.endswith("°"):
        s = s[:-1].strip()
    elif s.endswith("d"):
        s = s[:-1].strip()
    try:
        deg = float(s)
    except ValueError:
        return None
    if not math.isfinite(deg):
        return None
    rad = math.radians(deg)
    return rad if math.isfinite(rad) else None


def parse_scale_or_length_vcb(raw_buf: str, ref_span_meters: float = 0.0) -> float | None:
    """Interpreta una entrada VCB de Escala:
    - Factor adimensional o espejo: `'2'`, `'0.5'`, `'-1'`, `'-1.5'` -> devuelve el factor directo.
    - Medida exacta con unidad (`'2.5m'`, `'150cm'`, `'800mm'`, `\"5'\"`, `'6\"'`): devuelve `target_meters / ref_span_meters`.
    """
    s = raw_buf.strip()
    if not s:
        return None
    if has_explicit_vcb_unit(s):
        if ref_span_meters <= 1e-6:
            return None
        target_m = parse_vcb_length_meters(s)
        value = target_m / ref_span_meters if target_m is not None else None
    else:
        try:
            value = float(s.replace(",", "."))
        except ValueError:
            return None
    if value is not None and (value == 0. or 1e-4 <= abs(value) <= 1e8):
        return value
    return None


def _axis_code_from_key_event(event, allow_plane_lock: bool = False) -> int | None:
    """Devuelve:
    - `1` (X Rojo), `2` (Y Verde) o `3` (Z Azul) al pulsar X, Y, Z o Flechas Izq/Der/Arriba (sin Shift).
    - Si `allow_plane_lock=True` y `Shift` está pulsado con `X`, `Y` o `Z`, devuelve `-1` (Plano Y+Z, sin X),
      `-2` (Plano X+Z, sin Y) o `-3` (Plano X+Y, sin Z), idéntico a `Shift + X/Y/Z` de Blender.
    - La Flecha Abajo (`DOWN_ARROW`) y mantener `Shift` solo se reservan para dirección diagonal o arista tocada (Magenta).
    """
    if event.value != 'PRESS' or event.alt or event.ctrl or event.oskey:
        return None
    if event.shift:
        if not allow_plane_lock:
            return None
        if event.type == 'X':
            return -1
        if event.type == 'Y':
            return -2
        if event.type == 'Z':
            return -3
        return None
    if event.type in {'X', 'RIGHT_ARROW'}:
        return 1
    if event.type in {'Y', 'LEFT_ARROW'}:
        return 2
    if event.type in {'Z', 'UP_ARROW'}:
        return 3
    return None
