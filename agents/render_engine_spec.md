# BlendSketch — Especificación Técnica para Motores de Render (`render_engine_spec.md`)

> **Audiencia:** Implementación o depuración de un `bpy.types.RenderEngine` personalizado compatible con la geometría, aristas CAD, materiales, UVs, cortes de sección, sombreado y overlays de **BlendSketch — SketchMode CAD Engine (`v1.6.0+`)**.  
> **Fuentes exactas del contrato:** [`hierarchy.py`](../blender_addon/hierarchy.py), [`viewport_overlay.py`](../blender_addon/viewport_overlay.py), [`tools_toolbar.py`](../blender_addon/tools_toolbar.py) y [`topology.rs`](../rust_core/src/topology.rs).

---

## 1. Resumen del Problema (Por qué se ve bien en Workbench y falla en un `RenderEngine` propio)

BlendSketch no exporta mallas *subdivision-ready* ni cuadrángulos tradicionales: genera **mallas trianguladas no-manifold** acompañadas de atributos CAD y capas GPU dibujadas en tiempo real.

En **Workbench**, la geometría se ve limpia porque Blender combina automáticamente:
1. Los atributos nativos `sharp_edge` y `sharp_face` (o `mesh.shade_flat()`) al calcular las normales de esquina (`corner_normals`).
2. La desactivación del wireframe nativo (`obj.show_wire = False`) para ocultar las diagonales de triangulación.
3. Un **Z-buffer de hardware real** coincidente con `rv3d.perspective_matrix`, sobre el que [`viewport_overlay.py`](../blender_addon/viewport_overlay.py) superpone los cables CAD, la selección azul, las guías, el Bounding Box frontal y el velo oscuro de contexto en `POST_VIEW` con `depth_test_set('LESS_EQUAL')`.

Si un `RenderEngine` personalizado ignora `corner_normals`, activa *backface culling*, dibuja la malla completa como wireframe, omite escribir profundidad real o depende de `obj.color` sin leer el contrato de edición, la geometría se verá inflada, con diagonales visibles, huecos al orbitar u overlays desalineados.

---

## 2. Estructura de la Malla Exportada (`sync_rust_to_blender_mesh`)

En [`hierarchy.py`](../blender_addon/hierarchy.py), `sync_rust_to_blender_mesh()` sincroniza los buffers desde el kernel Rust hacia `obj.data` usando `foreach_set`:

- **Identificación de objetos BlendSketch:**
  - `obj.get("is_sketch_model", False)` (`bool`)
  - `obj.get("is_sketch_group", False)` (`bool`)
  - `mesh.get("is_sketch_mesh", False)` (`bool`)
  - `mesh.get("is_sketch_group", False)` (`bool`)
- **Topología exportada:**
  - Mallas **100% trianguladas** (`loop_total == 3` para todos los polígonos).
  - Puede contener geometría **no-manifold**: caras abiertas/sueltas, planos sin grosor, aristas compartidas por 0, 1, 2 o 3+ caras (uniones en "T") y huecos interiores conectados por puentes de triangulación marcados como `HIDDEN`.
- **Wireframe crudo desactivado:**
  - BlendSketch establece **`obj.show_wire = False`** de forma intencional para que el viewport nunca dibuje las diagonales internas de triangulación. Un motor propio **no** debe forzar el dibujo de todas las aristas `mesh.edges`.
- **Materiales por cara, UVs en escala real (`1 UV = 1 m`) y `Section Plane` (`v1.6.0+`):**
  - `mesh.polygons[i].material_index` apunta a `obj.data.materials[slot]`: el **slot `0`** está reservado para caras no pintadas individualmente (`Sketch_Default` o el material general asignado al `SketchGroup` cerrado), mientras que los **slots `>= 1`** corresponden a caras pintadas con `Paint Bucket`.
  - `mesh.uv_layers["UVMap"]` se exporta automáticamente con proyección planar ortonormal en metros reales (**1 unidad UV = 1 metro** sin deformación).
  - Cuando existe un **`SketchSectionPlane`** activo, BlendSketch recorta en vivo los triángulos de `obj.data` (`obj.get("blendsketch_section_clipped", False) == True`), por lo que tu `RenderEngine` renderiza cortes arquitectónicos automáticamente sin necesitar *clipping planes* especiales en sus shaders.

---

## 3. Normales y Sombreado (Flat por Defecto + Smooth Selectivo en Curvas)

BlendSketch mantiene **sombreado plano (`Flat`) por defecto** y suaviza únicamente las superficies curvas (cilindros, arcos, o aristas procesadas con *Soften / Smooth Edges*).

- **Cuando NO hay aristas `SOFT`** (`any((f & 1) != 0 for f in edge_flags) == False`):
  - Se ejecuta `mesh.shade_flat()`.
- **Cuando SÍ hay aristas `SOFT`** (Blender 4.2+ / 5.x):
  - **`sharp_edge`** (`BOOLEAN`, dominio `EDGE`):
    - `True` si `flag == 0` (`HARD`).
    - `False` para `SOFT`, `HIDDEN` o `USER_HIDDEN`.
  - **`sharp_face`** (`BOOLEAN`, dominio `FACE`):
    - `True` si **ninguna** de las 3 aristas del triángulo tiene el bit `SOFT` (`(f0 | f1 | f2) & 1 == 0`).
    - `False` si el triángulo toca al menos una arista `SOFT`.

### Regla Crítica de Normales para el `RenderEngine`
- **Leer siempre `mesh.corner_normals`** (normales por loop/esquina, que ya respetan `sharp_edge` y `sharp_face` y coinciden con Workbench).
- **NO usar `mesh.vertices[i].normal`**, porque promedia caras planas adyacentes a cilindros o arcos y produce el efecto "inflado/manchado".

### Doble Cara (*Two-Sided*) sin *Backface Culling*
- **Desactivar *backface culling*** en los objetos BlendSketch (hay losas delgadas, planos abiertos y caras individuales).
- Voltear la normal (`-N`) en caras traseras (`!gl_FrontFacing` o equivalente según el signo de `dot(N, view_dir)`).
- *(Opcional, estilo SketchUp)*: cuando el objeto no tenga un material asignado, diferenciar visualmente frente y dorso para facilitar la detección de normales invertidas:
  - **Cara frontal:** gris cálido claro, p. ej. `(0.92, 0.92, 0.90)`
  - **Cara trasera:** azul-grisáceo suave, p. ej. `(0.55, 0.62, 0.72)`

```python
# Ejemplo de lectura correcta de vértices y normales por loop en Blender 4.2+/5.x
mesh.calc_loop_triangles()
corner_normals = mesh.corner_normals  # Respeta mesh.shade_flat(), sharp_edge y sharp_face

for tri in mesh.loop_triangles:
    for loop_idx in tri.loops:
        v_idx = mesh.loops[loop_idx].vertex_index
        pos = mesh.vertices[v_idx].co
        normal = corner_normals[loop_idx].vector
        # Emitir vértice (pos, normal) sin descartar caras traseras
```

---

## 4. Aristas CAD y Atributos de Cara (`sketch_edge_flags` y `sketch_face_id`)

### A. Bitflags de aristas: `mesh.attributes["sketch_edge_flags"]`
- **Tipo:** `INT` | **Dominio:** `EDGE` (valores definidos en [`topology.rs`](../rust_core/src/topology.rs)).

| Valor | Constante | Significado | Cómo debe tratarlo el `RenderEngine` |
| :---: | :--- | :--- | :--- |
| `0` | `HARD` | Arista visible real / dibujada por el usuario | **Dibujar nítida** (color oscuro `(0.06, 0.07, 0.09, 0.96)`, grosor ~`1.5–1.75 px`). |
| `1` | `SOFT` | Costura suavizada en superficie curva | **No dibujar** como línea sólida (solo punteada si Rayos-X / geometría oculta está activo). |
| `2` | `HIDDEN` | Diagonal interna de triangulación o puente de hueco | **NUNCA dibujar** en ninguna vista normal. |
| `4` | `PROFILE` | Bandera reservada para silueta/perfil | Tratar como metadato de contorno/perfil (no es diagonal interna). |
| `8` | `USER_HIDDEN` | Arista ocultada manualmente con `Shift + Borrador` | **No dibujar** en vista normal (solo punteada en Rayos-X / geometría oculta). |

> **Nota sobre combinaciones de bits:** Evalúa los bits con máscara (`flag & 1`, `flag & 2`, `flag & 8`). Una arista se dibuja como línea CAD sólida únicamente cuando es `HARD` (sin `SOFT`, `HIDDEN` ni `USER_HIDDEN`).

### B. ID lógico de cara CAD: `mesh.attributes["sketch_face_id"]`
- **Tipo:** `INT` | **Dominio:** `FACE`.
- Identifica la **cara coplanar lógica** original en Rust antes de la triangulación.
- Varios triángulos con el mismo `sketch_face_id` pertenecen a la **misma cara plana/polígono**.
- Si tu `RenderEngine` ejecuta detección de bordes en espacio de pantalla (*screen-space edge detection*, *cavity*, *contour* o *ID-buffer outline*), **compara `sketch_face_id` (y no el índice de triángulo)** para evitar dibujar rayas falsas entre triángulos coplanares.

---

## 5. Interoperabilidad con Overlays `POST_VIEW` y Z-Buffer

[`viewport_overlay.py`](../blender_addon/viewport_overlay.py) registra dos manejadores globales sobre el Viewport 3D:
- **`POST_VIEW`** (`_draw_view3d_post_view`): dibuja el **velo oscuro GPU** sobre mallas externas, los **bordes CAD (`HARD`)**, las aristas `SOFT`/`USER_HIDDEN` punteadas (en `Alt+Z`), el **resaltado azul de selección**, las **guías infinitas**, los **ejes locales (`Sketch Axes`)** y el **Bounding Box frontal** de los `SketchGroup`.
- **`POST_PIXEL`** (`_draw_view3d_post_pixel`): dibuja marcadores 2D de snap, caja de selección y textos/VCB.

En `POST_VIEW`, BlendSketch usa:
- `gpu.state.depth_test_set('LESS_EQUAL')`
- `gpu.state.depth_mask_set(False)`
- *Depth bias* en espacio mundo respecto a `rv3d.perspective_matrix` (`0.9994` / `0.0008` para el velo oscuro, `0.9990` / `0.0015` para cables CAD, `0.9982` / `0.0028` para selección).

### Requisito para el `RenderEngine`
1. **Escribir profundidad real (`gl_FragDepth`) coincidente con `rv3d.perspective_matrix`** en el framebuffer del viewport al dibujar la imagen renderizada.
   - Si el motor dibuja un *fullscreen quad* 2D sin escribir `gl_FragDepth`, los overlays `POST_VIEW` quedarán completamente ocultos detrás del quad o atravesarán paredes sin oclusión.
2. Si por arquitectura el `RenderEngine` **no** puede escribir el depth buffer compatible con Blender, debe renderizar él mismo las líneas `HARD` (filtrando `sketch_edge_flags == 0`) y desactivar el trazo duplicado (o desactivar `scene.sketch_snaps.show_cad_edges` / el velo GPU) para no superponer líneas ni oscurecimientos dobles.

---

## 6. Contrato Nativo de Edición de Grupos, Aislamiento y Oscurecimiento

Cada vez que cambia el grupo abierto o las opciones de visibilidad, `refresh_scene_attenuation()` en [`hierarchy.py`](../blender_addon/hierarchy.py) actualiza estas propiedades personalizadas:

| Ubicación | Clave | Tipo | Valores / Significado |
| :--- | :--- | :--- | :--- |
| `scene` | `"blendsketch_edit_active"` | `bool` | `True` si hay un `SketchGroup` abierto para edición. |
| `scene` | `"blendsketch_edit_group"` | `str` | Nombre del `SketchGroup` abierto (`""` si ninguno). |
| `scene` | `"blendsketch_fade_enabled"` | `bool` | `True` si debe oscurecerse el resto de la escena (`edit_active and fade_rest_of_model and not hide_rest_of_model`). |
| `scene` | `"blendsketch_fade_strength"` | `float` | `0.0` cuando el atenuado está inactivo; entre `0.05` y `0.92` (por defecto `0.52`) según el deslizador **`N -> BlendSketch -> Oscuridad Resto`**. |
| `obj` | `"blendsketch_dimmed"` | `bool` | `True` en objetos geométricos **fuera** del grupo activo cuando el atenuado está activo (`False` dentro del grupo activo). La clave se elimina al salir del modo edición o desactivar el atenuado. |

### Reglas de Aislamiento (`Hide Rest of Model` / `Alt + H`)
- Cuando el usuario activa **Aislar Grupo**, BlendSketch oculta temporalmente con `obj.hide_set(True)` únicamente objetos geométricos de `_ISOLATABLE_OBJECT_TYPES`:
  - `'MESH'`, `'CURVE'`, `'SURFACE'`, `'META'`, `'FONT'`, `'GPENCIL'`, `'GREASEPENCIL'`, `'EMPTY'`.
- **Nunca oculta `LIGHT` ni `CAMERA`**, por lo que la iluminación y la cámara del `RenderEngine` siguen activas al aislar un grupo.
- `depsgraph` ya refleja ese ocultamiento automáticamente (`obj.hide_get()` / visibilidad en `view_layer`).

### Nota Importante sobre `obj.color` y Doble Oscurecimiento
- Mientras `fade` está activo, BlendSketch modifica temporalmente `obj.color` **solo para compatibilidad con Workbench** (`space.shading.color_type = 'OBJECT'`), restaurándolo al salir del grupo.
- Un `RenderEngine` propio **no debe depender de `obj.color`** para el atenuado: debe leer `obj.get("blendsketch_dimmed", False)` junto con `scene.get("blendsketch_fade_strength", 0.0)`.
- **Evitar doble oscurecimiento:** si el `RenderEngine` sí escribe Z-buffer y deja pasar el velo oscuro GPU de `POST_VIEW` (alfa `min(0.88, fade_strength * (0.55 if is_linked_inst else 1.0))` con color `(0.04, 0.05, 0.07)`), **no** vuelvas a oscurecer el objeto en el shader del motor; elige **una sola** de las dos vías.

---

## 7. Diagnóstico Rápido (`Síntoma → Causa → Solución`)

| Síntoma en el `RenderEngine` | Causa probable | Solución |
| :--- | :--- | :--- |
| **Caras planas "infladas" o manchadas junto a cilindros/arcos** | Se están leyendo `mesh.vertices[i].normal` (normales promediadas por vértice). | Leer **`mesh.corner_normals`** por loop para respetar `mesh.shade_flat()`, `sharp_edge` y `sharp_face`. |
| **Diagonales visibles atravesando caras planas o huecos** | El motor dibuja todas las aristas de `mesh.edges` o hace edge-detection por índice de triángulo. | Filtrar `sketch_edge_flags == 0` (`HARD`) y excluir `HIDDEN` (`2`), `SOFT` (`1`) y `USER_HIDDEN` (`8`); usar **`sketch_face_id`** en shaders de contorno/cavity. |
| **Caras negras, invisibles o huecos al rotar la cámara** | *Backface culling* activo o normal sin invertir en caras traseras. | Desactivar *backface culling* en objetos BlendSketch e invertir la normal en `!gl_FrontFacing` (opcionalmente con color de dorso distinto estilo SketchUp). |
| **Líneas CAD, selección azul o Bounding Box desaparecen o atraviesan muros** | El `RenderEngine` dibuja un quad 2D en el viewport sin escribir profundidad compatible con Blender. | Escribir `gl_FragDepth` real coincidente con `rv3d.perspective_matrix`, o renderizar los bordes CAD directamente desde `sketch_edge_flags`. |
| **Al entrar a un grupo el resto no se oscurece (o se oscurece el doble)** | El motor ignora el contrato `blendsketch_*`, o aplica atenuado propio además del velo GPU `POST_VIEW`. | Leer `obj.get("blendsketch_dimmed", False)` y `scene.get("blendsketch_fade_strength", 0.0)` y coordinar para aplicar el oscurecimiento una sola vez (motor **o** velo GPU). |

## 8. Fase R

Diagnóstico del 29 de diciembre de 2026 con Blender 5.2.0 LTS para Windows. Sketch-Engine 0.5.16 actúa como opción de sombreado Sólido. Las pruebas se hicieron sin cambiar el motor de render de la escena. El objeto izquierdo es un cubo nativo. El derecho es un prisma de BlendSketch 1.9.4 con grupo cerrado. El control usa solo el cubo.

| Estado | Workbench | Sketch-Engine |
| --- | --- | --- |
| Modo Edición | Aristas visibles | Aristas visibles |
| Ctrl+R | Guía amarilla | Guía azul |
| Esc | Malla original | Malla original |
| Corte confirmado | Anillo naranja, 20 aristas | Anillo naranja, 20 aristas |
| Objeto con Wire 1,00 | Anillo y diagonales | Anillo y diagonales |
| Objeto con Wire 0,99 | Sin anillo ni diagonales | Sin anillo ni diagonales |

En modo Objeto el filtro de Wire considera la coplanaridad. En este caso el corte real y las diagonales del prisma están entre caras coplanares. Para revisar el corte sin mostrar la triangulación CAD, desactiva Wire y entra en Edición sobre el cubo. El estilo del motor conserva contornos propios incluso al apagar las superposiciones.

Las pruebas automáticas controlan el operador nativo, la presencia de píxeles del color esperado sobre el cubo, la topología, el color del tema, los seis indicadores de diagonal y el estado serializado del grupo. La revisión de Wire y Rayos X se hizo sobre las capturas. El alcance se limita a esta escena, cámara ortográfica y perfiles temporales. Las preferencias del usuario, otros controladores y las instancias con cortes distintos requieren pruebas separadas.

### Reproducción en Windows

Desde la raíz de BlendSketch con Python 3.11 o posterior y Blender 5.2 disponible. Cada ejecución abre una ventana de prueba y requiere una ruta de salida nueva. Ajusta la ubicación de la ventana al monitor disponible. Los eventos se simulan dentro de Blender.

```powershell
$motor = 'D:\workspace\Sketch-Engine-f01\dist\sketch_engine-0.5.16.zip'
$cad = '.\dist\sketch_mode_core-1.9.4.zip'
python tests/viewport_phase_r.py $motor $cad .\dist\qa-combinada
python tests/viewport_phase_r.py $motor $cad .\dist\qa-inversa --engine-first
python tests/viewport_phase_r.py $motor $cad .\dist\qa-control --engine-only
```

Los resultados por fotograma y los SHA-256 están en `agents/phase_r_results.json`. El informe HTML se puede abrir sin conexión. La prueba no escribe en los directorios del motor.

### Validación J6/R de cortes en instancias (`tests/viewport_sections.py`) · 2026-12-31

Ejecutadas las 4 variantes con **BlendSketch `1.10.13`** (`sketch_mode_core-1.10.13.zip`, SHA-256 `f67dc5ca8c548d15078299201c587d1ea41a48c81e0463d33b5f8d6f66fd6f82`) y **Sketch-Engine `0.5.16`** (`D:\workspace\Sketch-Engine-f01\dist\sketch_engine-0.5.16.zip`, SHA-256 `0b3c2bf6016c2370e01bf7c13fda6f4a2493fd4e4259a724c83d9d9f90ae5d33`, solo lectura) en Blender 5.2.0 LTS, perfiles temporales nuevos y directorios de salida independientes:

| Variante | Motores probados | Fotogramas | Resultado y verificación |
| --- | --- | --- | --- |
| Predeterminada (`A_left`, `Z_right`, malla compartida) | Workbench + Sketch-Engine | 24 (`12 + 12`) | `PHASE R PASS`. Corte activo compartido (`0.65` → `1.4` al editar `Z_right`), `section_conflict_source` correcto, aislamiento (`Alt+H`), Rayos X (`Alt+Z`) y restauración a `2.0` sin alterar `SKM8`. |
| `--reverse-names` (`Z_left`, `A_right`, malla compartida) | Workbench + Sketch-Engine | 24 (`12 + 12`) | `PHASE R PASS`. Misma resolución determinista independiente del orden alfabético de nombres. |
| `--unique` (mallas independientes) | Workbench + Sketch-Engine | 24 (`12 + 12`) | `PHASE R PASS`. Cortes simultáneos distintos (`0.65` en izquierda y `1.4` en derecha) en Workbench y Sketch-Engine sin conflicto (`section_conflict_source is None`). |
| `--cad-only` (sin Sketch-Engine) | Workbench | 12 | `PHASE R PASS`. Misma lógica de corte compartido, aislamiento y restauración en solitario. |

Se mantiene explícita la limitación arquitectónica de Blender: dos instancias que comparten el mismo bloque `Mesh` solo pueden renderizar una malla recortada a la vez (BlendSketch prioriza el contexto editado y avisa mediante `section_conflict_source`); usar **Hacer único** (`--unique`) permite cortes independientes simultáneos. No se modificó el renderizador.


## 9. Integración de Fase 3

El 31 de diciembre de 2026 se compararon BlendSketch 1.10.8 y 1.10.9 con el ZIP de Sketch-Engine 0.5.16 de 2 367 660 bytes (SHA-256 `37f2f35952ef66192f8e7d548114de711fc735f7ae995b67ecd17ec937fc0aa0`). Identificar el paquete por contenido, ya que existen diferentes compilaciones con ese número. No se modificó el motor.

El complemento cede las aristas estáticas al motor en SOLID y WIREFRAME cuando sketch_engine_mode es SKETCH_ENGINE. Workbench conserva su propia ruta. Mantener las guías, selección, cursor y cortes interactivos de BlendSketch.

La prueba independiente tests/phase3_integration.py registró ambos complementos desde sus paquetes extraídos. Compara imágenes RGBA de 640 × 480 del motor dentro de Blender 5.2.0 LTS, con AgX. Las cifras no son comparables directamente con pruebas de otra cámara o resolución.

| Comprobación | Resultado tanto en 1.10.8 como en 1.10.9 |
| --- | --- |
| Caja con líneas y perfiles, solo líneas, solo perfiles y ambos apagados | 2478, 1549, 1965 y 0 píxeles oscuros |
| Estilo de líneas | Cambiaron los píxeles con ancho, color, perfil y aristas posteriores |
| Wireframe | 1618 píxeles verdes de perfil |
| Cilindro | 48 aristas suaves y 138 ocultas excluidas de los pares visibles. 4318 píxeles oscuros con perfiles |
| División coplanar | 1224 píxeles modificados al activar las líneas |
| Limpio | Fondo blanco. Cero llamadas a la carga de imágenes y búsqueda de nodo de superficie |
| Blanco con vidrio | Sobre fondo de contraste, 30 784 píxeles diferentes. Una búsqueda de superficie y cero cargas de imagen |
| Textura y Color | 30 784 píxeles diferentes. Se conservaron enlaces PBR, alfa, transmisión y AgX |

El 2026-12-31 se repitió la prueba con BlendSketch 1.10.10 y 1.10.11 usando la misma copia aislada de Sketch-Engine 0.5.16 de K9. Se reprodujeron los conteos de la tabla y el resultado PHASE 3 PASS AgX. Las pruebas de posicionamiento de K10 se ejecutan por separado con --interaction.

Para repetir la prueba, extraer cada ZIP de confianza en una carpeta temporal común, en subcarpetas sketch_engine y sketch_mode_core con el manifiesto en la raíz de cada una. Usar un perfil temporal nuevo y pasar la carpeta común después de --. El script necesita una ventana con inicio de fábrica. Verificar que la salida incluya PHASE 3 PASS y no tenga excepciones.

```powershell
$env:BLENDER_USER_RESOURCES = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
& 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe' --offline-mode --factory-startup -p 40 1015 1160 610 --python-exit-code 1 --python tests/phase3_integration.py -- $carpetaComun
```

Este control no ejecuta la batería Rust del motor, ni mide FPS, ni comprueba por sí solo la composición final de cada overlay. Mantener separados los casos de cortes distintos por instancia y la evaluación manual del perfil habitual.
