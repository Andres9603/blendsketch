# BlendSketch — Guía de Proyecto y Reglas para Agentes (`agents.md`)

> **Proyecto:** **BlendSketch — SketchMode CAD Engine** (`id = "sketch_mode_core"`)  
> **Plataforma objetivo:** Blender **4.2+ / 5.x** (Windows x64)  
> **Objetivo final:** Lograr una experiencia de modelado arquitectónico/CAD **idéntica a SketchUp** dentro de Blender, potenciándola con las transformaciones rápidas y la comodidad de teclado de **Blender** (`G`, `R`, `S`, `Shift + X/Y/Z`, etc.).

---

## Estado de trabajo

**Base de trabajo v1.10.16 (L3 en revisión), rama `codex/v1.10.16-l3`.** Leer [progress.md](progress.md) y [next_steps.md](next_steps.md). Conservar la base anterior (`v1.10.14`). **Prioridad vigente: terminar QA de L3 en v1.10.16 y luego L4–L6 (ver [next_steps.md](next_steps.md))**, pasando los pendientes previos (QA manual, Fase 3 `37f2f359...`, Blender 4.2) para después sin eliminarlos. La integración de Fase 3 se ensayó por última vez en `v1.10.11` con la compilación `37f2f359...` de Sketch-Engine `0.5.16`; ni en `v1.10.12` ni en `v1.10.13` se tocaron `viewport_overlay.py`, `materials.py` ni `SKM8`. Ver la sección 9 de [render_engine_spec.md](render_engine_spec.md). Las 4 variantes J6/R de `tests/viewport_sections.py` se validaron en `v1.10.13` con Sketch-Engine `0.5.16` (`0B3C2BF6...`, ver sección 8 de [render_engine_spec.md](render_engine_spec.md)).

Preferencias del usuario: conservar texto nativo Blender, integración de materiales PBR, Ctrl para copia independiente y Alt para instancia con Move, geometría oculta editable, Scale 0 y Bevel con scroll. Sketch-Engine es un proyecto separado; no modificar ni inspeccionar Sketch-Engine-Dev-Modificado como parte de esta fase. Cuando se requiera Blender, usar perfiles temporales y, si se abre una ventana, ubicarla en la segunda pantalla si es posible. No tocar la instalación habitual.

Contexto histórico: la v1.9.4 incluye I5 e I6a–I6c. F9 cubre los cuatro modos de Push/Pull, Offset, transformaciones, jaula, series, círculos, polígonos, arcos y biseles. Consultar [progress.md](progress.md) y [next_steps.md](next_steps.md) para ampliar la cobertura y revisar la QA pendiente. La fase R se comprobó en modo de solo lectura con Sketch-Engine 0.5.16. Para repetirla ver el apartado 8 de [render_engine_spec.md](render_engine_spec.md).

- Al confirmar una selección o cambiar de grupo, usar save_edit_history. Blender conserva los objetos y la malla. La escena guarda el nivel de edición y los identificadores CAD, fuera de SKM8. Evitar guardar selecciones auxiliares de herramientas como pasos independientes.
- Para F9, conservar los datos originales con `edit_history.py`, `transform_history.py` o `curve_history.py`. Los objetos cerrados requieren validar el padre, la malla y la matriz del objeto. Reutilizar los métodos de confirmación del modal para cada reajuste. Validar el grupo y el contenido del grafo antes de recalcular en Rust. Ejecutar la misma operación desde el modal y desde execute. Probar varios reajustes consecutivos con la misma revisión y datos distintos.

- Al aplicar una matriz mundial a un subgrupo, usar `set_object_world_matrix`. Durante F9 el padre puede tener los canales restaurados y su matriz evaluada aún desactualizada. Escribir la base local calculada por jerarquía al final. Mantener `test_blender_v193.py` y la prueba `--mouse`.

- Para el radio de Arco por Centro usar el lector de longitudes VCB. El barrido se mide en grados con signo y `Ns` cambia segmentos. Mantener el caso `50cm`, `-90` y sector en las pruebas de interfaz.
- Para probar el ZIP sin interfaz ejecutar `python tests/run_viewport_qa.py --install-only`. Esta prueba verifica también el reinicio con el complemento activado.

### v1.10.16 · L3 · Guías, cortes y cotas

- El estado de publicación es de fuentes en revisión, no instalador. La copia Windows original no fue recuperada. Consultar progress.md.
- `construction.py` concentra la selección de guías y cortes y la proyección de cotas al Outliner. Los empties son derivados del grafo, no objetos CAD ni geometría nativa que deba agruparse.
- Probar integración real con Rust, Undo/Redo, jerarquía, copia/instancias, portapapeles y viewport antes de dar L3 por cerrada. No atribuir pruebas de la copia Windows anterior a las fuentes reconstruidas.
- Después continuar L4 (v1.10.17). No tocar main ni Sketch-Engine.

### v1.10.15 · L2 · Offset, Bevel y vértices

- La rama pública `codex/v1.10.15-l2` de `Andres9603/blendsketch` contiene la base L1 y los cambios L2. El código de L1 está en `6c14217`. Preservar `main`. Los binarios se distribuyen por separado.
- `operations.rs` determina el sentido común de los contornos cerrados antes de calcular cada desfase. Mantener las cadenas abiertas y la inversión explícita. `cad.rs` marca HARD los límites del bisel. `entity_info.py` controla los campos de medida y segmentos sin escribir al grafo hasta la confirmación.
- `viewport_overlay.py` usa profundidad en sólido y consulta la escena para el motor externo. `selection.rs` filtra solo candidatos proyectados para clic y caja. No invocar el núcleo desde la función de visibilidad, que se ejecuta durante un préstamo de Rust.
- Conservar las pruebas de `test_blender_v11015.py`, `--mouse`, `--vertices`, `--tools-precision` y `--transform-precision`. Probar el rendimiento de escenas densas en Sketch-Engine cuando se retome la integración.

### v1.10.14 · L1 · Herramientas, teclado y grupos

- La barra T muestra las 28 etiquetas cortas. Mantener alineadas las etiquetas de `tools_toolbar.py` y `SKETCH_WORKSPACE_TOOL_LABELS`. Conservar los identificadores `sketch_mode.*` y los mapas privados de `tool_keymap_name` para que el registro y la desactivación respeten las herramientas nativas.
- `__init__.py` filtra las cinco primitivas en `VIEW3D_PT_tools_active.tools_from_context` mientras se edita un grupo en modo Objeto. Es una API interna de Blender. Verificar el filtro reversible con cada cambio de versión de Blender.
- Enter y Enter numérico abren el grupo activo seleccionado y accesible del nivel actual. Comprobar los eventos de teclado y ratón con `python tests/run_viewport_qa.py --workspace` y `--mouse`. Conservar `tests/test_blender_v11014.py` para probar ciclos de registro y atajos personalizados.


### v1.10.13 · K13 · Menú `Shift+A` y validación J6/R

- Diagnóstico reproducido en Blender 5.2.0 LTS (`1160 × 610`, `BS_QA_UI_SCALE=1.5`, efectiva `1.875`, cursor en `(476, 327)`): el fallo `"arco" → arc_3pt_tool` procedía de `ui_searchbox` de Blender 5.2 (caja fija de 10 filas recortada sobre el cursor, donde la fila 2 robaba el foco por hover al teclear el segundo carácter; reproducido también en `Shift+A` nativo de Blender con `"light" → Spot` y `"cube" → Metaball Cube`, mientras Blender 4.4.3 restablece el foco a la fila 0). Además, `VIEW3D_MT_sketch_add` en una sola columna desbordaba los `610 px` y duplicaba `Recientes` en la búsqueda.
- `blender_addon/add_menu.py` + `blender_addon/shortcuts.py` + `blender_addon/__init__.py`: `SKETCH_OT_choose_drawing` añade `interactive=BoolProperty(default=False)` (conservando exactas **98 clases** y **28 herramientas** y la compatibilidad de `test_blender_integration.py`/`v150`/`v160`/`v181`/`v1100`/`v11010`). `Shift+A` (`SKETCH_OT_shortcut_action.invoke`) lanza el menú modal temático en 2 columnas con búsqueda ES/EN sin tildes, sin duplicados de `Recientes`, y foco inmune al cursor estático (`_hover_locked` hasta un movimiento real `≥ 3*ui`). `VIEW3D_MT_sketch_add` se compacta a 2 columnas en UI real con respaldo lineal para mocks sin `.row()`. `cleanup_add_menu_handlers()` se ejecuta en `unregister()`. No se modifican `viewport_overlay.py`, `materials.py`, `tools_toolbar.py` ni `rust_core/`.
- Verificar `tests/test_blender_v11013.py`, `--add-menu` (`1160 × 610` en `1.5` y `1.0`), `--draw` (`1160 × 610` en `1.0`, `1160 × 825` en `1.5` y Blender 4.4.3 en `1160 × 610` `1.5`), `--mouse` y las 4 variantes de `tests/viewport_sections.py`.

### v1.10.12 · K12 · Escala por dimensión

El instalador incluye un nuevo `sketch_core.pyd` con argumentos opcionales retrocompatibles (`linear_local=None` al final de `preview_scale_selection` y `apply_scale_selection`) y el método `measure_world_spans(ctx_id, model_matrix, dirs_world, selected_only=true)`. No combinar Python de K12 con un núcleo anterior.

- `rust_core/src/operations.rs`: `scale_point_around_pivot` aplica `pivot + m * rel` cuando recibe `linear_local: Option<DMat3>` para obtener el escalado mundial exacto `I + (s - 1) u u^T` o en marco `Sketch Axes` (`L_loc = A⁻¹ M_w A`) bajo jerarquías con rotación y escala no uniforme (cizalla). `measure_world_spans_in_graph` mide `min/max` sobre los vértices reales de `collect_selected_move_sets` (o del grafo completo).
- `blender_addon/hierarchy.py`: `compute_hierarchy_local_bounds` consulta `KERNEL.measure_world_spans` en hijos CAD para evitar inflar la caja del padre con las 8 esquinas del AABB hijo.
- `blender_addon/transform_history.py`: añade `bake_group_scale` (reutilizado por `flatten_group`) para hornear escalas de grupo en hojas únicas manteniendo `matrix_world` invertible y compatible con F9/Undo/Redo.
- `blender_addon/operators/scale.py`: añade y reexporta en `modal_tools.py` los helpers `measure_scale_target_spans`, `matrix_has_shear`, `scale_world_matrix_3x3`, `scale_local_linear_cols` y `tag_all_view3d_redraw`. En grupos cerrados aplica política híbrida: si `local_desired` no tiene cizalla usa `matrix_basis`; si tiene cizalla hornea en Rust para hojas únicas (`users <= 1` sin hijos) y bloquea con aviso claro en instancias compartidas o grupos con hijos. Respeta `Sketch Axes` (`Alt+X`), publica etiquetas explícitas de dimensión (`Medida X`, `Mayor XY (X)`, `Mayor (X)`, `Medida eje`, `Lado X`, `Diag. XY`, `Diag. 3D`) y preserva `Escala` para factores sin unidad y `0`.
- Verificar `tests/test_blender_v11012.py`, las cuatro suites `check*_offline.py`, `--scale-precision` (`BS_QA_UI_SCALE` 1.0 y 1.5), `--tools-precision`, `--transform-precision`, `--measures`, `--interaction`, `--mouse`, `--rectangle-snap` y `--plane`.

### v1.10.11 · K11 · Prioridad de imanes

Se aplazó la validación ampliada de Scale. Leer [PROMPT_CONTINUIDAD.md](PROMPT_CONTINUIDAD.md) antes de transferir el proyecto. El instalador lleva un nuevo sketch_core.pyd. Ambos argumentos nuevos de solve_snap_scene son opcionales para los consumidores previos. Evitar combinar código Python de K11 con un núcleo anterior.

- `tools_toolbar.py` y `operators/drawing.py` usan la misma ruta de Rectángulo en `operators/snap.py`. Antes del clic, Rust elige la cara CAD más cercana con On Face activo. Durante el arrastre se reutilizan origen y normal. El plano temporal explícito tiene prioridad.
- `rust_core/src/operations.rs` comparte nearest_face_hit con pick_face_by_ray. El trazo evita calcular los espesores opuestos de Push/Pull. En `inference.rs`, solve_rectangle descarta referencias fuera del plano antes de ordenar candidatos. Se conservan las aristas suaves y ocultas del grupo activo en modo de edición de geometría oculta. El bit EDIT_HIDDEN es 1 << 7.
- Los 6 px de rectangle_snap_px son independientes del radio global. El radio 0 y Ctrl mantienen la superficie. Al arrastrar libremente se evita recorrer los objetos. Se usa un límite de pantalla para la ayuda automática de cuadrado. Shift y las dimensiones tecleadas siguen siendo explícitos.
- Verificar tests/test_blender_v11011.py, --rectangle-snap, --plane y --precision. No extrapolar los resultados de B a otras herramientas. Conservar la integración independiente del motor.

### v1.10.10 · K10

El callback de herramienta recibe coordenadas de ventana. Descontar el origen de la región para ubicar el icono entre los paneles y sumarlo de nuevo al dibujar. POST_PIXEL ya usa coordenadas locales. Aplicar la escala efectiva de system.ui_scale una sola vez. Conservar el propietario de measure_cursor y la ruta de Clásico para los avisos de Flip. Al salir del último grupo restaurar la herramienta nativa guardada. En un cierre sin contexto durante unregister evitar activar herramientas.

Repetir test_blender_v11010.py, --interaction, --vertices, --draw y --mouse. Para --interaction usar BS_QA_UI_SCALE con 1 y 1.5, revisar la escala efectiva impresa y compensar el factor del monitor si hace falta. El test simula eventos y comprueba etiquetas y coordenadas. En los cambios de menú conservar Tab durante Push/Pull, Shift+A y Tab nativos fuera del grupo y Texto de Blender.

### v1.10.9 · K9

En curves.py, arc_measure separa órdenes de segmentos, medidas y barridos. La flecha escrita utiliza tres puntos para evitar el ajuste automático a semicírculo. Conservar la ruta de F9 en curve_history.py. En scale.py la referencia se toma antes del arrastre y se recalcula por eje sin usar la caja transformada en vivo. Las medidas de cinta se distinguen del reescalado posterior, que requiere Enter. Probar tests/test_blender_v1109.py y el recorrido --tools-precision. La prueba de integración combina ambos ZIP extraídos en un perfil aparte. El motor externo no se empaqueta con BlendSketch.

### v1.10.8 · K8

`Move`, `Push/Pull` (4 modos), `Offset` y `Rotate` validan entradas con `signed_vcb_length` y `signed_vcb_angle_rad` (`operators/input.py`), conservando `typed_buffer` y `measure_error` cuando la entrada está incompleta o fuera de dominio. Clic, arrastre y soltar y Enter comparten las rutas `_accept*` (incluyendo Enter sin texto escrito). En `Move`, `pointer_moved` evita direcciones aleatorias por redondeo subpíxel antes de mover el ratón o bloquear eje; en `Move` y `Rotate`, el sufijo `x` de multiplicación se reserva a `self.typed_buffer.isdigit()` para que `50cm` seguido de `X` bloquee el eje rojo. En `Multi-Push/Pull`, `_multi_push_pull_local_params` se comparte entre vista previa y `execute`, y `Alt` actúa al soltar (`alt_pending`) para proteger `Alt+Z`. En `Offset`, `_offset_plane_scale` convierte metros mundiales a locales en grupos escalados y el doble clic de repetición se desactiva con entrada activa o en modo selección. `_draw_move_preview` admite `Matrix` 4×4 para reutilizar lotes GPU en copias de `Rotate`. Reexportar cualquier helper de nivel superior de `operators/*.py` en `modal_tools.py`. Repetir `tests/test_blender_v1108.py` y `python tests/run_viewport_qa.py --transform-precision` sobre el ZIP instalado.

### v1.10.7 · K7

Línea conserva el punto de captura y calcula el extremo de la vista previa en exact_end. Rectángulo usa rectangle_lengths y decide el signo de cada dimensión con la dirección del ratón. Círculo y Polígono mantienen pending_segments hasta confirmar la configuración. No escribir en el grafo al editar una medida. Validar clic y Enter por la misma ruta y limpiar measure_error al corregir o salir. Repetir tests/test_blender_v1107.py y ejecutar python tests/run_viewport_qa.py --precision sobre el ZIP. La prueba compara el contorno con la malla en coordenadas mundiales.

### v1.10.6 · K6

La entrada de medidas reutiliza el teclado y los valores de cada operador. Mantener la posición de región al iniciar y con MOUSEMOVE mediante track_measurement. El operador publica measurement como par de etiqueta y valor y refleja el texto de entrada en typed_buffer. Limpiar ambos al terminar. El dibujo POST_PIXEL lee estos datos sin modificar la escena. La posición del ratón y la referencia geométrica pueden diferir. Mantener LIVE, TYPED y CLASSIC en measure_display. Probar tests/test_blender_v1106.py y ejecutar python tests/run_viewport_qa.py --measures y --copy sobre el ZIP instalado.

### v1.10.5 · Materiales y K5

La base incluye la fase 2 de materiales del usuario y la selección de vértices de K5. El editor en materials.py trabaja con materiales nativos. Evitar mutaciones durante draw y los getters. Validar las imágenes antes de tocar el material, separar sRGB y Non-Color, conservar las conexiones independientes del shader y la entrada vectorial al insertar Mapping. Al retirar mapas, limitar la operación a las cadenas del complemento. Mantener el comportamiento de viewport_overlay.py de la rama modificada y comprobar la integración con Sketch-Engine por separado.

Pruebas específicas en tests/test_blender_v1104_materials.py, tests/test_blender_v1105.py y tests/test_blender_v1104.py. Para el ZIP, ejecutar python tests/run_viewport_qa.py con --materials y después con --vertices. El siguiente paso es K6, medidas junto al cursor.

### v1.10.4 · K5

Las consultas de vértices viven en rust_core/src/vertex_selection.rs. Conservar el filtro de cortes de control_vertices, la distancia mundial para PATH y la referencia del plano temporal para PLANE. Comprobar el resultado antes de sustituir la selección. Guardar el historial sin tocar la revisión del grafo. El operador de selección se registra directamente en el mapa de teclado para que cada acción tenga su propio paso de Deshacer. Probar con tests/test_blender_v1104.py y python tests/run_viewport_qa.py --vertices. Sigue K6, entrada de medidas junto al cursor.

### v1.10.3 · K4

El plano de dibujo es temporal y se conserva en coordenadas locales del grupo abierto. Limitar la proyección a los operadores de dibujo y al indicador previo al primer clic. Las transformaciones usan los ejes originales. Mantener el parámetro opcional drawing_plane desactivado por defecto y distinguir proyecciones de vértices reales. El marco no se serializa en SKM8. Verificar con `tests/check_v1103_offline.py`, `tests/test_blender_v1103.py` y `python tests/run_viewport_qa.py --plane`.

### v1.10.2 · K3

Clean Up se limita al contexto activo. Mantener todas las correcciones desactivadas al entrar y al cambiar el alcance con S. Separar caras sin área de las caras pequeñas válidas. Conservar las cotas, guías, materiales, curvas y vínculos. Una malla compartida requiere autorización explícita con I. Los cierres generan aristas y conservan los nuevos contornos como vacíos hasta Make Face. Usar el mismo plan en Rust para vista previa y confirmación. Ejecutar la prueba de Blender `tests/test_blender_v1102.py` y el recorrido `python tests/run_viewport_qa.py --cleanup`. Sigue K4, inferencias y planos de trabajo.

### v1.10.1 · K2

Make Face trabaja con aristas seleccionadas dentro del grupo activo. El núcleo planifica en una copia del grafo y solo aplica las caras confirmadas. Conservar la tolerancia en coordenadas mundiales, la protección de islas, los marcadores de extremos y la restauración de selección al deshacer. Mantener la estructura de SKM8. Ejecutar `tests/test_blender_v1101.py` en Blender y `python tests/run_viewport_qa.py --faces` con el paquete instalado en un perfil temporal. El siguiente paso es K3, limpieza con diagnóstico previo y correcciones opcionales.

### v1.10.0 · K0 y K1

El menú Shift + A selecciona una herramienta y espera el primer clic. Conservar la búsqueda nativa al escribir, los atajos de las herramientas anteriores y las agrupaciones de la barra T. Ejecutar tests/test_blender_v1100.py y python tests/run_viewport_qa.py --draw. El usuario prefiere el objeto de texto de Blender. Mantener fuera de las interfaces la herramienta antigua de texto CAD. Conservar el operador interno para scripts heredados y el contenido de archivos anteriores. Las etiquetas y cotas siguen disponibles.

### v1.9.9 · J7, edición rápida

Tab abre el menú radial durante la edición del grupo. Conservar el Tab modal de Push/Pull. Las aristas con identificador cero son válidas. Los puntos usan el recorte efectivo del grupo. En escala, conservar el cero exacto, aplanar en Z local cuando no haya eje y evitar matrices singulares en grupos cerrados. La suite tests/check_v199_offline.py prueba el núcleo compilado y controles aislados. La interfaz real está pendiente.

### v1.9.8 · J6 parcial, pendiente validación en Blender

Conservar las copias independientes de Move y Rotate, las series inmediatas y el borrado con historial. Excepción al alcance habitual de los atajos CAD dentro de un grupo abierto: Supr y X en modo Objeto de la vista 3D protegen también las raíces CAD cerradas con hijos o bloqueo. Para selecciones nativas sin raíces CAD prevalece Blender. Ejecutar `python tests/run_viewport_qa.py --copy`.

En Move, Ctrl crea una copia y Alt al soltar crea una instancia de grupo. Mantener Alt+Z, navegación, la selección de varios grupos y el reajuste F9. Alt+D inicia Move vinculado, Ctrl+L vincula las mallas seleccionadas al activo y Alt+Shift+D activa Cotas. Probar `python tests/run_viewport_qa.py --linked`. Para la ruta sin Blender usar `python -X utf8 build_offline.py`. Conservar la distinción entre los planos propios del objeto y el recorte efectivo de la malla. Validar J4 y J5 antes de cerrar J6 según [next_steps.md](next_steps.md).

## 1. Arquitectura Técnica

El proyecto se divide en dos capas estrictamente separadas para garantizar velocidad nativa y precisión CAD:

1. **Núcleo Geométrico en Rust (`rust_core/`)**
   - Compilado como extensión nativa de Python vía **PyO3 (`abi3-py311`)** → `blender_addon/sketch_core.pyd`.
   - Toda la topología, intersecciones 3D, soldadura de vértices, detección de caras y snappings corre en **`f64` (doble precisión)**.
   - **Módulos principales:**
     - `rust_core/src/lib.rs`: `SketchKernel`, contextos aislados por objeto, serialización binaria (`SKM8`, retrocompatible con `SKM7`/`SKM6`/`SKM5`) y API PyO3. Ver [contrato SKM8](skm8.md).
     - `rust_core/src/booleans.rs`: `Intersect Faces` (`MODEL`/`CONTEXT`/`SELECTION`), *Solid Tools* CSG 3D (`Outer Shell`, `Union`, `Subtract`, `Trim`, `Intersect`, `Split` + detector de sólido estanco e inspector de volumen en `m³`) y `Soften / Smooth Edges` por ángulo diedro (`0°–180°`).
     - `rust_core/src/topology.rs`: Grafo topológico no-manifold *sticky* (pegajoso), auto-corte en intersecciones/T-junctions, guías constructivas y metadatos de curvas/centros.
     - `rust_core/src/faces.rs`: Detección automática de ciclos mínimos coplanares 3D (DCEL + poda Tarjan de aristas sueltas + detección de huecos interiores).
     - `rust_core/src/mesher.rs`: Triangulación con huecos, orientación consistente de normales hacia afuera y banderas de aristas (`USER_DRAWN`, `HIDDEN`, `SOFT`).
     - `rust_core/src/inference.rs`: Motor de inferencias/imanes con índice espacial R-Tree (`rstar`): `ENDPOINT`, `MIDPOINT`, `CENTER`, `INTERSECTION`, `GUIDE_POINT`, `ON_EDGE`, `ON_GUIDE`, `ON_FACE`, `PERPENDICULAR`, `EXTENSION`, `FROM_POINT` (Hover Pins dobles), bloqueo de eje (`1/2/3`), bloqueo diagonal/arista (`4` Magenta) y bloqueo planar (`-1/-2/-3` para `Shift+X/Y/Z`).
     - `rust_core/src/operations.rs`: `Push/Pull` XOR inteligente, `Follow Me` (Sígueme 3D con ingletes exactos, revolución 360° y sustracción XOR), `Offset` de caras o cadenas de aristas, `Move/Copy` con Auto-Fold y soporte de vértice individual, `Rotate` 3D con array radial, `Scale` topológico y `Circle/Polygon` con extrusión suave híbrida.
     - `rust_core/src/selection.rs`: Selección CAD (clic, doble/triple clic, caja Ventana/Cruce, `pick_move_target` con prioridad `VERTEX -> EDGE -> FACE`, borrado y extracción a subgrupos).

2. **Addon de Blender en Python (`blender_addon/`)**
   - Sincronización de mallas ultrarrápida mediante `foreach_set` (cero bucles lentos de `bmesh` por frame).
   - **Módulos principales:**
     - `blender_addon/__init__.py`: Registro de operadores, herramientas en barra `T`, paneles y handlers.
     - `blender_addon/hierarchy.py`: Gestión de `SketchGroup`, jerarquía anidada, sincronización Rust↔Blender, serialización `.blend` y `Undo/Redo`.
     - `blender_addon/shortcuts.py`: Sistema de atajos personalizables **activos únicamente dentro de un `SketchGroup` abierto**, inyectados con prioridad `#1` (`head=True`) y ventana emergente `Atajos` en el Header del Viewport.
     - `blender_addon/modal_tools.py`: mantiene la API de importación de los operadores.
     - `blender_addon/operators/`: operadores por herramienta. El estado de los imanes reside en `snap.py` y la entrada numérica en `input.py`.
     - `blender_addon/tools_toolbar.py`: `WorkSpaceTools`, gizmo pre-clic, cabecera de snaps/grupos y panel lateral `N -> BlendSketch`.
     - `blender_addon/viewport_overlay.py`: Renderizado GPU (`POST_VIEW` y `POST_PIXEL`): marcadores CAD por color/forma, guías infinitas, rieles de eje/plano, transportador 3D y bounding box de grupo.

---

## 2. Principios y Prioridades Innegociables

1. **Organización 100% en `SketchGroup` (Raíz Protegida)**
   - Cualquier elemento creado con BlendSketch nace automáticamente dentro de un `SketchGroup` y entra en modo edición de ese grupo.
   - Los subgrupos creados dentro de un grupo (`Ctrl + G`) respetan la jerarquía anidada real (emparentamiento y edición por niveles con doble clic / `Esc`).
   - **Regla de Explotar:** `Explode` puede explotar subgrupos internos hasta fusionarlos con su padre, pero **nunca puede explotar el último grupo raíz**; toda geometría BlendSketch permanece siempre encapsulada como mínimo dentro de un grupo.
   - Los imanes/snaps siempre deben funcionar contra los vértices, aristas y centros de **todos** los grupos visibles (incluso cerrados), sin mezclar su topología con la del grupo abierto.

2. **Geometría "Sticky" (Pegajosa) y Auto-Fold Limpio**
   - Al cruzar dos aristas coplanares se dividen automáticamente y generan caras cerradas sin intervención manual.
   - Al mover un vértice, arista o cara que deformaría una cara plana adyacente, el motor aplica **Auto-Fold** (pliegue diagonal automático) manteniendo una malla válida (`mesh.validate() == False`).
   - El sombreado es **Flat por defecto**, usando aristas `SOFT` únicamente en superficies curvas (como cilindros/arcos) para que se vean suaves sin artefactos en cubos o muros.
   - Las líneas dibujadas por el usuario se muestran nítidas; las diagonales internas de triangulación permanecen ocultas (`HIDDEN`).

3. **Visibilidad Limpia del Bounding Box**
   - Al seleccionar o editar un grupo, el Bounding Box azul muestra solo las aristas frontales/silueta para no ensuciar la vista; las aristas traseras se revelan únicamente al activar Rayos-X (`Alt + Z`).

4. **Comportamiento Auténtico de Herramientas**
   - **Move (`M` / `G`) sin preselección:** Prioriza **Vértice → Arista → Cara → Subgrupo** (al hacer clic en una esquina mueve *solo ese vértice* anclado exactamente en su coordenada, nunca la arista entera).
   - **Offset (`O`):** Si hay aristas o caras preseleccionadas, hace offset de esa selección; si no, actúa sobre la cara bajo el cursor.
   - **Push/Pull (`P`):** Al llegar a la cara paralela opuesta abre vanos pasantes limpios sin dejar caras ni geometría basura residual.
   - **VCB Numérico:** En todas las herramientas modales se puede escribir la medida exacta + `Enter` (y `*N` / `/N` para copias en array lineal o radial).

---

## 3. Flujo Híbrido de Atajos (SketchUp + Blender)

> **Regla de Oro de los Atajos:**  
> Los atajos de BlendSketch **SOLO se activan cuando estás dentro de un `SketchGroup` abierto** (tras pulsar Enter, hacer doble clic o crear un grupo nuevo). Al salir del grupo (`Esc` o doble clic fuera), Blender vuelve a sus atajos habituales con la protección de borrado de jerarquías CAD descrita arriba.  
> Los atajos del panel son editables en vivo desde el botón **`Atajos`** en la barra superior del Viewport 3D (y en `N -> BlendSketch` o Preferencias del Add-on).

### A. Transformaciones Inmediatas (Estilo Blender — Actúan al Instante)
| Tecla | Acción | Comportamiento |
| :--- | :--- | :--- |
| **`G`** | Mover Rápido (*Grab*) | Empieza a mover inmediatamente la selección o el **Vértice/Arista/Cara/Subgrupo** bajo el cursor. |
| **`R`** | Rotar Rápido | Rota en vivo alrededor del centroide de la selección o grupo. |
| **`S`** | Escalar Rápido | Escala en vivo desde el centroide (con soporte `X/Y/Z` y `Shift+X/Y/Z`). |
| **`X`** | Eliminar Selección | Borra caras/aristas/subgrupos seleccionados (conservando el hábito de Blender). |

### B. Herramientas CAD (Estilo SketchUp — Activan la Herramienta en Barra `T`)
| Tecla | Herramienta | Notas |
| :--- | :--- | :--- |
| **`Espacio`** | Seleccionar (*Select*) | Clic simple, doble clic (cara+borde o entrar a grupo), triple clic (todo lo conectado), caja Ventana/Cruce. |
| **`M`** | Mover 2 Puntos / Array | Igual que SketchUp: clic en vértice/arista/cara o punto base + destino, `Ctrl`/`C` para copiar, `*N` y `/N` para arrays. |
| **`Shift + R`** | Rotar con Transportador | Transportador 3D en planos X/Y/Z o cara tocada, `Ctrl`/`C` copiar + array radial `*N`/`/N`. |
| **`Shift + S`** | Herramienta Escalar | Activa la jaula de escala. Arrastra una esquina para escalar uniformemente y pulsa Ctrl para usar el centro como pivote. |
| **`L`** | Línea (Lápiz) | Dibujo continuo con inferencias, ejes y VCB. |
| **`B`** | Rectángulo / Caja | Rectángulo orientado en planos X/Y/Z (bloqueable con `X/Y/Z` o flechas) y medida `ancho,alto`. |
| **`C`** | Círculo / Polígono | `Ns` para lados de círculo (suave) o `Np` para polígono (aristas duras). |
| **`A`** | Arco 2 Puntos | Con inferencia de tangencia y flecha exacta. |
| **`E`** | Empujar / Tirar (*Push/Pull Clásico*) | Extrusión inteligente con perforación XOR de vanos (submenú en barra `T` con 4 modos). |
| **`Alt + E`** | Menú radial Push/Pull | Clásico, Normales, Individual y Vectorial. |
| **`Alt + S`** | Sígueme (*Follow Me*) | Ruta preseleccionada + 1 clic en perfil, o arrastre interactivo (`Alt` perímetro de cara). |
| **`Shift + M`** | Herramienta Mirror / *Flip 3D* | Herramienta en barra `T` con 3 planos de color Rojo/Verde/Azul en vivo, flechas de eje, `Ctrl` Copia (`+`) y `Alt` Local/Global. |
| **`F`** | Equidistancia (*Offset*) | Opera sobre la selección activa o cara bajo el cursor, con limpieza automática de auto-intersecciones e islas. |
| **`Shift + T`** | Cinta Métrica / Guías | Mide distancias, crea líneas/puntos guía y redimensiona el Grupo al escribir medida real + `Enter`. |
| **`Alt + Q`** | Transportador de Guías (*Protractor*) | Crea líneas guía constructivas infinitas por ángulo (`30°`) o pendiente (`1:12`, `25%`). |
| **`Shift + Alt + X`** | Ejes Locales (*Axes*) | Reorienta en 3 clics los ejes Rojo/Verde/Azul del Grupo abierto (Origen → `+X` → `+Y`). |
| **`Alt + X`** | Borrador (*Eraser*) | Arrastrar sobre aristas/guías para borrar; `Ctrl` suavizar (`SOFT`), `Shift` ocultar (`USER_HIDDEN`), `Ctrl+Shift` mostrar/endurecer. |
| **`K`** | Bote de Pintura (*Paint Bucket*) | Pinta caras/superficies curvas (UV 1m×1m); `Alt` Cuentagotas, `Ctrl` conectadas, `Shift` reemplazar material similar. |
| **`Shift + Alt + S`** | Plano de Corte (*Section Plane*) | Corte arquitectónico no destructivo en vivo + extracción de planta 2D (*Create Group from Slice*). |
| **`Shift + Alt + D`** | Cotas 3D (*Dimensions*) | Acota distancias 3D en 3 clics con líneas de referencia y trazos a 45° persistentes en `SKM8`. |
| **`Alt + G`** | Crear Componente (*Make Component*) | Convierte la selección o grupo en Componente reutilizable cuyas instancias se actualizan juntas en vivo. |
| **`Shift + D`** | Dividir Arista (*Divide*) | Divide una arista en `N` segmentos iguales fijados con vista previa en vivo. |
| **`W` / `Clic Derecho`** | Menú Contextual Sketch | *Dividir*, *Reverse/Orient Faces*, *Soften/Hide/Unhide*, *Flip Along X/Y/Z*, *Subgrupos*. |

### C. Jerarquía de Grupos y Restricciones Modales (Comunes a Todas las Herramientas)
| Tecla | Acción |
| :--- | :--- |
| **`Enter` / `Enter numérico`** | Entrar al grupo seleccionado con el cursor en la vista 3D. |
| **`Ctrl + G`** | Crear Subgrupo con la selección actual dentro del nivel actual. |
| **`Ctrl + A`** | Seleccionar todas las caras, aristas y subgrupos dentro del Grupo abierto. |
| **`Ctrl + T` / `Alt + A`** | Deseleccionar todo sin salir del Grupo abierto. |
| **`Ctrl + Shift + I`** | Invertir la selección dentro del Grupo abierto. |
| **`Ctrl + C` / `Ctrl + X`** | Copiar / Cortar caras, aristas o subgrupos seleccionados al portapapeles CAD. |
| **`Ctrl + Shift + V`** | **Paste in Place:** pega la selección en sus coordenadas mundiales 3D exactas dentro del nivel actual. |
| **`Alt + H`** | **Hide Rest of Model:** aísla el Grupo abierto ocultando temporalmente el resto del modelo. |
| **`Doble Clic`** | Entrar al Grupo bajo el cursor / Salir al padre / Repetir última medida en `Push/Pull` y `Offset`. |
| **`Esc`** | Cancelar operación modal activa, o **Salir del Grupo** hacia el nivel superior. |
| **`X` / `Y` / `Z`** o **`→` / `←` / `↑`** | Bloquear en eje **X (Rojo)**, **Y (Verde)** o **Z (Azul)**. |
| **`Shift + X` / `Shift + Y` / `Shift + Z`** | **Bloqueo Planar estilo Blender:** excluye ese eje y mueve libremente en los otros dos (ej. `Shift+Z` → plano `X+Y`). |
| **`Shift` (mantener) o `↓` (Flecha Abajo)** | Bloquear en la **dirección diagonal actual** o **paralelo a la arista tocada** (Magenta). |
| **`Ctrl` o `C`** *(en Move / Rotate)* | Alternar entre **Mover/Rotar** y **Copiar** (habilita `*N` y `/N`). |
| **`Alt + Z`** | Rayos-X de Blender (revela aristas traseras del Bounding Box y geometría oculta). |

---

## 4. Flujo de Trabajo Obligatorio para Agentes

Al implementar cualquier cambio o nueva fase en este repositorio:
1. **Leer primero** este archivo (`agents/agents.md`), `agents/progress.md` y `agents/next_steps.md` para conocer el estado exacto y no romper invariantes (y `agents/render_engine_spec.md` al ajustar o depurar el motor de renderizado).
2. **Mantener la arquitectura:** lógica geométrica `f64` en `rust_core/`, interacción modal y render GPU en `blender_addon/`.
3. **Pruebas obligatorias antes de empaquetar:**
   - Tests unitarios Rust: `cargo test --offline --manifest-path rust_core/Cargo.toml --no-default-features`
   - Compilación Release: `cargo build --release --offline --manifest-path rust_core/Cargo.toml` y copiar `rust_core/target/release/sketch_core.dll` → `blender_addon/sketch_core.pyd`.
   - Validación en Blender 5.2 headless + `blender --command extension build --source-dir blender_addon --output-dir dist` y `extension validate blender_addon`.
   - `.\build.ps1` automatiza este flujo. Con `-Viewport` comprueba también el ZIP instalado en un perfil temporal.
4. **Actualizar siempre la documentación de continuidad:** en progress.md registrar implementación, versión, pruebas concretas, limitaciones y próximo paso. En next_steps.md marcar únicamente las tareas comprobadas y mantener la siguiente fase al principio. En agents.md actualizar la base y preservar las reglas arquitectónicas. Revisar las referencias antiguas que puedan confundirse con instrucciones vigentes.
5. **Entregar** instalador validado y paquete compacto de proyecto con fuentes, documentación y pruebas, conservando la carpeta de la versión original. En cambios exclusivamente documentales, conservar el número de versión del complemento y su ZIP instalable. No publicar cambios externamente sin petición del usuario.
