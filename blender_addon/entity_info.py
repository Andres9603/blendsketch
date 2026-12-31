"""Inspector y controles de la fase F. Las operaciones geométricas viven en Rust."""
import json
import math
from bpy_extras import view3d_utils

import bpy
from mathutils import Vector

from . import hierarchy as h
from .curve_history import replay, source
from .modal_tools import _mat4_to_cols_array, get_group_solid_summary, parse_vcb_length_meters, vcb_length_char_from_event
from .viewport_overlay import OVERLAY_STATE, get_active_sketch_tool_id, set_overlay_cursor

STYLES = "sketch_dimension_styles"
UNITS = {"m": 1.0, "cm": 100.0, "mm": 1000.0, "in": 1 / .0254, "ft": 1 / .3048}


def styles(mesh, count):
    try:
        raw = json.loads(mesh.get(STYLES, "[]"))
    except (TypeError, ValueError):
        raw = []
    result = []
    for i in range(count):
        item = raw[i] if isinstance(raw, list) and i < len(raw) else {}
        if not isinstance(item, dict):
            item = {}
        unit = str(item.get("unit", "m"))
        decimals = item.get("decimals", 3)
        result.append(dict(text=str(item.get("text", "")), unit=unit if unit in UNITS else "m",
                           decimals=decimals if type(decimals) is int and 0 <= decimals <= 6 else 3))
    return result


def dimension_label(length, style):
    unit = style["unit"]
    value = f"{length * UNITS[unit]:.{style['decimals']}f} {unit}"
    return style["text"].replace("<>", value) or value


def matrix(obj):
    return _mat4_to_cols_array(h.get_effective_world_matrix(obj))


def target(context):
    obj = h.get_editing_context_object(context)
    return obj, h.ensure_sketch_context(obj)


class EditOnly:
    @classmethod
    def poll(cls, context):
        obj = h.get_editing_context_object(context)
        return obj is not None and not h.is_sketch_group_locked(obj)


class SKETCH_OT_resize_entity(EditOnly, bpy.types.Operator):
    bl_idname = "sketch_mode.resize_entity"
    bl_label = "Editar medida"
    bl_options = {'REGISTER', 'UNDO'}

    value: bpy.props.FloatProperty(name="Longitud (m)", min=0.000001, precision=6)
    segments: bpy.props.IntProperty(name="Segmentos", min=0, max=512, default=0)
    curve: bpy.props.BoolProperty(options={'HIDDEN'})
    by_length: bpy.props.BoolProperty(options={'HIDDEN'})

    def invoke(self, context, event):
        obj, cid = target(context)
        length, _, _, arc, editable = h.KERNEL.entity_info(cid, matrix(obj))
        if not editable:
            return {'CANCELLED'}
        self.curve = bool(arc)
        self.value = arc[0] if arc and not self.by_length else length
        self.segments = arc[1] if arc else 0
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        self.layout.prop(self, "value", text="Radio (m)" if self.curve and not self.by_length else "Longitud (m)")
        if self.curve:
            self.layout.prop(self, "segments")

    def execute(self, context):
        obj, cid = target(context)
        try:
            h.KERNEL.resize_entity(cid, matrix(obj), self.value, self.segments, self.by_length)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        h.sync_rust_to_blender_mesh(obj, cid)
        return {'FINISHED'}


class SKETCH_OT_recalculate_normals(EditOnly, bpy.types.Operator):
    """Orienta los componentes seleccionados o todo el grupo abierto si no hay selección"""
    bl_idname = "sketch_mode.recalculate_normals"
    bl_label = "Recalcular normales"
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return (not context.area or context.area.type == 'VIEW_3D') and super().poll(context)

    def execute(self, context):
        obj, cid = target(context)
        if any(h.is_sketch_group(o) and o != obj for o in context.selected_objects):
            self.report({'WARNING'}, "Entra al subgrupo para recalcular sus normales")
            return {'CANCELLED'}
        changed, closed, opened, skipped = h.KERNEL.recalculate_normals(cid)
        if changed:
            h.sync_rust_to_blender_mesh(obj, cid)
            h.save_edit_history(context)
        msg = f"{changed} caras corregidas · {closed} sólidos"
        if opened:
            msg += f" · {opened} superficies abiertas orientadas por referencia"
        if skipped:
            msg += f" · {skipped} componentes ambiguos sin modificar"
        if not (closed or opened or skipped):
            msg = "No hay caras en el grupo o en la selección"
        self.report({'WARNING'} if skipped else {'INFO'}, msg)
        return {'FINISHED'} if changed else {'CANCELLED'}


def bevel_pick(context, mx, my):
    obj = h.get_editing_context_object(context)
    region, rv = context.region, context.region_data
    if not obj or not region or not rv or h.is_sketch_group_locked(obj):
        return None
    cid = h.ensure_sketch_context(obj)
    world = h.get_effective_world_matrix(obj)
    xy = (mx, my)
    kind, eid = h.KERNEL.pick_element_at(
        cid, list(view3d_utils.region_2d_to_origin_3d(region, rv, xy)),
        list(view3d_utils.region_2d_to_vector_3d(region, rv, xy)),
        _mat4_to_cols_array(rv.perspective_matrix), _mat4_to_cols_array(world),
        [region.width, region.height], list(xy), 12., context.scene.sketch_snaps.edit_hidden)
    if kind == "EDGE":
        ends = h.KERNEL.get_edge_endpoints(cid, eid)
        if ends:
            return eid, [world @ Vector(p) for p in ends]
    return None


def bevel_step(size, delta_x, units_per_pixel, fine):
    return max(.000002, size + delta_x * units_per_pixel * (.1 if fine else 1.))


def bevel_segments(segments, direction):
    return max(1, min(64, segments + direction))


class SKETCH_OT_bevel_edges(EditOnly, bpy.types.Operator):
    """Una arista prismática o varias independientes. Un segmento bisela y varios redondean"""
    bl_idname = "sketch_mode.bevel_edges"
    bl_label = "Bisel / Redondeo"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    size: bpy.props.FloatProperty(name="Ancho o radio (m)", default=.05, min=.000001, precision=6)
    segments: bpy.props.IntProperty(name="Segmentos", default=1, min=1, max=64)

    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def draw(self, context):
        self.layout.prop(self, "size", text="Radio (m)" if self.segments > 1 else "Ancho (m)")
        self.layout.prop(self, "segments")

    def _apply(self, obj, cid, params):
        h.KERNEL.bevel_edges(cid, matrix(obj), self.size, self.segments, False)
        if params.get("picked"):
            h.KERNEL.clear_selection(cid)

    def execute(self, context):
        if not self.operation_source:
            obj, cid = target(context)
            self.operation_source = source(obj, cid)
        return replay(self, context, type(self)._apply)

    def _preview(self, context):
        obj, cid = target(context)
        value = self.size
        segments = self.segments
        error = ""
        if self.buf:
            if self.edit_segments:
                if self.buf.isdigit() and 1 <= int(self.buf) <= 64:
                    segments = int(self.buf)
                else:
                    error = "Usa de 1 a 64 segmentos"
            else:
                value = parse_vcb_length_meters(self.buf)
                if not value or not math.isfinite(value) or value <= 0:
                    error = "Usa de 1 a 64 segmentos" if self.buf.endswith("s") else "Revisa el bisel"
        self.pending_size, self.pending_segments = value, segments
        self.input_error = error
        OVERLAY_STATE.measure_error = error
        label = "Radio" if segments > 1 else "Ancho"
        field = "Segmentos" if self.edit_segments else label
        amount = f"{value or self.size:.5g} m"
        count = str(segments)
        OVERLAY_STATE.measurement = (field, f"{amount} · {count} seg.")
        OVERLAY_STATE.typed_prompt = field
        OVERLAY_STATE.typed_buffer = self.buf
        if self.edit_segments:
            count = f"[{self.buf or count}]"
        else:
            amount = f"[{self.buf or amount}]"
        msg = (f"{label} {amount} · Segmentos {count}  |  "
               "Tab Segmentos · Shift+Tab Ancho · Rueda o 6s · Enter Aplicar · Esc Cancelar")
        if error:
            msg = f"{field} [{self.buf}] · {error} · Retroceso para corregir"
        OVERLAY_STATE.extra_3d_batches = []
        if not error:
            try:
                lines = h.KERNEL.bevel_edges(cid, matrix(obj), value, segments, True)
                world = h.get_effective_world_matrix(obj)
                OVERLAY_STATE.extra_3d_batches = [([world @ Vector(p) for p in lines], (.04, .66, 1., 1.), 2.5)]
            except ValueError as exc:
                OVERLAY_STATE.measure_error = "Bisel no válido"
                msg = f"{label} {amount} · Segmentos {count}  |  {exc}  |  Tab · Shift+Tab · Esc"
        context.area.header_text_set(msg)
        context.area.tag_redraw()

    def invoke(self, context, event):
        if not context.area or context.area.type != 'VIEW_3D' or OVERLAY_STATE.modal_active:
            return {'CANCELLED'}
        obj, cid = target(context)
        self.previous = None
        faces, edges = h.KERNEL.get_selection_snapshot(cid)
        xy = (event.mouse_region_x, event.mouse_region_y)
        if not edges:
            picked = bevel_pick(context, *xy)
            if not picked:
                self.report({'INFO'}, "Haz clic en una arista recta o selecciónala antes de usar Bevel")
                return {'CANCELLED'}
            self.previous = (faces, edges, h.KERNEL.get_selected_vertices(cid))
            edges = [picked[0]]
            h.KERNEL.restore_selection_snapshot(cid, [], edges, [])
        self.owner_tool = get_active_sketch_tool_id(context)
        self.last_x = event.mouse_x
        self.units_per_pixel = .001
        ends = h.KERNEL.get_edge_endpoints(cid, edges[0])
        if ends and context.region_data and context.region.type == 'WINDOW':
            depth = h.get_effective_world_matrix(obj) @ ((Vector(ends[0]) + Vector(ends[1])) * .5)
            def point(x):
                return view3d_utils.region_2d_to_location_3d(context.region, context.region_data, (x, xy[1]), depth)
            self.units_per_pixel = max(1e-8, (point(xy[0]+1) - point(xy[0])).length * .25)
        self.operation_source = source(obj, cid, picked=self.previous is not None)
        self.token = (obj.as_pointer(), cid, h.KERNEL.context_revision(cid), h.KERNEL.get_selection_snapshot(cid))
        self.buf = ""
        self.edit_segments = False
        self.size_locked = False
        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        OVERLAY_STATE.track_measurement(context, event)
        set_overlay_cursor(context, *xy, tool_key="BEVEL")
        self._preview(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        if self.previous is not None:
            _, cid, rev, selection = self.token
            if (h.KERNEL.has_context(cid) and h.KERNEL.context_revision(cid) == rev
                    and h.KERNEL.get_selection_snapshot(cid) == selection):
                h.KERNEL.restore_selection_snapshot(cid, *self.previous)
            self.previous = None
        OVERLAY_STATE.clear()
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            OVERLAY_STATE.track_measurement(context, event)
        if (event.type in {'ESC', 'RIGHTMOUSE'} or not self.poll(context) or not context.area
                or get_active_sketch_tool_id(context) != self.owner_tool):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type == 'MIDDLEMOUSE':
            self.last_x = event.mouse_x
            return {'PASS_THROUGH'}
        if event.type != 'MOUSEMOVE' and event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        obj, cid = target(context)
        if self.token != (obj.as_pointer(), cid, h.KERNEL.context_revision(cid), h.KERNEL.get_selection_snapshot(cid)):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type == 'MOUSEMOVE':
            dx = event.mouse_x - self.last_x
            self.last_x = event.mouse_x
            set_overlay_cursor(context, event.mouse_region_x, event.mouse_region_y, tool_key="BEVEL")
            if self.buf or self.edit_segments or self.size_locked or dx == 0:
                context.area.tag_redraw()
                return {'RUNNING_MODAL'}
            self.size = bevel_step(self.size, dx, self.units_per_pixel, event.shift)
        elif event.type == 'TAB':
            if self.input_error or self.edit_segments == (not event.shift):
                return {'RUNNING_MODAL'}
            if not self.edit_segments:
                self.size_locked = self.size_locked or bool(self.buf)
            self.size = self.pending_size
            self.segments = self.pending_segments
            self.edit_segments = not event.shift
            self.buf = ""
            self.last_x = event.mouse_x
        elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            if self.edit_segments:
                self.segments = self.pending_segments
                self.buf = ""
            self.segments = bevel_segments(self.segments, 1 if event.type == 'WHEELUPMOUSE' else -1)
        elif event.type == 'S' and self.buf.isdigit():
            if 1 <= int(self.buf) <= 64:
                self.segments = int(self.buf)
                self.buf = ""
            else:
                self.buf += 's' 
        elif event.type == 'BACK_SPACE':
            self.buf = self.buf[:-1]
            if not self.buf and not self.edit_segments:
                self.size_locked = False
        elif event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER'}:
            if self.input_error or not OVERLAY_STATE.extra_3d_batches:
                self.report({'WARNING'}, "Revisa la selección y la medida del bisel")
                return {'RUNNING_MODAL'}
            self.size = self.pending_size
            self.segments = self.pending_segments
            result = self.execute(context)
            self.cancel(context)
            return result
        else:
            ch = vcb_length_char_from_event(event, self.buf, self.edit_segments)
            if not ch or len(self.buf) >= 40:
                return {'RUNNING_MODAL'}
            self.buf += ch
        self._preview(context)
        return {'RUNNING_MODAL'}


class SKETCH_OT_edit_dimension(EditOnly, bpy.types.Operator):
    bl_idname = "sketch_mode.edit_dimension"
    bl_label = "Editar cota"
    bl_options = {'UNDO'}

    index: bpy.props.IntProperty(min=0, options={'HIDDEN'})
    action: bpy.props.EnumProperty(items=[('EDIT', "Editar", ""), ('SELECT', "Seleccionar", ""),
                                          ('DELETE', "Borrar", "")], options={'HIDDEN'})
    offset: bpy.props.FloatVectorProperty(name="Separación local", subtype='TRANSLATION', precision=5)
    text: bpy.props.StringProperty(name="Texto", description="Vacío para medir, usa <> para insertar la medida")
    unit: bpy.props.EnumProperty(name="Unidad", items=[(k, k, "") for k in UNITS])
    decimals: bpy.props.IntProperty(name="Decimales", default=3, min=0, max=6)

    def invoke(self, context, event):
        if self.action != 'EDIT':
            return self.execute(context)
        obj, cid = target(context)
        dims = h.KERNEL.export_dimensions(cid)
        if self.index >= len(dims):
            return {'CANCELLED'}
        self.offset = dims[self.index][2]
        for key, value in styles(obj.data, len(dims))[self.index].items():
            setattr(self, key, value)
        return context.window_manager.invoke_props_dialog(self, width=330)

    def draw(self, context):
        for prop in ("offset", "text", "unit", "decimals"):
            self.layout.prop(self, prop)
        self.layout.label(text="Ejemplo de texto  ·  Altura <>")

    def execute(self, context):
        obj, cid = target(context)
        dims = h.KERNEL.export_dimensions(cid)
        if self.index >= len(dims):
            return {'CANCELLED'}
        selected = self.index
        if self.action != 'SELECT':
            data = styles(obj.data, len(dims))
            if self.action == 'DELETE':
                h.KERNEL.remove_dimension(cid, self.index)
                data.pop(self.index)
                selected = -1
            else:
                h.KERNEL.move_dimension(cid, self.index, self.offset)
                data[self.index] = dict(text=self.text, unit=self.unit, decimals=self.decimals)
            obj.data[STYLES] = json.dumps(data, ensure_ascii=False)
            h.sync_rust_to_blender_mesh(obj, cid)
        obj.data["sketch_dimension_selected"] = selected
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


class SKETCH_OT_make_faces(EditOnly, bpy.types.Operator):
    """Previsualiza caras en contornos seleccionados. C permite cerrar separaciones y H incluye huecos"""
    bl_idname = "sketch_mode.make_faces"
    bl_label = "Crear caras · Make Face"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    close_gaps: bpy.props.BoolProperty(name="Cerrar separaciones", options={'SKIP_SAVE'})
    tolerance_mm: bpy.props.FloatProperty(name="Máximo (mm)", default=1., min=0.,
                                          max=100., precision=3, options={'SKIP_SAVE'})
    fill_holes: bpy.props.BoolProperty(name="Rellenar huecos interiores seleccionados", options={'SKIP_SAVE'})
    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and (not context.area or context.area.type == 'VIEW_3D')
                and super().poll(context))

    def draw(self, context):
        self.layout.prop(self, "close_gaps")
        if self.close_gaps:
            self.layout.prop(self, "tolerance_mm")
        self.layout.prop(self, "fill_holes")

    def _compute(self, obj, cid, preview):
        tolerance = self.tolerance_mm / 1000. if self.close_gaps else 0.
        return h.KERNEL.make_faces(cid, matrix(obj), tolerance, self.fill_holes,
                                   preview, h.displayed_clip_planes(obj) if preview else [])

    def _apply(self, obj, cid, params):
        count, _, _, bridges, *_ = self._compute(obj, cid, False)
        if not count:
            raise ValueError("No hay caras nuevas con estos parámetros")
        self.created = count
        self.bridges = bridges

    def execute(self, context):
        if not self.operation_source:
            self.operation_source = source(*target(context))
        result = replay(self, context, type(self)._apply)
        if 'FINISHED' in result:
            h.save_edit_history(context)
            self.report({'INFO'}, f"Caras creadas · {self.created}    Cierres · {self.bridges}")
        return result

    def _preview(self, context):
        obj, cid = target(context)
        world = h.get_effective_world_matrix(obj)
        state = OVERLAY_STATE
        state.extra_3d_batches = []
        state.extra_3d_tris = []
        state.extra_2d_markers = []
        self.ready = False
        blue = (.08, .75, 1., 1.)
        orange = (1., .54, .08, 1.)
        red = (1., .18, .12, 1.)
        green = (.25, 1., .42, 1.)
        def points(data):
            return [world @ Vector(p) for p in data]
        try:
            if self.buf and not 0. < float(self.buf) <= 100.:
                raise ValueError("Indica un límite entre 0 y 100 mm, mayor que cero")
            count, already, holes, closed, tris, keep, bad, ends, joins, invalid = self._compute(obj, cid, True)
            if tris:
                state.extra_3d_tris = [(points(tris), (*blue[:3], .46))]
            for lines, color in ((keep, orange), (bad, red), (joins, green)):
                if lines:
                    state.extra_3d_batches.append((points(lines), color, 3.5))
            state.extra_2d_markers = [(p, "CIRCLE", red, 6.) for p in points(ends)]
            state.extra_2d_markers.extend((p, "DIAMOND", green, 5.) for p in points(joins))
            self.ready = bool(count and tris)
            info = [(f"Caras nuevas · {count}     Existentes · {already}     Cierres · {closed}", blue)]
            if holes:
                info.append((f"Huecos protegidos · {holes}   [H] Incluir", orange))
            if invalid:
                info.append((f"Contornos sin plano válido · {invalid}   Revisa alturas y cruces", red))
            if ends:
                info.append((f"Extremos abiertos · {len(ends)}   [C] Probar cierre", red))
            elif bad and not invalid:
                info.append(("Aristas sin contorno completo en rojo", red))
            if count and not tris:
                info.append(("Caras fuera del corte. Desactiva el corte antes de confirmar", orange))
            elif count and h.displayed_clip_planes(obj):
                info.append(("Corte activo · Se crearán caras completas, incluso fuera de la vista", orange))
            if obj.data.users > 1:
                info.append((f"La edición afecta a {obj.data.users} instancias", orange))
        except ValueError as exc:
            info = [(str(exc) if self.buf != "." else "Completa la medida en mm", red)]
        state.face_feedback = info
        limit = self.buf or f"{self.tolerance_mm:g}"
        gap = f"{limit} mm" if self.close_gaps else "No"
        hole = "Rellenar" if self.fill_holes else "Proteger"
        context.area.header_text_set(
            f"Make Face   [C] Cerrar · {gap}   Escribe mm   [H] Huecos · {hole}   Enter Aplicar   Esc Cancelar")
        context.area.tag_redraw()

    def invoke(self, context, event):
        if not context.area or OVERLAY_STATE.modal_active:
            return {'CANCELLED'}
        obj, cid = target(context)
        if h.KERNEL.selection_counts(cid)[1] < 2:
            self.report({'INFO'}, "Selecciona las aristas que delimitan las caras")
            return {'CANCELLED'}
        self.owner = (obj.as_pointer(), cid, h.KERNEL.context_revision(cid), get_active_sketch_tool_id(context))
        self.operation_source = source(obj, cid)
        self.buf = ""
        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._preview(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        OVERLAY_STATE.clear()
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        from .operators.input import DIGIT_KEY_MAP, NAVIGATION_EVENTS
        if not context.area or not self.poll(context) or event.type in {'ESC', 'RIGHTMOUSE'}:
            self.cancel(context)
            return {'CANCELLED'}
        obj, cid = target(context)
        if self.owner != (obj.as_pointer(), cid, h.KERNEL.context_revision(cid), get_active_sketch_tool_id(context)):
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in NAVIGATION_EVENTS:
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'LEFTMOUSE'}:
            if not self.ready:
                self.report({'INFO'}, "No hay caras visibles para crear. Ajusta las opciones o pulsa Esc")
                return {'RUNNING_MODAL'}
            self.cancel(context)
            if self.operation_source != source(obj, cid):
                self.report({'WARNING'}, "Cambió la selección o la geometría. Vuelve a iniciar Make Face")
                return {'CANCELLED'}
            return self.execute(context)
        if event.type == 'H':
            self.fill_holes = not self.fill_holes
        elif event.type == 'C':
            if self.buf and (self.buf == "." or not 0. < float(self.buf) <= 100.):
                self.tolerance_mm = 1.
            self.close_gaps = not self.close_gaps
            self.buf = ""
        elif event.type == 'BACK_SPACE' or event.type in DIGIT_KEY_MAP or event.type == 'COMMA':
            ch = DIGIT_KEY_MAP.get(event.type, '.')
            if event.type == 'BACK_SPACE':
                self.buf = self.buf[:-1]
            elif ch != '-' and not (ch == '.' and '.' in self.buf) and len(self.buf) < 9:
                self.buf += ch
            self.close_gaps = bool(self.buf)
            self.tolerance_mm = float(self.buf) if self.buf not in {"", "."} else 1.
        else:
            return {'RUNNING_MODAL'}
        self._preview(context)
        return {'RUNNING_MODAL'}


class SKETCH_OT_clean_up(EditOnly, bpy.types.Operator):
    """Revisa geometría y elige las correcciones antes de aplicarlas con Enter"""
    bl_idname = "sketch_mode.clean_up"
    bl_label = "Limpiar geometría · Clean Up"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    selected_only: bpy.props.BoolProperty(name="Solo selección", options={'SKIP_SAVE'})
    duplicates: bpy.props.BoolProperty(name="Quitar duplicados y líneas casi coincidentes", options={'SKIP_SAVE'})
    degenerate: bpy.props.BoolProperty(name="Quitar caras degeneradas", options={'SKIP_SAVE'})
    tiny: bpy.props.BoolProperty(name="Quitar caras válidas de hasta 1 mm²", options={'SKIP_SAVE'})
    gaps: bpy.props.BoolProperty(name="Conectar extremos próximos", options={'SKIP_SAVE'})
    shared: bpy.props.BoolProperty(name="Aplicar a las instancias vinculadas", options={'SKIP_SAVE'})
    tolerance_mm: bpy.props.FloatProperty(name="Distancia (mm)", default=1., min=.001, max=100.,
                                          precision=3, options={'SKIP_SAVE'})
    operation_source: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and (not context.area or context.area.type == 'VIEW_3D')
                and super().poll(context))

    def draw(self, context):
        for prop in ('selected_only', 'tolerance_mm', 'duplicates', 'degenerate', 'tiny', 'gaps'):
            self.layout.prop(self, prop)
        obj = h.get_editing_context_object(context)
        if obj and obj.data.users > 1:
            self.layout.prop(self, 'shared')

    def _compute(self, obj, cid, preview):
        return h.KERNEL.clean_up(cid, matrix(obj), self.tolerance_mm / 1000.,
                                 self.selected_only, self.duplicates, self.degenerate,
                                 self.tiny, self.gaps, preview,
                                 h.displayed_clip_planes(obj) if preview else [])

    def _apply(self, obj, cid, params):
        if obj.data.users > 1 and not self.shared:
            raise ValueError("Autoriza la edición de las instancias vinculadas")
        self.changed = self._compute(obj, cid, False)[0]["applied"]
        if not self.changed:
            raise ValueError("No hay correcciones activas para este alcance")

    def execute(self, context):
        if not self.operation_source:
            self.operation_source = source(*target(context))
        result = replay(self, context, type(self)._apply)
        if 'FINISHED' in result:
            h.save_edit_history(context)
            result_text = "1 corrección aplicada" if self.changed == 1 else f"{self.changed} correcciones aplicadas"
            self.report({'INFO'}, f"Clean Up · {result_text}")
        return result

    def _preview(self, context):
        obj, cid = target(context)
        world = h.get_effective_world_matrix(obj)
        state = OVERLAY_STATE
        state.extra_3d_batches = []
        state.extra_2d_markers = []
        self.ready = False
        blue, white = (.28, .83, 1., 1.), (.94, .96, 1., 1.)
        red, orange = (1., .28, .2, 1.), (1., .65, .2, 1.)
        violet, green = (.86, .56, 1., 1.), (.27, 1., .55, 1.)
        scope = "Selección" if self.selected_only else "Grupo abierto"
        mm = self.buf or f"{self.tolerance_mm:g}"
        info = [(f"Clean Up     [S] {scope}     {mm} mm", blue)]

        def points(data):
            return [world @ Vector(p) for p in data]

        try:
            if self.buf and (self.buf == "." or not .001 <= float(self.buf) <= 100.):
                raise ValueError("Escribe una distancia entre 0,001 y 100 mm")
            c, dup, deg, small, gaps, ends = self._compute(obj, cid, True)
            for key, prop, label, lines, color in (
                ('D', 'duplicates', 'Duplicados y líneas casi iguales', dup, violet),
                ('F', 'degenerate', 'Caras degeneradas', deg, red),
                ('M', 'tiny', 'Caras válidas de hasta 1 mm²', small, orange),
                ('G', 'gaps', 'Conectar extremos', gaps, green),
            ):
                enabled = getattr(self, prop)
                mark = "Sí" if enabled else "No"
                info.append((f"[{key}] {mark:3}   {label} · {c[prop]}", color if c[prop] else white))
                if lines:
                    pts = points(lines)
                    state.extra_3d_batches.append((pts, color, 4. if enabled else 2.))
                    if key == 'G':
                        state.extra_2d_markers.extend((p, "DIAMOND", color, 6.) for p in pts[:256])
                    elif key in {'F', 'M'}:
                        # A marker remains visible even when the face is smaller than a pixel.
                        state.extra_2d_markers.extend((p, "SQUARE", color, 4.) for p in pts[:256:2])
            state.extra_2d_markers.extend((p, "CIRCLE", orange, 4.) for p in points(ends[:256]))
            info.append((f"Aristas sueltas · {c['loose']}    Extremos sin par · {c['open']}", white))
            if c['protected']:
                info.append((f"Caras protegidas · {c['protected']}", orange))
            if c['blocked']:
                info.append(("Cierres bloqueados para conservar las superficies", orange))
            if h.displayed_clip_planes(obj):
                info.append(("Corte activo · El análisis incluye las zonas fuera del corte", orange))
            self.ready = bool(c["applied"])
            if obj.data.users > 1:
                status = "Sí" if self.shared else "No"
                info.append((f"[I] {status}   Editar las {obj.data.users} instancias vinculadas", orange))
                self.ready &= self.shared
            if self.ready:
                noun = "corrección" if c["applied"] == 1 else "correcciones"
                info.append((f"Enter · Aplicar {c['applied']} {noun}", green))
            elif not any(c[prop] for prop in ('duplicates', 'degenerate', 'tiny', 'gaps')):
                info.append(("Sin correcciones disponibles · Esc para salir", blue))
            elif not c['applied']:
                info.append(("Elige una corrección con D, F, M o G", blue))
        except ValueError as exc:
            info.append((str(exc), red))
        state.cleanup_feedback = info
        context.area.header_text_set(
            f"Clean Up    [S] {scope}    Escribe mm · {mm}    Enter Aplicar    Esc Cancelar")
        context.area.tag_redraw()

    def invoke(self, context, event):
        if not context.area or OVERLAY_STATE.modal_active:
            return {'CANCELLED'}
        obj, cid = target(context)
        self.selected_only = bool(any(h.KERNEL.selection_counts(cid)) or h.KERNEL.get_selected_vertices(cid))
        self.owner = self._identity(context, obj, cid)
        self.operation_source = source(obj, cid)
        self.buf = ""
        OVERLAY_STATE.clear()
        OVERLAY_STATE.modal_active = True
        self._preview(context)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _identity(self, context, obj, cid):
        return (obj.as_pointer(), obj.data.as_pointer(), obj.data.users, cid,
                h.KERNEL.context_revision(cid), get_active_sketch_tool_id(context))

    def cancel(self, context):
        OVERLAY_STATE.clear()
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        from .operators.input import DIGIT_KEY_MAP, NAVIGATION_EVENTS
        if not context.area or not self.poll(context) or event.type in {'ESC', 'RIGHTMOUSE'}:
            self.cancel(context)
            return {'CANCELLED'}
        obj, cid = target(context)
        if self.owner != self._identity(context, obj, cid) or not OVERLAY_STATE.modal_active:
            self.cancel(context)
            return {'CANCELLED'}
        if event.type in NAVIGATION_EVENTS:
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER'}:
            if not self.ready:
                return {'RUNNING_MODAL'}
            self.cancel(context)
            if self.operation_source != source(obj, cid):
                self.report({'WARNING'}, "Cambió la selección o el grupo. Abre Clean Up de nuevo")
                return {'CANCELLED'}
            return self.execute(context)
        toggles = {'D': 'duplicates', 'F': 'degenerate', 'M': 'tiny', 'G': 'gaps',
                   'I': 'shared', 'S': 'selected_only'}
        if event.type in toggles:
            if event.is_repeat:
                return {'RUNNING_MODAL'}
            prop = toggles[event.type]
            if prop == 'selected_only':
                if not any(h.KERNEL.selection_counts(cid)) and not h.KERNEL.get_selected_vertices(cid):
                    self.report({'INFO'}, "Sin selección se analiza únicamente el grupo abierto")
                    return {'RUNNING_MODAL'}
                self.duplicates = self.degenerate = self.tiny = self.gaps = self.shared = False
            setattr(self, prop, not getattr(self, prop))
        elif event.type == 'BACK_SPACE' or event.type in DIGIT_KEY_MAP or event.type == 'COMMA':
            ch = DIGIT_KEY_MAP.get(event.type, '.')
            if event.type == 'BACK_SPACE':
                self.buf = self.buf[:-1]
            elif ch != '-' and not (ch == '.' and '.' in self.buf) and len(self.buf) < 9:
                self.buf += ch
            self.tolerance_mm = float(self.buf) if self.buf not in {"", "."} else 1.
        else:
            return {'RUNNING_MODAL'}
        self._preview(context)
        return {'RUNNING_MODAL'}


ENTITY_CLASSES = (SKETCH_OT_clean_up, SKETCH_OT_make_faces, SKETCH_OT_recalculate_normals, SKETCH_OT_resize_entity, SKETCH_OT_bevel_edges, SKETCH_OT_edit_dimension)


def draw_entity_info(layout, context, obj):
    box = layout.box()
    box.label(text="Entity Info", icon='INFO')
    cid = h.ensure_sketch_context(obj)
    faces, edges = h.KERNEL.get_selection_snapshot(cid)
    length, area, slots, arc, editable = h.KERNEL.entity_info(cid, matrix(obj))
    if edges:
        box.label(text=f"Longitud  {length:.5f} m")
        if arc:
            box.label(text=f"Radio  {arc[0]:.5f} m  ·  {arc[1]} segmentos")
        if editable:
            row = box.row(align=True)
            row.operator("sketch_mode.resize_entity", text="Editar longitud").by_length = True
            if arc:
                row.operator("sketch_mode.resize_entity", text="Radio y segmentos").by_length = False
        if not arc:
            box.operator("sketch_mode.bevel_edges", icon='MOD_BEVEL')
    if faces:
        box.label(text=f"Área  {area:.5f} m²  ·  {len(faces)} caras")
        slot = slots[0] if len(slots) == 1 else 0
        mat = obj.data.materials[slot] if 0 < slot < len(obj.data.materials) else None
        box.label(text="Material  " + ("Varios" if len(slots) > 1 else mat.name if mat else "Sin pintar"))
        row = box.row(align=True)
        row.prop(context.scene.sketch_snaps, "active_paint_material", text="")
        row.operator_context = 'EXEC_DEFAULT'
        row.operator("sketch_mode.paint_bucket", text="Aplicar")
    if not edges and not faces:
        box.label(text="Selecciona una arista o cara")
    summary = get_group_solid_summary(obj)
    solid, volume, _ = summary
    if solid:
        box.label(text=f"Volumen del grupo  {volume:.5f} m³")
    box.prop(context.scene.sketch_snaps, "inspect_normals", toggle=True, icon='NORMALS_FACE')
    dims = h.KERNEL.export_dimensions(cid)
    if dims:
        box.label(text=f"Cotas  ·  {len(dims)}")
        for i, style in enumerate(styles(obj.data, len(dims))):
            row = box.row(align=True)
            active = obj.data.get("sketch_dimension_selected", -1) == i
            for action, icon, text in [('SELECT', 'DRIVER_DISTANCE', style["text"] or f"Cota {i + 1}"),
                                       ('EDIT', 'GREASEPENCIL', ''), ('DELETE', 'X', '')]:
                op = row.operator("sketch_mode.edit_dimension", text=text, icon=icon, depress=active and action == 'SELECT')
                op.index = i
                op.action = action
    return summary
