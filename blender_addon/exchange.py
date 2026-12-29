"""Selectores de archivos. La conversión de geometría se hace en Rust."""
from pathlib import Path
import os
from tempfile import NamedTemporaryFile

import bpy
from bpy_extras.io_utils import ExportHelper, ImportHelper
from mathutils import Matrix

from . import hierarchy as h
from .entity_info import EditOnly, matrix


class SKETCH_OT_import_cad(EditOnly, bpy.types.Operator, ImportHelper):
    """Importar geometría OBJ o líneas DXF XY dentro del grupo abierto"""
    bl_idname = "sketch_mode.import_cad"
    bl_label = "Importar OBJ / DXF"
    bl_options = {'UNDO'}
    filter_glob: bpy.props.StringProperty(default="*.obj;*.dxf", options={'HIDDEN'})

    def execute(self, context):
        parent = h.get_editing_context_object(context)
        path = Path(bpy.path.abspath(self.filepath))
        try:
            if path.suffix.lower() not in {".obj", ".dxf"} or not path.is_file():
                raise ValueError("Selecciona un OBJ o DXF ASCII")
            if path.stat().st_size > 16 * 1024**2:
                raise ValueError("El archivo supera los 16 MiB")
            inverse = h.get_effective_world_matrix(parent).inverted()
            cid = h.KERNEL.import_geometry(path.suffix[1:].upper(), path.read_text(encoding="utf-8-sig"))
        except (ValueError, OSError) as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        obj = h.create_sketch_group_object(context, path.stem, cid, parent_obj=parent)
        obj.matrix_parent_inverse = inverse
        obj.matrix_basis = Matrix.Identity(4)
        context.view_layer.update()
        h.refresh_all_section_clipped_meshes()
        return {'FINISHED'}


class SKETCH_OT_export_cad(EditOnly, bpy.types.Operator, ExportHelper):
    """Exportar la geometría propia del grupo abierto en coordenadas mundiales"""
    bl_idname = "sketch_mode.export_cad"
    bl_label = "Exportar grupo"
    format: bpy.props.EnumProperty(items=[('OBJ', "OBJ", ""), ('DXF', "DXF", "")], options={'HIDDEN'})
    filter_glob: bpy.props.StringProperty(default="*.obj;*.dxf", options={'HIDDEN'})

    @property
    def filename_ext(self):
        return "." + self.format.lower()

    def invoke(self, context, event):
        obj = h.get_editing_context_object(context)
        self.filepath = bpy.path.clean_name(obj.name) + self.filename_ext
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        obj = h.get_editing_context_object(context)
        planes = h.get_local_clip_planes_for_object(obj) if self.format == 'DXF' else []
        if len(planes) > 1:
            self.report({'WARNING'}, "Deja un solo plano de corte activo")
            return {'CANCELLED'}
        path = Path(bpy.path.abspath(self.filepath))
        temp = None
        try:
            if path.suffix.lower() != self.filename_ext:
                raise ValueError("Comprueba la extensión " + self.filename_ext)
            data = h.KERNEL.export_geometry(h.ensure_sketch_context(obj), self.format, matrix(obj),
                                            planes[0] if planes else None)
            with NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as output:
                temp = Path(output.name)
                output.write(data)
            os.replace(temp, path)
        except (OSError, ValueError) as exc:
            if temp:
                temp.unlink(missing_ok=True)
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def draw_exchange(box):
    row = box.row(align=True)
    row.operator("sketch_mode.import_cad", text="Importar", icon='IMPORT')
    row.operator("sketch_mode.export_cad", text="OBJ", icon='EXPORT').format = 'OBJ'
    row.operator("sketch_mode.export_cad", text="DXF", icon='EXPORT').format = 'DXF'


EXCHANGE_CLASSES = (SKETCH_OT_import_cad, SKETCH_OT_export_cad)
