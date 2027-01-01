# BlendSketch — Registro de Progreso y Hoja de Ruta (`progress.md`)

> **Fuentes en revisión** · v1.10.19 (L6), rama `codex/v1.10.19-l6`. Último instalador comprobado en Windows, v1.10.15.
> **Última actualización** 2026-12-31

## Punto de continuidad

L6 parte de L5 `9ba499ffe5617aaba0f84d9f327aac78fbeccdfa`. El siguiente trabajo es validar L3–L6 juntas con el núcleo recién compilado. Si la copia Windows de L3 vuelve a estar disponible, comparar sus diferencias antes de distribuir.

## 2026-12-31 · v1.10.19 · L6 en revisión

- G comienza sin imanes y B permite pasar al movimiento con base elegida. M conserva el flujo de dos puntos, las copias, las instancias y las series. G G elige un recorrido proyectado por vértice y conserva los identificadores para F9. Rust valida las adyacencias y reutiliza la reconstrucción topológica de Move.
- Rotate usa la referencia exacta o la cara bajo el cursor. Se reservan X/Y/Z y flechas en el mapa privado de Rotate. R R compone dos giros en el marco de la vista. La rotación de elementos recibe la base del objeto para compensar escalas desiguales en la vista previa y la confirmación.
- R B y S B admiten origen, referencia y destino. S con unidad resuelve la distancia final con la restricción activa. Se rechazan longitudes imposibles.
- Blender 4.3.2 con perfil de fábrica. Pasaron cinco bloques de `tests/test_blender_v11019.py -- --stub` con eventos y proyecciones simulados, registro de herramientas real y mathutils. Cubren pivote y teclas, movimiento y base, deslizamiento, Trackball y giro de 90°, escala de 3 cm y restricciones. Pasaron también registro de L1, búsqueda de K13, smoke de L3 y L4, L5 con sustituto, compileall y validación del manifiesto.
- Faltan Cargo, el módulo nativo compatible y pruebas interactivas. No se ha ejecutado Rust ni generado un ZIP. Ver [next_steps.md](next_steps.md). No se modificó Sketch-Engine.

## 2026-12-31 · v1.10.18 · L5 en revisión

- `conversion.py` incorpora dos operadores, disponibles en el menú contextual nativo y panel N. Preparan una malla por cada bloque compartido de la selección. La salida a Blender recupera la geometría sin cortes y quita los datos CAD en objetos y mallas. Las caras simples se reúnen a través de diagonales internas. Los huecos conservan su triangulación.
- La desactivación explícita se identifica en la llamada de `addon_utils.disable` con `default_set=True` y sin actualización interna. La recarga no convierte. Se procesan todas las escenas locales del archivo por malla. Si un corte carece de grafo recuperable se conserva el grupo y se informa del fallo. Verificar esta distinción con la extensión instalada en Blender 5.2.
- Rust recibe vértices por índice, aristas y polígonos con material. Se conserva la posición local f64, la orientación, la adyacencia y los contornos sin cara. SKM8 no cambia. No reutilizar binarios anteriores.
- En Blender 4.3.2 con perfil de fábrica, `tests/test_blender_v11018.py -- --stub` pasó las pruebas de instancias parciales, UV y materiales, aristas duras/suaves, caras alabeadas, cancelación de lote, claves de forma, corte simulado, jerarquía, recarga y desactivación por Preferencias. Se modificaron vértices en Edit Mode, se guardó y reabrió un .blend temporal tras reactivar y se mantuvieron las posiciones. Blender y sus datos eran reales. El sustituto de Rust suministró identificadores y búferes de prueba.
- Pasaron las comprobaciones de L3 y L4 con sustituto del núcleo, registro de L1, búsqueda y navegación de K13 y validación del manifiesto. No hay Cargo ni compilación del núcleo en este entorno. Faltan las regresiones Rust y las pruebas sin sustituto de [next_steps.md](next_steps.md). No se creó ZIP ni se modificó Sketch-Engine.

## 2026-12-31 · v1.10.17 · L4 en revisión

- Dibujo. El círculo de dos puntos reemplaza la entrada Polygon en la barra y el menú. El primer punto fija un extremo del diámetro durante la edición numérica y F9. Se mantiene `Np` en Circle. En B, Ctrl alterna el centro y Alt suspende imanes tras el primer punto. Se conserva Alt+clic inicial para el rotado.
- Selección. Caja por defecto, Circle / Spray con rueda y Lazo. Shift añade, Ctrl resta y Esc restaura. `stroke_targets` devuelve candidatos recortados en coordenadas locales. La proyección se organiza en celdas por gesto. Las caras cóncavas o perforadas pueden tener el centro fuera de la superficie. Los grupos cerrados se evalúan por centro de caja sin prueba individual de oclusión.
- Flip 3D. Alt vincula grupos, Ctrl copia y L cambia el espacio. Se conserva la transformación al reflejar bajo padres con escala no uniforme. Para vincular geometría suelta primero hay que agruparla.
- Pruebas en Blender 4.3.2 con perfil de fábrica y núcleo sustituido. Pasaron `tests/test_l4_smoke.py`, `tests/test_construction_smoke.py`, registro y atajos de L1 y comprobaciones de búsqueda, diseño y navegación de K13. También pasaron compileall y la validación del manifiesto. El sustituto permite probar operadores y objetos de Blender, pero no ejecuta la topología de Rust.
- Pendiente. Sin Cargo ni binario compatible en este entorno. Compilar y probar Rust, ejecutar `tests/test_blender_v11016.py` y `tests/test_blender_v11017.py` con el nuevo núcleo, completar regresiones y QA de viewport de [next_steps.md](next_steps.md). Sin ZIP de L4 ni cambios en Sketch-Engine.

## 2026-12-31 · v1.10.16 · L3 en revisión

- `construction.py`: selección de guías con identidad/huella de elemento; hit-test de puntos, líneas y marcos del corte del nivel editable. Supr/X, borrador y limpieza acotada al grupo; dibujo de selección.
- Section Plane: bloqueo mediante X/Y/Z y flechas, sin colisión con X del mapa de herramienta; normal por inversa transpuesta, colocación con matriz parent inverse, operaciones limitadas al ámbito. Copia y portapapeles de planos; eliminación de hijos con el grupo.
- Cotas: color negro, empties derivados SketchMeasure bajo el grupo, sincronización con malla compartida, carga, Undo/Redo y eliminación de duplicados. No modificar SKM8. Explode preserva guías, puntos y cotas con transformación de coordenadas y estilos.
- **Validación repetida en nube:** compilación sintáctica de Python y `blender -b --factory-startup --python-exit-code 1 --python tests/test_construction_smoke.py` PASS con Blender 4.3.2 y sustituto del núcleo. Comprueba importaciones reales, los 28 tools/98 clases, creación y limpieza de empties, ámbito de cortes y selección de guías. No demuestra integración con Rust ni eventos reales de viewport.
- **Pendiente bloqueante de release:** comparar con la copia Windows cuando vuelva a conectarse; construir con núcleo real, correr `tests/test_blender_v11016.py`, v160, las suites históricas, los cuatro checks offline, viewport de construcción (corte, guía, selector, borrador, niveles, deshacer/rehacer, copia, instancia, explode), validar el ZIP. No hay Cargo ni binario compatibile instalado en la nube; no se generó ZIP ni se modificó Sketch-Engine. Las pruebas anteriores de Windows no se atribuyen a esta reconstrucción.
- Próximo trabajo: cerrar la QA de L3; continuar L4 v1.10.17 según next_steps.md. Conservar todas las fases posteriores.

## 2026-12-31 · v1.10.15 · L2 completada

- Offset múltiple. Los anillos seleccionados comparten el sentido cuando el cursor está dentro de alguno. Si una distancia elimina un anillo completo se rechaza la operación antes de aplicar cambios. Se probaron caras contiguas, separadas, aristas, inversión explícita, colapso y cadenas abiertas.
- Bevel. Los dos límites exteriores quedan marcados HARD. Solo los segmentos interiores se suavizan. Se verificó la secuencia `2cm → Tab → 6 → Shift+Tab → 3cm → Enter`, además de 65 inválido, Retroceso, rueda, Esc, 6s, F9 y deshacer.
- Vértices. En sólido, controles oscuros de 3 px y selección naranja de 5 px, sujetos al factor de escala de la interfaz. Se comprobó que la selección de un punto detrás de una cara falla en sólido y funciona al activar Alt+Z. Las acciones globales siguen operando sobre el conjunto completo dentro del corte.
- Validación. Pasaron 91 pruebas Rust, 33 suites Blender 5.2.0 LTS, cuatro controles offline, validación de fuentes e instalador y los recorridos `--vertices`, `--mouse`, `--tools-precision` y `--transform-precision`. En Blender 4.4.3 pasaron `--install-only` y `--vertices`. Todos los perfiles de prueba fueron temporales.
- Instalador Windows x64 de 1 292 990 bytes, SHA-256 `d28f8453f22dc67ad775ac8ccaf95b7eb0396656e6630f77e2d62a5129545c4c`. Distribuir por separado del repositorio público.
- Quedan pendientes el teclado físico, Blender 4.2 y la integración de Sketch-Engine. En particular hay que medir el coste de la oclusión adicional por rayos durante el dibujo de vértices en escenas densas con ese motor. No se modificó Sketch-Engine.


## 2026-12-31 · v1.10.14 · L1 completada

- Las 28 herramientas muestran etiquetas cortas. Se conservan identificadores y mapas privados para proteger Select, Rotate y Scale nativos. El filtro reversible de la barra T oculta solo las cinco primitivas nativas al editar CAD.
- Enter y Enter numérico abren el grupo seleccionado en el nivel actual. Se respetan bloqueos, objetos nativos, grupos ya abiertos y confirmación de medidas. Doble clic y Esc siguen disponibles.
- Atajos nuevos en la [tabla de uso](../README.md). Plano de corte usa Shift+Alt+S y Ejes usa Shift+Alt+X. Se mantienen los ajustes personalizados y Alt+C.
- `build.ps1` completó 90 pruebas Rust, compilación Release, 32 suites en Blender 5.2.0 LTS y validación de fuentes y ZIP. Pasaron los cuatro `check*_offline.py`. El núcleo no tiene cambios de código.
- En perfiles temporales de Blender 5.2 pasaron instalación y reinicio, recorrido general, `--workspace` con BS_QA_UI_SCALE 1 y 1.5, `--mouse`, `--interaction`, `--draw` y `--add-menu`. Se comprobó el rectángulo de 2 × 1 y la entrada al subgrupo, los cuatro modos de Push/Pull y la restauración de las herramientas nativas. En Blender 4.4.3 se ejecutaron `test_blender_v11014.py` y `--workspace`.
- Instalador Windows x64 de 1 291 740 bytes, SHA-256 `58c67f0d16b85121643840f0a4054bb2fd09751ef5cf54e63a2f8a870342a6a1`.
- Pendientes para después de L6 según el plan vigente. Revisar el perfil y teclado físico latinoamericano, repetir Fase 3 con `37f2f359...` y probar Blender 4.2 cuando haya ejecutable. Se conservan los resultados previos de J6/R. Sketch-Engine permanece separado.

## 2026-12-31 · v1.10.13 · K13 · Menú `Shift+A` y validación J6/R

- **Diagnóstico reproducido sobre la base `v1.10.12` (Blender 5.2.0 LTS vs 4.4.3).**
  - Con ventana `1160 × 610` (`region = 947 × 461`), `BS_QA_UI_SCALE=1.5` (escala efectiva `1.875` con monitor al 125 %) y cursor en el centro `(476, 327)`, `--draw` falló en `search('arco', 'arc')` eligiendo `arc_3pt_tool`.
  - Se inspeccionaron capturas paso a paso y se confirmaron tres causas:
    1. **Desbordamiento de `VIEW3D_MT_sketch_add`:** en una sola columna (~22 filas ≈ `825 px` a `1.875×`), el menú superaba la altura de `610 px` y ocultaba `Arco` y `Construcción` tras la flecha `▼`.
    2. **Bug de `ui_searchbox` en Blender 5.2 (`SEARCH_ON_KEY_PRESS`):** Blender 5.2 fija el buscador en 10 filas (`~475 px` a `1.875×`), lo recorta hacia arriba situando la **fila 2** justo bajo el cursor estático `(476, 327)` (`283 px` desde arriba), y al pulsar la segunda letra (`r`) roba el foco a la fila 2. Se verificó que el mismo fallo ocurre en el `Shift+A` nativo de Blender 5.2 (`"light" → Spot`, `"cube" → Metaball Cube`), en un menú mínimo de 4 elementos y en un menú compacto con submenús; en Blender 4.4.3 teclear `'r'` restablece el foco en la fila 0 (`arc_tool`).
    3. **Duplicados de `Recientes` en la búsqueda:** al repetirse en el menú nativo, una herramienta usada recientemente aparecía duplicada por delante de la coincidencia principal.
- **Solución implementada (solo Python; sin cambios en `rust_core/`, `viewport_overlay.py`, `materials.py` ni `tools_toolbar.py`).**
  - `blender_addon/add_menu.py`: módulo autocontenido con normalización sin tildes ES/EN (`normalize_search_text`, `split_draw_aliases`), filtrado y clasificación determinista sin duplicados (`filter_draw_entries`: alias exacto > prefijo > palabra > subcadena > multitoken > clave > difuso solo de respaldo), cálculo puro de geometría segura y 2 columnas adaptativas (`compute_safe_region_bounds`, `compute_add_menu_layout`), render GPU temático de Blender con iconos vectoriales CAD limpios, foco inmune al cursor estático (`_hover_locked` hasta desplazamiento real `≥ 3*ui`), navegación por teclado/rueda/clic y `cleanup_add_menu_handlers()` conectado en `unregister()`.
  - `blender_addon/shortcuts.py`: `SKETCH_OT_choose_drawing` añade `interactive=BoolProperty(default=False)` para lanzar el menú modal desde `Shift+A` (`SKETCH_OT_shortcut_action.invoke`) conservando exactas las **98 clases**, **28 herramientas**, etiquetas, orden y atajos; `VIEW3D_MT_sketch_add` usa 2 columnas equilibradas en UI real (cabe entero en `610 px` a `1.875×` sin desplazamiento) manteniendo respaldo lineal para mocks sin `.row()`.
- **Validación ejecutada.**
  - `build.ps1`: **90/90** pruebas Rust, compilación Release + `sketch_core.pyd` propio, **31/31** suites headless en Blender 5.2.0 LTS (incluida `test_blender_v11013.py`), validación de fuentes y ZIP `sketch_mode_core-1.10.13.zip` (`1 290 637` bytes, SHA-256 `f67dc5ca8c548d15078299201c587d1ea41a48c81e0463d33b5f8d6f66fd6f82`).
  - 4 suites Python externas offline (`check_v197`, `check_v198`, `check_v199`, `check_v1103`): todas `PASS`.
  - Blender 4.4.3: `test_blender_v11013.py`, `test_blender_v11010.py`, `test_blender_v1100.py`, `test_blender_v181.py`, `--install-only` (`BLENDSKETCH RESTART PASS 4.4.3`) y `--draw` sin modificar en `1160 × 610` con `BS_QA_UI_SCALE=1.5` (`BLENDSKETCH VIEWPORT PASS`).
  - Perfiles temporales de Blender 5.2.0 LTS (monitor 2):
    - `--install-only` (`BLENDSKETCH RESTART PASS 5.2.0 LTS`).
    - `--add-menu` (`tests/viewport_add_menu.py`) en `1160 × 610` con `BS_QA_UI_SCALE=1.5` (`UI 1.875`) y `1.0` (`UI 1.25`): ambos `PASS` (incluyendo `"arco"` con microtemblor de ratón y con `arc_3pt` en `Recientes`, `"arco 3"`, `"rect"`, `BackSpace + Down`, clic directo en 2 columnas y retorno al `Shift+A` nativo `"monkey" → Suzanne`).
    - `--draw` sin modificar: `PASS` en `1160 × 610` con `BS_QA_UI_SCALE=1.0` y en `1160 × 825` con `BS_QA_UI_SCALE=1.5`. En `1160 × 610` con `BS_QA_UI_SCALE=1.5` pasaron las 7 búsquedas CAD (incluida `"arco" → sketch_mode.arc_tool`) y la creación del octágono/escala cero/geometría oculta; únicamente la línea final 129 (`Shift+A` nativo de Blender fuera de CAD buscando `"cube"`) cae en el bug nativo de `ui_searchbox` de Blender 5.2 eligiendo `Metaball ▸ Cube` (fila 2) en lugar de `Mesh ▸ Cube` (fila 0).
    - Regresión Viewport en Blender 5.2: `--mouse` (J4 `Shift+N` + J5 Bisel rueda/`6s`/`2cm`/F9/vinculada + I2/I4/I6), `--interaction`, `--vertices` y `--scale-precision` — todos `BLENDSKETCH VIEWPORT PASS`.
  - **Validación J6/R (`tests/viewport_sections.py`):** ejecutadas las **4 variantes** (`default`, `--reverse-names`, `--unique`, `--cad-only`) en directorios independientes con `sketch_mode_core-1.10.13.zip` y `D:\workspace\Sketch-Engine-f01\dist\sketch_engine-0.5.16.zip` (SHA-256 `0b3c2bf6...`, sin modificar el motor). Todas terminaron con `PHASE R PASS` y capturas revisadas visualmente en Workbench y Sketch-Engine (corte compartido, cambio de instancia activa, `Alt+H`, `Alt+Z` y cortes independientes en `--unique`).
- **Límites y pendientes.**
  - El bug nativo de `ui_searchbox` de Blender 5.2 en ventanas de `610 px` con escala `1.5` sigue afectando al propio menú `Add` nativo de Blender fuera de BlendSketch (p. ej. línea 129 de `--draw` en `1160 × 610` `1.5×`).
  - Durante el menú `Shift+A` abierto, `WorkSpaceTool.draw_cursor` de Blender sigue dibujando el icono de la herramienta activa porque `test_blender_v150.py` exige la identidad exacta del callback en `viewport_overlay.py` (que se mantuvo intacto para no alterar contratos de Fase 3/R).
  - La limitación de recorte compartido en instancias con el mismo bloque `Mesh` en Blender permanece documentada como diseño explícito (usar **Hacer único** para cortes simultáneos distintos).
  - Siguen pendientes: QA manual en perfil habitual con teclado físico latinoamericano, repetición de `phase3_integration.py` con el ZIP `37f2f359...` y Blender 4.2 cuando haya ejecutable.

## 2026-12-31 · v1.10.12 · K12 · Escala por dimensión

- **Mediciones reproducidas en la base `v1.10.11` (Blender 5.2.0 LTS).** En la jerarquía de K10 (`parent` rot `(0.4, 0.1, 0.8)` escala `(2.0, 0.5, 3.0)`, `child` rot `(0.0, 0.5, 0.25)` escala `(1.7, 0.65, 1.0)`, ángulos entre columnas de `child.matrix_world` `120.72°`, `102.88°`, `110.69°`, y `sketch_axes_custom=True`):
  - Dirección `CUSTOM` en Rust bajo cizalla (`element_mode=True`, objetivo `1.5 m`): `SketchAxis_X` (`9.4078 m`) quedaba en **`7.9025 m`**, `SketchAxis_Y` (`3.0227 m`) en **`2.8465 m`**, `SketchAxis_Z` (`3.3900 m`) crecía a **`3.6698 m`** y `Diag_110_w` (`9.3618 m`) quedaba en **`5.6524 m`**.
  - Diferencia caja (`AABB`) vs vértices reales: triángulo oblicuo en hijo con cizalla `edge1` (`8.7422` vs `7.2782 m`), `edge2` (`4.8972` vs `3.0013 m`), `world_X` (`4.4992` vs `2.4637 m`), `tri_normal` (`1.0845` vs `0.0000 m`); cara rectangular oblicua `face_normal` (`10.3260` vs `0.0000 m`); círculo de radio `1 m` girado 45° en `World X` y `Custom 45°` (`2.8284` vs `2.0000 m`, +41.4 %); padre cerrado `Outer` con hijos girados (`World X` `9.5155` vs `5.5387 m`, `World Y` `8.3057` vs `5.7215 m`, `World Z` `10.4131` vs `8.5845 m`).
  - Descarte silencioso de cizalla en grupos cerrados de Blender: al asignar `new_mat` oblicua a `child.matrix_basis` (TRS ortogonal) para pedir `2.5000 m` en `Sketch Axis X` del padre (`7.3081 m`), Blender convertía la matriz deseada (`122.61°`, `102.24°`, `121.38°`) en **`5.2649 m`** (error `0.7157` en matriz).
- **Corrección implementada (Rust + Python).**
  - `rust_core/src/operations.rs` y `rust_core/src/lib.rs`: añadido `linear_local: Option<DMat3>` (opcional al final de `preview_scale_selection` y `apply_scale_selection`) para pullback lineal exacto `L_loc = A⁻¹ M_w A`, y nuevo `measure_world_spans` sobre vértices reales (selección o grafo completo). Los 4 casos `CUSTOM` bajo la matriz K10 pasan a dar **`1.500000 m`** exactos con perpendiculares invariantes.
  - `blender_addon/hierarchy.py`: `compute_hierarchy_local_bounds` usa `KERNEL.measure_world_spans` en hijos CAD.
  - `blender_addon/transform_history.py`: añade `bake_group_scale` (reutilizado por `flatten_group`).
  - `blender_addon/operators/scale.py` y reexportaciones en `modal_tools.py`: soporte de `Sketch Axes` (`Alt+X`), medición real de vértices (`measure_scale_target_spans`), política híbrida para grupos cerrados con cizalla (`matrix_has_shear`: hornea en Rust si es hoja única `users <= 1` sin hijos; bloquea con aviso claro si es instancia compartida o tiene hijos), etiquetas claras junto al cursor y cabecera (`Medida X`, `Mayor XY (X)`, `Mayor (X)`, `Medida eje`, `Lado X`, `Diag. XY`, `Diag. 3D`, y `Sin extensión en este eje` en extensión cero), y `tag_all_view3d_redraw` para sincronizar varias vistas 3D. Se conservan `Escala` para factores sin unidad, `Scale 0`, `-1`, pivote central y contratos AST de `v181`/`v199`.
- **Validación ejecutada.**
  - `build.ps1`: **90/90** pruebas Rust (`test_measure_world_spans_sheared_and_oblique` y `test_scale_selection_linear_local_pullback_sheared` incluidas), compilación Release + `sketch_core.pyd` propio, **30/30** suites headless en Blender 5.2.0 LTS (incluida `test_blender_v11012.py`), validación de fuentes y ZIP `sketch_mode_core-1.10.12.zip` (`1 279 705` bytes).
  - 4 pruebas Python externas offline (`check_v197_offline.py`, `check_v198_offline.py`, `check_v199_offline.py`, `check_v1103_offline.py`): todas `PASS`.
  - Blender 4.4.3 en segundo plano: `test_blender_v11012.py`, `test_blender_v191.py`, `test_blender_v193.py` y `--install-only` (`BLENDSKETCH RESTART PASS 4.4.3`).
  - Perfiles temporales de Blender 5.2.0 LTS (monitor 2, `1160 × 640`): `--install-only` (`BLENDSKETCH RESTART PASS 5.2.0 LTS`), `--scale-precision` con `BS_QA_UI_SCALE=1.0` (efectiva `1.25`, división horizontal: `BOTTOM (70, 949, 266)`, `TOP (0, 599, 266)`) y `BS_QA_UI_SCALE=1.5` (efectiva `1.875`: `BOTTOM (105, 947, 244)`, `TOP (0, 422, 243)`), además de `--tools-precision`, `--transform-precision`, `--measures`, `--interaction`, `--mouse`, `--rectangle-snap` y `--plane` (todos `BLENDSKETCH VIEWPORT PASS`).
  - Diagnóstico de división vertical en `1160 px` a escala `1.875`: el panel `N` nativo ocupa `525 px` y en una mitad estrecha deja `0 px` o `136 px` (`available = 68.5 < 75.0`), por lo que `viewport_overlay.py` evita correctamente dibujar encima del panel; el caso 4 se cambió a división horizontal (`~947 px` de ancho).
- **Límites y pendientes.**
  - **Fase 3 (`Sketch-Engine`):** no se repitió `phase3_integration.py` en `1.10.12` porque la única copia fuera de `Sketch-Engine-Dev-Modificado` (`Sketch-Engine-f01/dist/sketch_engine-0.5.16.zip`) es la compilación `0B3C2BF6...` de Fase R y no la `37f2f359...` de Fase 3. No se modificaron `viewport_overlay.py`, `materials.py` ni `SKM8`.
  - No se modificó ni ejecutó prueba física con teclado latinoamericano ni en el perfil habitual. Blender 4.2 sigue ausente. Siguen abiertas la incidencia de `Shift+A` (`"arco"` en `1160 × 610` a escala `1.5`), J6/R (cortes distintos en instancias) y la QA adicional de K11 en escenas densas del usuario.

## 2026-12-31 · v1.10.11 · K11 · Rectángulo sobre cara

- Reproducción en la base. Con una cara en Z=1 y una arista en Z=0, la consulta global elegía el extremo de atrás incluso a 12 px del cursor. También ganaban el punto medio y el origen. Al iniciar, el operador podía tomar los ejes de la cara y la profundidad del punto trasero. Al arrastrar, proyectaba cualquier imán al plano, con desplazamientos visibles en perspectiva. El umbral de cuadrado del 3,5 % crecía con el tamaño del dibujo.
- Corrección. Rectángulo normal B identifica la superficie CAD frontal y obtiene sus ejes a partir de las tangentes transformadas. Si Shift+W está activo, usa ese plano. La segunda esquina mantiene el plano de la primera salvo un cambio de eje. Se filtra a 10 micras del plano antes de ordenar candidatos. Una esquina válida a 4 px prevalece sobre otra oculta a 0 px. Se omiten extensiones y referencias memorizadas para esta herramienta.
- El radio independiente es 6 px, máximo 20. Para puntos medios se toma 80 % y para aristas y guías lineales 50 %. El radio 0 o Ctrl suspenden los imanes y la ayuda automática de cuadrado. Shift mantiene el cuadrado explícito. Se conserva el límite relativo y se añade un tope de 2 px en pantalla. La entrada numérica tiene prioridad. La ruta general de las demás herramientas conserva sus parámetros.
- Validación. build.ps1 pasó 88 pruebas Rust, compilación release, 29 suites en Blender 5.2.0 LTS y validación de manifiesto y ZIP. Cargo avisó al normalizar rutas y finalizó correctamente. Pasaron cuatro pruebas externas y test_blender_v11011.py también en Blender 4.4.3. Se comprobaron radios, controles de imán, ejes con cizalla, suavizado, edición de aristas ocultas y descarte de guías traseras.
- Pruebas del ZIP en perfiles temporales de Blender 5.2. --rectangle-snap pasó a escalas de Blender 1 y 1,5. Se simularon clic y arrastre sobre una cara frente a dos puntos, vista ortográfica y perspectiva, Ctrl, Shift, radio cero, retorno del imán y cancelación. Se compararon los cuatro vértices con la vista previa. Pasaron --interaction, --plane, --precision, --measures, --tools-precision, instalación y reinicio. La prueba [Fase 3](render_engine_spec.md#9-integración-de-fase-3) con la copia de pruebas 0.5.16 pasó sin cambios de píxeles en los indicadores registrados.
- Incidencia separada de Shift+A. Con ventana de 1160 × 610 y escala de Blender 1,5, --draw eligió arc_3pt_tool en vez de arc_tool al buscar “arco”. Se reprodujo también con el instalador 1.10.10. En 1.10.11 pasó con la misma escala y una ventana de 1160 × 825. También pasó a escala 1 en 1160 × 610. No se modificaron los menús de curvas.
- Límites. El filtro usa el plano CAD y no la profundidad completa del renderizador. No cubre toda posible oclusión de una referencia coplanar por un tercer objeto. Las mallas de Blender siguen disponibles mediante Shift+W. El rectángulo con plano temporal también exige referencias coplanares. No se alteró el rectángulo rotado ni se probó la escena concreta del usuario. Faltan pruebas físicas de sensación, densidad y zoom extremo.

## 2026-12-31 · v1.10.10 · K10

- Reproducidos en Blender 5.2 el signo + persistente al cambiar Move por Línea sin indicar otra insignia y la herramienta sketch_mode.select_tool al vaciar la pila con exit_all_sketch_contexts. Se limpia el estado transitorio al salir y se recupera la herramienta nativa si se cierra la edición con contexto. La prueba verifica builtin.move y la salida desde un hijo.
- Reproducido el desfase del icono usando la proyección de ventana y la posición de la región. Ajustadas las coordenadas, el tamaño del icono, las etiquetas de inferencia y las medidas entre los paneles T y N. En una vista de 500 × 80 con cursor (200,52) y aviso de 180 × 28, la posición pasó de (214,46) a (240,46) para dar espacio al icono.
- En Clásico, los errores acompañan al valor en la vista de origen y se conserva el sufijo si falta espacio. En Rectángulo girado se actualiza el encabezado al fallar la base o el ancho y ángulo. Se reconoce el segundo campo separado por punto y coma. Se resaltan los modos activos en Shift+A, Tab y Alt+P. V permite buscar por nombre.
- build.ps1 pasó 86 pruebas Rust, compilación release, 28 suites Blender 5.2.0 LTS, validación del origen y del instalador. Cargo avisó al normalizar rutas de D: y terminó correctamente. Pasaron las cuatro suites externas, instalación y reinicio. En Blender 4.4.3 se ejecutó la suite nueva test_blender_v11010.py. Incluye una jerarquía girada con escalas no uniformes y ejes personalizados. Se comprobó el marco de referencia, queda por medir el resultado de escala en ese caso combinado.
- En Blender 5.2 con perfiles desechables pasaron --draw, --vertices, --measures, --plane, --precision, --transform-precision, --tools-precision, --mouse y --interaction. Durante K10 se corrigieron las coordenadas del cursor, luego se repitió --interaction en las cuatro escalas, --vertices con búsqueda, F9 por ratón y --precision. V → ampliar → Enter cambió de uno a cuatro puntos. Se verificaron Tab y Shift+A nativos fuera de grupo.
- En el monitor al 125 %, los factores de Blender 0.8, 1, 1.2 y 1.5 produjeron tamaños efectivos de 100 %, 125 %, 150 % y 187,5 %. Se capturaron las posiciones de iconos y medidas en las cuatro esquinas con el panel N abierto, la entrada parcial 2.5;1c y su corrección. Eventos de teclado y ratón simulados. Falta revisión física de teclado y lectura visual manual, Blender 4.2 y prueba en varias vistas.
- [Fase 3](render_engine_spec.md#9-integración-de-fase-3) pasó con la copia de prueba de Sketch-Engine 0.5.16 y el contenido del ZIP de K10. Mismos conteos de K9. Sin cambios en motor, Rust, SKM8, materiales ni perfil habitual. J6/R de cortes distintos por instancia sigue aparte.

## 2026-12-31 · v1.10.9 · K9

- Implementadas las medidas durante el dibujo de arcos y rectángulos girados. La flecha exacta evita el imán de semicírculo. El arco de tres puntos admite ajuste del radio antes de confirmar. Una entrada inválida se puede corregir con Retroceso.
- La cinta muestra la posición de la guía a la distancia escrita. El transportador confirma el ángulo efectivo de la vista previa. El reescalado del grupo tras medir sigue requiriendo Enter. Se conservan los modos de escala cero, espejo, jaula con Ctrl y segmentos de bisel con rueda. La escala rápida con unidades usa la dimensión de referencia en el eje activo o la mayor de las dimensiones habilitadas. El eje personalizado usa la proyección de la caja.
- Pasaron 86 pruebas Rust, compilación release, cuatro suites externas, 27 suites headless en Blender 5.2.0 LTS, validación de fuentes y ZIP, instalación y reapertura. Blender 4.4.3 pasó test_blender_v1109.py. En perfiles temporales de Blender 5.2 pasaron --tools-precision, --transform-precision, --precision, --measures y --plane.
- El nuevo recorrido compara los vértices de la malla con los tres tipos de arco y el rectángulo girado. También prueba una guía de 50 cm, pendiente 1:12, escala de 3 m a 1,5 m, bisel inválido y cancelación, jaula de 2 m con pivote central y reescalado con cinta de 2 m a 1 m.
- Repetida la [integración de Fase 3](render_engine_spec.md#9-integración-de-fase-3) con Sketch-Engine 0.5.16 sobre los ZIP de BlendSketch 1.10.8 y 1.10.9. Se obtuvieron los mismos recuentos de píxeles en ambas pruebas. El código del motor, los materiales, Rust y el formato SKM8 se conservaron.
- Quedan por validar el teclado físico, el perfil habitual, las escalas de interfaz, Blender 4.2, la interacción manual de F9 y los recortes de instancias J6/R. No se repitieron todas las pruebas de interfaz históricas. El recorrido de Fase 3 mide imágenes del motor con una escena de prueba y no sustituye la comprobación visual del viewport en proyectos grandes.

## 2026-12-30 · v1.10.8

- **K8.0 — Validación y overlay.** Se endurecieron `parse_vcb_length_meters` y `parse_vcb_angle_or_slope_rad` en `operators/input.py` (rechazando signos dobles, entradas sin dígitos como `"` solo, pendientes con signos internos y valores no finitos) y se añadieron `signed_vcb_length` y `signed_vcb_angle_rad` con mensajes de dominio claros. `_measure_content` en `viewport_overlay.py` reconoce series sufijas (`5x`, `5*`) y `_draw_move_preview` acepta tanto `Vector` como `Matrix` 4×4 para reutilizar lotes GPU cacheados en copias de `Rotate`.
- **K8.1 — Move y series (`operators/transform.py`).** Se unificaron `_refresh_dragging`, `_accept_drag` y `_accept_post_array`. El fallback al cielo usa `get_working_axes_world` (respeta `Sketch Axes`). Se añadieron `is_array_input` y el guard `pointer_moved` (evita desplazamientos aleatorios por redondeo subpíxel antes de mover el ratón o bloquear un eje). Se corrigió el bloqueo `X` cuando `typed_buffer` contiene unidades (`50cm` + `X` bloquea eje rojo; `5` + `X` mantiene `5x`), se limpió `typed_buffer` al entrar en `POST_ARRAY` tras clic y se conservó la entrada inválida con `measure_error` hasta corregirla con Retroceso. `_array_char` ignora `Ctrl`/`Alt`/`oskey`.
- **K8.2 — Push/Pull clásico y múltiple (`operators/extrude.py`).** Se añadió `_multi_push_pull_local_params` compartido entre `_refresh` y `execute` para mantener paridad exacta en grupos escalados o girados. Se unificó `_accept` para clic, arrastre y Enter (con y sin texto). Se añadió `Alt` al soltar (`alt_pending`) para que `Alt+Z` no alterne *Espesor uniforme*, `TAB` actualiza `base_highlight_world` y `avg_normal_world`, y en modo `VECTOR` los bloqueos `X/Y/Z` y `DOWN_ARROW` funcionan incluso tras escribir una distancia. El doble clic de repetición se desactiva mientras hay entrada activa.
- **K8.3 — Offset (`operators/offset.py`).** Se añadió `_offset_plane_scale` para convertir metros mundiales a locales en grupos escalados (usando `get_effective_world_matrix` también en selección) manteniendo compatibilidad con tokens F9 heredados sin `normal_local`. Se unificó `_accept`, se conserva el texto inválido y se marca `Distancia excesiva` si Rust no devuelve contornos, dejando el grafo intacto. Se desactivó el doble clic de repetición cuando hay entrada activa o en modo selección, y se permitió pasar `Alt+Z`.
- **K8.4 — Rotate y series radiales (`operators/transform.py`).** Se añadió `parse_rotate_char` (soporta `:`, `%`, `°`, teclado latinoamericano y filtros de modificadores). `_refresh_step2_rotate` aplica la entrada numérica/pendiente al transportador, a la vista previa de elementos y a la vista previa cian de grupos copiados (`move_preview` con matriz de rotación 4×4). Se unificaron `_accept_step2` y `_accept_step3`, `BACK_SPACE` refresca la vista previa, `step == 3` permite salida por `F9`/`DEL`/`SPACE`/herramientas y el bloqueo `X` se reserva a `typed_buffer.isdigit()` para sufijos `3x`.
- **Reexportaciones y compatibilidad.** Las seis funciones nuevas (`signed_vcb_length`, `signed_vcb_angle_rad`, `is_array_input`, `parse_rotate_char`, `_multi_push_pull_local_params`, `_offset_plane_scale`) se reexportaron en `modal_tools.py` para cumplir el contrato de `test_blender_v181.py`. No se modificó `rust_core/` (tras respetarse la denegación de lectura sobre `operations.rs`); la paridad `preview == apply` del núcleo compilado se comprobó en `tests/test_blender_v1108.py`.
- **Dos hallazgos reales corregidos durante la QA de Viewport.** (1) Al iniciar `Move` con `G` en un vértice y teclear `50cm` sin mover el ratón, el redondeo subpíxel en el snap (`~6 mm` en `+Y`) elegía dirección automáticamente en vez de mostrar `"Marca la dirección"`; resuelto con `pointer_moved`. (2) Al tener `50cm` escrito en `Move` y pulsar `X`, la tecla se interpretaba como sufijo multiplicador (`50cmx`) en vez de bloquear el eje rojo; resuelto limitando el sufijo a `self.typed_buffer.isdigit()` en `Move` y `Rotate`.
- **Verificación ejecutada sobre `D:/workspace/BlendSketch-1.10.8`:**
  - `build.ps1`: 86/86 pruebas unitarias Rust (`cargo test --offline --no-default-features`), compilación Release, `.pyd` actualizado, **26/26** suites headless en Blender 5.2.0 LTS (incluida la nueva `test_blender_v1108.py` y `test_blender_v181.py`), `extension build`, `extension validate` (fuentes y ZIP) y verificación SHA256 de `dist/sketch_mode_core-1.10.8.zip`.
  - 4 suites Python externas: `check_v197_offline.py`, `check_v198_offline.py`, `check_v199_offline.py`, `check_v1103_offline.py` (todas PASS).
  - Blender 5.2.0 LTS en perfiles temporales (monitor 2, `BS_QA_Y=900`, `BS_QA_HEIGHT=640`): `--install-only` (`RESTART PASS`), `--transform-precision`, `--precision`, `--measures`, `--copy`, `--linked` (malla densa 106.260 aristas, mediana `0.558 ms` / `0.563 ms`), `--draw` y `--plane` (todos `BLENDSKETCH VIEWPORT PASS`).
  - Blender 4.4.3 en segundo plano: `test_blender_v1108.py` (`V1.10.8 PASSED`) y `--install-only` (`BLENDSKETCH RESTART PASS 4.4.3`).
- **Pendiente / no ejecutado:** Blender 4.2 (no existe el ejecutable en `C:\Program Files\Blender Foundation\Blender 4.2\blender.exe`), teclado físico y escala de interfaz del perfil habitual, recorridos `--mouse`/`--faces`/`--cleanup`/`--vertices`/`--materials` no repetidos en v1.10.8, y validación conjunta independiente con Sketch-Engine.

## 2026-12-30 · v1.10.7

- K7 amplía las medidas de K6. Línea, Rectángulo, Círculo y Polígono actualizan el contorno al teclear y confirman con clic o Enter. Rectángulo permite escribir 2,5;1,2 para lados de 2,5 m y 1,2 m. Las entradas incorrectas se pueden corregir antes de crear geometría. La cantidad de segmentos o lados se previsualiza antes de aceptar la configuración.
- Se verificó el análisis de medidas en Blender 4.4.3 y 5.2.0 LTS. En la interfaz de Blender 5.2 la prueba --precision comparó los vértices en coordenadas mundiales con la vista previa de un rectángulo, una línea de 50 cm, un octágono de 50 cm de radio y un círculo de 24 segmentos y 25 cm de radio. Se comprobaron medidas incompletas, radio cero, número de lados inválido y corrección con Retroceso.
- Pasaron la instalación y reapertura, --precision, --measures, --draw y --plane con perfiles temporales y eventos simulados. Se mantuvieron el código fuente Rust, el formato SKM8 y la integración de materiales. Pendientes el teclado físico, la escala de interfaz habitual, Blender 4.2 y la validación conjunta con Sketch-Engine.

## 2026-12-30 · v1.10.6

- K6. El indicador de medida en la región 3D activa sigue al ratón independientemente de la captura. Muestra en azul el valor en vivo y en amarillo la entrada del teclado. El panel N de BlendSketch permite elegir entre Junto al cursor, Al escribir y Clásico. Las medidas usan los valores de las herramientas existentes. Se conserva el núcleo Rust, el formato SKM8 y el panel de materiales de la versión anterior.
- La prueba de K6 en Blender 4.4.3 y 5.2 verificó entrada, cancelación, modos, unidades y 150 posiciones con cinco escalas de interfaz. Con el instalador en perfiles temporales de Blender 5.2 se comprobó un rectángulo de 2 × 1,5 m, la entrada 50cm de línea, Retroceso, Esc, los segmentos de círculo, el bisel con 6s y 2cm, la escala cero y una serie de Move con *5.
- Se verificaron la reapertura del ZIP instalado, los recorridos de dibujo, copias y plano de trabajo. Se utilizaron eventos simulados en la segunda pantalla. Quedan por comprobar el teclado y el perfil habituales, Blender 4.2 y la visualización conjunta con Sketch-Engine.

## 2026-12-30 · v1.10.5

- Se integraron la fase 2 de materiales del usuario y K5. Se conserva el código de viewport_overlay.py de la versión modificada. El núcleo de Rust sigue siendo el de K5. Se mantienen las 28 herramientas y se registran 98 clases.
- El panel de materiales filtra por nombre, muestra doce resultados por página y reconoce las asignaciones por objeto. El cambio o retiro de una textura desconecta las cadenas PBR del complemento y mantiene enlaces nativos independientes. Cambiar las dimensiones de una imagen conserva su fuente de coordenadas, los reflejos de X e Y y el factor Z.
- La importación valida primero el conjunto de imágenes y separa las copias sRGB y Non-Color de un mismo archivo. Las pruebas cubren un PNG dañado, los cambios de normal a bump y a color simple, el filtro de 51 materiales y la selección de vértices en una malla pintada con UV.
- Se probaron materiales, K5 y su integración en Blender 4.4.3 y 5.2.0 LTS. En perfiles temporales de 5.2 se verificaron el ZIP tras reiniciar, ambas pestañas de materiales, la paginación, Deshacer y Rehacer de vértices y Shift + A con eventos simulados.
- Sigue K6 en v1.10.6. Quedan pendientes la validación conjunta con Sketch-Engine, el perfil habitual del usuario y Blender 4.2.

## 2026-12-30 · Fase 2 Materiales (sobre v1.10.3)

- Panel dedicado `VIEW3D_PT_blendsketch_materials` (`N -> BlendSketch -> Materiales (Paint Bucket)`) con pestañas **En el modelo** y **Biblioteca**, creación de materiales desde color o desde imagen/pack PBR (`sketch_mode.create_textured_material`), y editor en vivo para cualquier material nativo de Blender (`Color / Tinte`, `Opacidad`, `Ancho/Alto (m)` con bloqueo de proporción y sección colapsable `Ajustes PBR` para Cycles/EEVEE).
- Detección automática de mapas hermanos (`roughness`, `metallic`, `normal`, `bump`/`height`) en `Non-Color` compartiendo `Sketch_Mapping` (`1 UV = 1 m`), con `Sketch_Tint` (`MIX RGBA MULTIPLY`) compatible con `Sketch-Engine` Fase 1 (`Blanco / Color / Textura`).
- Los getters del editor y el dibujado del panel son de solo lectura y nunca crean materiales automáticamente. Se conservaron las 28 herramientas de `TOOLS`, el formato `SKM8` y `rust_core`.

## 2026-12-30 · v1.10.4

- K5. En modo Vértices, V abre un menú que también está en Tab, en la cabecera y en el panel N. Ctrl y las teclas más y menos del teclado numérico amplían y reducen la selección. Los tres atajos se pueden personalizar.
- El núcleo Rust recorre vecinos, componentes y caminos de mínima longitud mundial. Tiene en cuenta los cortes y la edición de geometría oculta. La selección por cota global parte de un punto. El plano temporal de K4 permite seleccionar puntos coplanares sin selección previa. Ambas consultas usan una tolerancia de 0,1 mm.
- Se probó la selección en Blender 4.4.3 y 5.2.0 LTS, incluida la conservación de los datos SKM8 y la revisión. El ZIP se instaló en perfiles temporales de Blender 5.2 y se verificó su activación tras reiniciar. En la segunda pantalla, con eventos simulados, se comprobó el paso de uno a cuatro puntos, Deshacer, Rehacer, reducción a un punto, apertura de V y cancelación. También se repitió la prueba de dibujo de Shift + A.
- Sigue K6, entrada de medidas junto al cursor. Quedan pendientes el teclado físico, las preferencias habituales, Blender 4.2 y la validación independiente de Sketch-Engine.

## 2026-12-30 · v1.10.3

- K4. Shift + W, Tab y panel N permiten fijar un plano de dibujo a partir de una cara visible de Blender o de BlendSketch, tres puntos o los ejes del grupo. R gira el marco 90°. Esc conserva el anterior, Retroceso libera el plano y el panel N ofrece el mismo control.
- El plano se almacena temporalmente en el espacio local del grupo activo y se libera al cambiar de grupo o cargar un archivo. No depende de que la cara original siga visible. La proyección se limita al dibujo. Se conservan los ejes habituales de las transformaciones y los datos SKM8.
- El motor de inferencias en Rust distingue el vértice real de su proyección y conserva la guía de origen. Las pruebas cubren 120 combinaciones de posición, bloqueo y pendiente, además de los rayos paralelos y las guías de otro grupo. La prueba v1.8.1 detectó dos funciones sin exportar en modal_tools y pasó después de reexportarlas.
- Se verificó el marco con grupos rotados, escala no uniforme e instancias en Blender 4.4.3 y 5.2.0 LTS. En la segunda pantalla se usaron eventos simulados con el ZIP en perfiles temporales de Blender 5.2. Se comprobó un rectángulo de 2 × 1 m, un círculo y una línea sobre la misma pendiente, incluso después de ocultar la malla de referencia. Se repitió el recorrido de dibujo con Shift + A y la instalación con reinicio.
- Quedan por verificar el teclado y la escala de interfaz del perfil habitual, Blender 4.2 y las pruebas independientes de cortes de instancias en Sketch-Engine. La próxima fase K5 corresponde a selección avanzada de vértices.

## 2026-12-30 · v1.10.2

- K3. Clean Up desde Alt + C, Tab, panel N y menú contextual. El informe se inicia en la selección o el grupo si no hay selección. S alterna el alcance y desactiva las correcciones. La previsualización deja intactos los bytes de SKM8, la revisión y la selección. Se confirma con Enter.
- D conserva una copia de los registros duplicados compatibles y de las líneas aisladas paralelas dentro de la tolerancia. F trata las caras sin área útil o con vértices repetidos. M permite retirar por separado caras válidas de hasta 1 mm² conservando sus bordes. G conecta extremos libres con pareja única y crea vacíos para evitar rellenar automáticamente. Se preservan los materiales, curvas, cotas, guías e instancias. I permite autorizar la edición de la malla compartida.
- Verificación del núcleo con casos de geometría antigua, ambigüedad, cruce, ranuras estrechas, vanos, pintura y escalas. Una prueba adicional con 1.200 líneas OBJ sintéticas conservó las 600 originales. Al repetir el análisis no quedaron cambios propuestos.
- Prueba de K3 en Blender 4.4.3 y 5.2.0 LTS. Validación de la extensión, instalación y reinicio en un perfil desechable. En la segunda pantalla se simularon eventos de Blender en --cleanup y --faces. Se verificó la anulación de tres correcciones en un paso y la recuperación de la selección original.
- Los extremos sin pareja no se corrigen automáticamente. Un cierre que cambiaría otra cara bloquea el conjunto de cierres. Reducir la selección permite aislarlo. La distancia es mundial y se mide en el objeto activo. Quedan pendientes el perfil y teclado habituales, Blender 4.2 y las pruebas independientes de cortes de instancias en Sketch-Engine. Siguiente fase K4, inferencias y planos de trabajo.

## 2026-12-30 · v1.10.1

- K2. Crear caras / Make Face se abre dentro del grupo con Alt + F, Tab, el panel N o el menú contextual. El núcleo busca regiones planas con el borde completo seleccionado, omite las caras existentes y protege por defecto las islas interiores. H permite incluirlas. Las aberturas conectadas al borde exterior requieren revisar la vista previa.
- C propone una arista de cierre entre dos extremos de la misma cadena simple. Límite por defecto de 1 mm medido en el mundo. Se admiten coma, punto y valores positivos de hasta 100 mm. Se comprueban cruces, escala, incidencias y validez del plano. La previsualización usa una copia del grafo. Los cortes afectan a la vista y se avisa si los datos son compartidos.
- Se comprobó el área de la malla con un hueco protegido y con relleno, la selección resultante y la revisión sin cambios en la vista previa. Prueba K2 en Blender 4.4.3 y 5.2.0 LTS. En el núcleo se comprobaron además lotes de 15 contornos horizontales, verticales e inclinados.
- En Blender 5.2 se validó el ZIP y su instalación y reinicio en perfiles temporales. Los recorridos --faces y --draw probaron eventos simulados de Blender. Se comprobó que Esc conserva el original y que un solo Ctrl + Z recupera las aristas seleccionadas y elimina el cierre. Rehacer restaura las caras nuevas.
- Siguen pendientes Blender 4.2, el teclado físico del perfil habitual y los cortes de instancias con Sketch-Engine. Se mantiene la versión anterior por separado. K3 corresponde a Clean Up con diagnóstico antes de aplicar cambios.

## 2026-12-30 · v1.10.0

- K0. Las 16 suites de la base v1.9.9 pasaron en Blender 5.2. Se conservó la versión anterior.
- K1. Menú Shift + A con 13 opciones, búsqueda nativa bilingüe y las tres últimas herramientas del menú durante la sesión. El primer clic define el inicio. La barra T agrupa cinco variantes nuevas. El polígono conserva sus lados independientemente del círculo. Texto CAD queda interno por compatibilidad y las etiquetas con guía se mantienen.
- Se comprobó la versión nueva en Blender 5.2 con las suites de fondo y los recorridos general, mouse, linked, copy y draw. El último recorrido confirmó que buscar plano activa el rectángulo, circulo activa el círculo y el atajo de Blender se recupera al salir del grupo. También se probó test_blender_v1100.py con Blender 4.4.3.
- Quedan pendientes el teclado físico del perfil habitual, Blender 4.2 y la combinación de cortes de instancias con el motor de render. Se usaron perfiles aislados de Blender. Se mantuvo intacto el renderizador.
- Siguiente entrega propuesta, v1.10.1 para crear caras y revisar contornos antes de confirmar.

## 2026-12-30 · v1.9.9

- Menú de edición con Tab, interruptores del panel N, bisel y normales. Selección de vértices con clic y caja, edición de líneas ocultas y suavizadas. Corregido el clic en la arista con identificador cero.
- Aplanado exacto por teclado y jaula, vista previa y protección de grupos compartidos o con hijos. Un cubo aplanado en X, Y o Z dejó cuatro vértices, cuatro aristas y una cara en las pruebas.
- Se conserva la selección de puntos al transformar, las cotas existentes y el material de las facetas creadas al plegar una cara del cubo de prueba. Sin cambios de formato SKM8 ni del renderizador.
- Se actualizó la prueba de reajuste test_blender_v191.py para el nuevo factor cero. No se ejecutó Blender.

## 1. Historial de Lo Implementado (v0.1.0 → v1.9.6)

### ✅ Fases Base (`v0.1.0` – `v0.6.x`) — Motor CAD, Topología y Grupos
- [x] **Núcleo Rust `f64` + PyO3 (`abi3-py311`)** con persistencia binaria en `.blend`, soporte `Undo/Redo` y sincronización rápida `foreach_set`.
- [x] **Grafo No-Manifold "Sticky"**: auto-soldadura por épsilon, auto-corte en intersecciones 3D y T-junctions.
- [x] **Detección Automática de Caras y Huecos**: ciclos coplanares mínimos DCEL, poda de ramas sueltas (Tarjan), triangulación con huecos, aristas internas `HIDDEN` ocultas y aristas dibujadas por el usuario visibles.
- [x] **Sombreado Flat por Defecto** y visibilidad limpia de **Bounding Box Frontal** (aristas traseras visibles solo con `Alt+Z`).
- [x] **Push/Pull Inteligente (`P`)**, **Rectángulo (`B`)**, **Arco 2 Puntos (`A`)**, **Offset por Selección (`O`)** y **Grupos Anidados (`Ctrl+G`)** con imanes contra grupos cerrados.

### ✅ `v0.7.0` – `v0.8.0` — Precisión CAD, Cinta Métrica, Círculos, Rotar 3D y Sígueme (*Follow Me*)
- [x] **Cinta Métrica y Guías Constructivas**, inferencias `INTERSECTION`, `CENTER`, `EXTENSION` y doble *Hover Pin* (`FROM_POINT`).
- [x] **Círculo y Polígono (`C`)** con extrusión cilíndrica suave `SOFT` híbrida y **Transportador Rotar 3D (`Q`)** con arrays radiales `*N` / `/N`.
- [x] **Sígueme (`Follow Me`, `F`)**: recorrido preseleccionado + 1 clic o arrastre interactivo con BFS/`Alt`, ingletes 3D exactos, revolución 360° y biseles sustractivos XOR.

### ✅ `v0.9.0` – `v1.0.1` — Organización 100% en `SketchGroup`, Flujo Híbrido `G/R/S` y Restricciones
- [x] **Todo elemento nace dentro de un `SketchGroup`** con cambio automático de modo y protección de `Explode` en el último grupo raíz.
- [x] **Hotkeys con prioridad `#1`**, botón directo **`Atajos`** en el Header, transformaciones rápidas **`G`/`R`/`S`** estilo Blender junto a atajos SketchUp, bloqueo diagonal/arista (`Shift` / `↓`), bloqueo planar **`Shift + X/Y/Z`** y **auto-pick de Vértice individual** en `Move` (`M`/`G`).

### ✅ `v1.1.0` — Borrador (`E`), Jaula de Escala de 27 Grips, Dividir/Menú Contextual y Modos `Alt`
- [x] **Borrador (`E`)**: arrastrar para borrar aristas/guías, `Ctrl` suavizar (`SOFT`), `Shift` ocultar (`USER_HIDDEN`), `Ctrl+Shift` revelar punteadas y restaurar a `HARD`.
- [x] **Jaula de Escala 3D de 27 Grips (`Shift+S` / Herramienta `T`)**: hasta 26 Grips verdes adaptativos + centro `#27` (`Ctrl`), imán CAD remoto, espejo `-1` y unidades (`m`, `cm`, `mm`).
- [x] **Dividir Arista (`Shift+D`)**, **Menú Contextual (`Clic Derecho` / `W`)** (*Reverse/Orient Faces*, *Flip Along X/Y/Z*) y modos **Rectángulo Rotado 3P**, **Arcos Centro/Pie y 3P** y **Mano Alzada**.

### ✅ `v1.2.0` — Paso 1 Completado: Selección de Superficies Curvas, Curvas Soldadas y Flujo General SketchUp
- [x] **Selección de Superficies Curvas (*Surfaces*)**: 1 clic sobre un cilindro, esfera o arco extruido recorre por BFS las aristas `SOFT` y selecciona **toda la superficie curva completa** sin rayas internas (y con `Alt+Z` activo permite seleccionar 1 faceta individual); doble clic selecciona toda la superficie curva + sus bordes duros perimetrales.
- [x] **Curvas Soldadas (`curve_id` en `SKM7`, retrocompatible con `SKM6`/`SKM5`)**: 1 clic en un Círculo, Polígono o Arco (incluso en el aro extruido de un cilindro) selecciona toda la curva soldada; si una línea coplanar la cruza, la divide automáticamente en sub-arcos; incluye **`Weld Edges`** y **`Explode Curve`** en el menú contextual.
- [x] **Doble Clic en Arista (`EDGE`)** (selecciona arista/curva + todas las caras/superficies adyacentes) y **Modificadores Completos** en clic y caja (incluyendo subgrupos): `Clic` reemplazar, `Shift` alternar (`±`), **`Ctrl` sumar (`+`)**, **`Ctrl+Shift` restar (`-`)**, **`Ctrl+A`** seleccionar todo, **`Ctrl+T` / `Alt+A`** deseleccionar, **`Ctrl+Shift+I`** invertir y submenú *Seleccionar* (*Bounding Edges*, *Connected Faces*, *All Connected*).
- [x] **Hábitos Clave en `Push/Pull` y `Offset`**: **Doble Clic** repite al instante la última distancia usada, y **`Ctrl` durante `Push/Pull` (`+ Nueva Cara`)** extruye dejando intacta la cara/losa original.
- [x] **Productividad de Escena**: **`Hide Rest of Model` (`Alt+H` / toggle *Aislar Grupo*)**, **`Copy/Cut` + `Paste in Place` (`Ctrl+Shift+V`)** con coordenadas mundiales exactas entre grupos, **`Lock / Unlock`** de grupos (Bounding Box rojo protegido) y **`Hide / Unhide`** por nivel.

### ✅ `v1.3.0` — Fase B Completada: `Intersect Faces`, *Solid Tools*, *Soften/Smooth* Angular, `Flip 3D` y `Offset` Limpio
- [x] **B1. `Intersect Faces` (Intersecar Caras 3D en `f64`, `rust_core/src/booleans.rs`):**
  - Intersección exacta 3D triángulo-triángulo (no coplanares) y recorte de contornos reales coplanares (sin inyectar diagonales de triangulación), idempotente y disponible en 3 ámbitos: **`Con el Modelo` (`MODEL`)**, **`Con el Contexto Actual` (`CONTEXT`)** y **`Con la Selección` (`SELECTION`)** desde el Menú Contextual (`Clic Derecho` / `W`) y `N -> BlendSketch`.
- [x] **B2. *Solid Tools* Completas + Inspector de Volumen (`m³`):**
  - Detector de **Sólido Cerrado (*manifold watertight*)** con cálculo exacto de volumen en **`m³`** (ajustado por la escala mundial del `SketchGroup`) y conteo de aristas abiertas/no-manifold en vivo en `N -> BlendSketch`.
  - Las **6 operaciones booleanas sólidas de SketchUp** entre `SketchGroups` cerrados del mismo nivel (manteniendo la encapsulación obligatoria en `SketchGroup` y jerarquía padre): **`Outer Shell`** (soporta 2+ grupos y elimina cavidades encerradas), **`Union`** (2+ grupos con fusión limpia de costuras coplanares), **`Subtract`**, **`Trim`** (recorta conservando intacto el grupo cortador), **`Intersect`** y **`Split`** (divide en hasta 3 sólidos estancos $B\setminus A$, $A\setminus B$, $A\cap B$).
- [x] **B3. Bandeja `Soften / Smooth Edges` Angular en Vivo (`0° – 180°`):**
  - Cálculo topológico exacto de ángulo diedro por semiarista (consistente tanto en sólidos cerrados como en superficies abiertas) con deslizador interactivo **`Ángulo (°)` (`0° – 180°`)** y casilla **`Suavizar Coplanares`** en `N -> BlendSketch` y diálogo emergente en el Menú Contextual.
- [x] **B4. Herramienta Visual `Sketch Flip 3D` (`Shift + F`) y `Offset` sin Auto-Intersecciones:**
  - **Planos 3D translúcidos Rojo (X) / Verde (Y) / Azul (Z)** en el Viewport con vista previa de alambre reflejado: **Clic** voltea sobre el plano resaltado, **Arrastrar un plano** desliza el eje de simetría con imán CAD completo (vértices, puntos medios, bordes), **`Ctrl`** activa **`Copia Simétrica (+)`** (tanto en geometría interna como duplicando `SketchGroups` cerrados), y teclas rápidas `X`/`Y`/`Z`.
  - **Limpieza 2D de auto-intersecciones en `Offset` (`O`)**: subgrafo planar con filtro por número de giro (*winding number*) y distancia mínima euclidiana que elimina lazos invertidos (*bowties*) en esquinas agudas y divide automáticamente pasillos estrangulados en múltiples islas limpias.

### ✅ `v1.4.0` — Correcciones Reales (Lápiz en `SOFT`, Grupos Anidados, Atenuación Universal) + Fase C (Bloque 1: `Axes`, `Protractor`, `Tape Resize` y VCB Global)
- [x] **Lápiz (`L`) sobre Aristas Suavizadas (`SOFT`) u Ocultas (`USER_HIDDEN`):**
  - Al dibujar con Lápiz (o polilíneas de usuario) sobre una arista existente `SOFT` o `USER_HIDDEN`, `topology.rs` limpia automáticamente esas banderas convirtiéndola en `HARD` visible, separando de inmediato superficies curvas unidas a caras planas para poder seleccionarlas y editarlas por separado igual que en SketchUp.
- [x] **Selección y Doble Clic Estrictos por Nivel en Grupos Anidados:**
  - Normalizador automático en `depsgraph_update_post` (`normalize_sketch_hierarchy_selection` en `hierarchy.py`): al salir con `Esc` (o estar en un nivel padre), clicar cualquier subgrupo hijo promueve automáticamente la selección al **`SketchGroup` contenedor cerrado** de ese nivel para mover/seleccionar siempre el conjunto completo.
  - Doble clic unificado (`check_and_consume_double_click` y `SKETCH_OT_context_dblclick`) que entra siempre **un solo nivel jerárquico por cada doble clic**.
- [x] **Aislamiento Seguro (`Hide Rest of Model`) y Oscurecimiento Universal para `RenderEngine` Propio:**
  - `Hide Rest of Model` (`Alt + H` y botón prominente **`Ocultar Todo el Resto (Aislar)`** en `N -> BlendSketch`) filtra únicamente objetos geométricos sin apagar nunca luces (`LIGHT`) ni cámaras (`CAMERA`).
  - **Velo GPU oscuro universal** en `POST_VIEW` con deslizador **`Oscuridad Resto`** en `N -> BlendSketch` (funciona en cualquier motor con Z-buffer) + contrato nativo de propiedades `scene["blendsketch_edit_active"]`, `scene["blendsketch_edit_group"]`, `scene["blendsketch_fade_enabled"]`, `scene["blendsketch_fade_strength"]` y `obj["blendsketch_dimmed"]` para integración directa con motores de render personalizados.
- [x] **C1. Herramienta `Sketch Axes` (`Alt + X` / Barra `T` — Ejes Locales Orientables de 3 Clics):**
  - Flujo de 3 clics (**Origen → Eje Rojo `+X` → Eje Verde `+Y`**) + *Restablecer Ejes Locales* y trípode R/G/B en el viewport; alinea inferencias `X/Y/Z`, bloqueos planares `Shift+X/Y/Z`, `ORIGIN`, `Rectángulo`, `Círculo` y `Rotar` a alas de edificios en diagonal.
- [x] **C2. `Sketch Protractor` (`Alt + Q`) + Redimensionado con `Tape Measure` (`Shift + T`) + Unidades Globales VCB:**
  - **Transportador constructivo (`Sketch Protractor`):** crea líneas guía infinitas por ángulo (`30`, `-45`) o pendiente arquitectónica (`1:12`, `4:12`, `25%`).
  - **Redimensionado proporcional en `f64` con `Tape Measure`:** al medir entre 2 puntos (o desde `N -> BlendSketch -> Reescalar Grupo con Medida Real...`), escribir la medida real + `Enter` reescala vértices, centros de curva, guías y subgrupos manteniendo escala de objeto `(1, 1, 1)`.
  - **Parser global de unidades VCB:** todas las herramientas aceptan `m`, `cm`, `mm`, `'` (pies) y `"` (pulgadas y fracciones como `5' 6"`, `3-1/2"`).

### ✅ `v1.5.0` — Fase D Completada: Iconos GPU en el Cursor, `Sketch Flip 3D` Moderno en Barra `T` y Suite Multi-`Push/Pull`
- [x] **D1. Sistema de Iconos Vectoriales GPU en el Cursor por Herramienta (`viewport_overlay.py` + `tools_toolbar.py`):**
  - Integración con `WorkSpaceTool.draw_cursor` y `bl_cursor` nativos de Blender 4.2+/5.x (0 latencia) + respaldo en `POST_PIXEL` para atajos modales rápidos (`G`, `R`, `S`, `Shift+D`).
  - **20 iconos vectoriales distintivos** (con medallón oscuro de alto contraste y píldora dinámica de modificador `+`, `-`, `±`, `~`, `H`, `G`, `E`) para *Select*, *Eraser*, *Line*, *Freehand*, *Rectangle*, *Rotated Rect*, *Circle*, *Arc*, las *4 variantes de Push/Pull*, *Follow Me*, *Offset*, *Move*, *Rotate*, *Scale*, *Flip 3D*, *Tape*, *Protractor*, *Axes* y *Divide*, con opción **`Icono de Herramienta en Cursor`** en `N -> BlendSketch`.
- [x] **D2. Herramienta `Sketch Flip 3D` Moderna estilo SketchUp 2023+ en Barra `T` (`SKETCH_TOOL_flip` / `Shift + F`):**
  - Nueva herramienta persistente en la barra `T`: muestra de inmediato los **3 planos translúcidos Rojo (X), Verde (Y) y Azul (Z)** con cruces de simetría, **flechas dobles 3D de dirección normal** y vista previa reflejada antes del clic.
  - Si no hay preselección, permite clicar cualquier `SketchGroup` o superficie para seleccionarla y desplegar sus 3 planos al instante; al voltear, mantiene los planos activos para encadenar simetrías.
  - Soporta **ensambles de múltiples `SketchGroups` seleccionados** (conservando determinante positivo `(+1, +1, +1)` en grupos hoja), arrastre de planos con imán CAD, **`Ctrl`** para **Copia Simétrica (`+`)** y **`Alt`** para alternar entre **Ejes Locales** y **Ejes Globales / `Sketch Axes` (`Alt+X`)**.
- [x] **D3. Suite Multi-`Push/Pull` Desplegable en Barra `T` (Inspirada en Extrude de Blender + Joint Push/Pull):**
  - Botón desplegable en la barra `T` (`group=True`) + selector rápido en el Header superior (`Clásico` | `Normales` | `Individual` | `Vectorial`) y tecla `Tab` en vivo:
    1. **`Push/Pull Clásico` (`P`):** extrusión XOR original 100% intacta (perforación de vanos pasantes, `Ctrl` nueva cara, doble clic repite).
    2. **`Push/Pull por Normales / Curvas` (`Alt + P`):** extruye **múltiples caras o superficies curvas completas** (`SOFT`) a lo largo de sus normales orientadas hacia afuera (`compute_face_effective_flips`), con resolución exacta de esquinas 2D/3D **Espesor Uniforme (*Offset Even*, `Alt`)**, modo espesor/cascarón (**`Ctrl`**) y preservación de aristas `SOFT`.
    3. **`Push/Pull Individual`:** extruye **cada cara seleccionada por separado** según su propia normal creando pilares, paneles o celosías independientes.
    4. **`Push/Pull Vectorial / Eje Libre`:** extruye una o varias caras (planas o curvas) en una dirección vectorial única con bloqueo **`X/Y/Z`**, dirección de arista (**`↓`**) o proyección con imán CAD hacia un vértice 3D.

### ✅ `v1.6.0` — Fase E Completada: `Paint Bucket` (`SKM8` + UVs 1m×1m), `Section Plane` en Vivo + *Slice 2D*, Componentes y Cotas 3D
- [x] **E1. `Paint Bucket` (Bote de Pintura con Materiales por Cara y UVs Arquitectónicos en Rust `SKM8`):**
  - Nuevo formato binario **`SKM8`** (100% retrocompatible con `SKM7`/`SKM6`/`SKM5`) con `face_materials` persistente por cara que **hereda automáticamente el material** al dividir muros, abrir huecos o extruir con `Push/Pull`.
  - Proyección automática de coordenadas **`UVMap` en escala real `1 unidad UV = 1 metro`** (`foreach_set` ultrarrápido) y reserva inteligente del slot `0` (`Sketch_Default` o material de `SketchGroup` cerrado) para que pintar un grupo cerrado desde fuera afecte solo a las caras sin pintar individualmente, idéntico a SketchUp.
  - Herramienta **`Sketch Paint Bucket` (`K`)** con gota de color en vivo en el cursor, **8 presets arquitectónicos** (*Concreto*, *Ladrillo*, *Madera*, *Vidrio*, *Metal*, *Estuco*, *Césped*, *Agua*), creador `+ Nuevo Material`, **`Alt + Clic` Cuentagotas**, **`Ctrl + Clic` caras conectadas** y **`Shift + Clic` reemplazar material similar**.
- [x] **E2. `Section Plane` (Planos de Corte Arquitectónicos No Destructivos en Vivo) + `Create Group from Slice`:**
  - Herramienta **`Sketch Section Plane` (`Alt + S`)** con alineación automática a caras o bloqueo `X/Y/Z`, marco arquitectónico con 4 flechas de dirección y seguimiento automático en `depsgraph_update_post` al moverlo o rotarlo.
  - **Recorte geométrico `f64` en tiempo real** (`build_blender_mesh_buffers_clipped` y `clip_cad_wires_and_section_cuts`) que recorta mallas y cables CAD sin tocar el grafo `SKM8` subyacente — funciona de forma nativa tanto en **Workbench/Cycles** como en **motores `RenderEngine` personalizados**, respetando alcance por grupo o global.
  - **`Crear Grupo desde Corte` (*Create Group from Slice*):** extrae en `f64` la planta o sección 2D exacta como un nuevo `SketchGroup`.
- [x] **E3. Componentes Instanciados Formales (`Alt + G`) y Cotas Arquitectónicas 3D (`Alt + D`):**
  - **`Make Component` (`Alt + G`):** registra definiciones de Componente con nombre/descripción y navegador en `N -> BlendSketch` para insertar instancias vinculadas (`Alt+D`) que se actualizan todas en vivo al editar cualquiera.
  - **`Sketch Dimensions` (`Alt + D`):** herramienta de 3 clics con líneas auxiliares (*witness lines*), trazos arquitectónicos a 45° y etiqueta `m` persistida en `SKM8` (escala automáticamente con *Tape Resize* y transformaciones).

### ✅ v1.6.1 — Fase 0, estabilización y regresión automatizada

- [x] 48 pruebas Rust, compilación Release offline y suites Blender 5.2 v150, v160 y v161. Manifiesto y ZIP validados. La QA interactiva es parcial.
- [x] Muestra SKM7 generada con el binario v1.5.0 y lectura de un .blend de esa versión. Se preservan identificadores, índices y contadores sin reinsertar segmentos. Se comprobó el guardado en SKM8 y la reapertura con guías y cota. Se leyeron también rectángulos SKM5 (0.9.0 y 1.0.1) y SKM6 (1.1.0).
- [x] Multi-Push/Pull conserva el hueco de un anillo de 4 × 4 m con vano de 2 × 2 m al extruir 2 m en los tres modos. Se verificaron 10 caras, estanqueidad y 24 m³. Se cubrieron tres caras no coplanares, conservación de base, Reverse Faces y cotas con pivote desplazado y borrado individual mediante la API existente.
- [x] Los planos se comparan en espacio local por malla. En 50 cubos independientes, con 25 movimientos de un plano de ámbito local, la mediana del handler pasó de 6,696 a 0,381 ms y las exportaciones de 50 a 1. La atenuación CPU tardó 0,163 ms. Las medidas excluyen dibujo GPU y no predicen el coste de un corte global.
- [x] Sincronización del material del grupo y del indicador de recorte entre instancias vinculadas. Dos pasos de Undo y Redo con comprobación de slots y estado Rust. Una malla compartida sigue admitiendo un único recorte simultáneo.
- [ ] Completar las comprobaciones visuales indicadas en la sección 5 de next_steps.md.

### ✅ v1.6.2 — Fase 0, atajos y dibujo en el Viewport

- [x] El gizmo de pintura y el cursor consultan el color sin crear ni modificar materiales. El primer clic crea el material de ladrillo si hace falta y conserva cambios previos en su color.
- [x] El cursor usa el icono de la herramienta actual y mantiene las excepciones modales y del cuentagotas. El medallón cambia de lado junto al borde para conservar la insignia dentro de la región.
- [x] El operador de atajos finaliza cuando el hijo toma el control modal. Antes, tres ciclos de Shift+D y Esc dejaban 24 bloques sin liberar al cerrar. Las pruebas de cierre pasan tras la corrección.
- [x] 48/48 pruebas Rust, Release offline, cuatro suites headless con Blender 5.2 y validación de manifiesto y ZIP. Instalación del ZIP en perfiles temporales, eventos de Viewport con escala predeterminada y al 150 %, dibujo de 22 iconos en GPU, pintura sin preset previo y muestreo con Alt, Tab y Esc en Multi-Push/Pull, Shift+D y Alt+G. F activa Sígueme y Shift+F activa Flip. Alt+D activa Cotas dentro del grupo y genera una copia vinculada fuera.
- [ ] Verificar la legibilidad visual y los gestos pendientes de la sección 5 de next_steps.md en el entorno de uso habitual.

---

### v1.7.0 — Fase F, inspector y edición CAD

- [x] F1. Entity Info mide longitudes, áreas y volúmenes en coordenadas de mundo. Permite asignar material, cambiar la longitud de una arista libre y ajustar longitud, radio y segmentos de círculos o arcos aislados. La longitud circular es independiente de la teselación. El perímetro de polígonos suma los lados.
- [x] F2. Bisel o redondeo de aristas prismáticas independientes con previsualización VCB, ancho o radio y 1 a 64 segmentos. El núcleo aplica las operaciones sobre una copia y confirma al validar las caras. Conserva SOFT en el redondeo y limpia las referencias de material a vértices retirados.
- [x] F3. Superposición de frente azul y dorso gris. Orient Faces calcula el volumen firmado de la envolvente cerrada para corregir una cara inicial invertida. En una superficie abierta conserva la orientación inicial.
- [x] F4. Edición individual en el panel de cotas, selección, separación local, borrado, etiquetas con marcador `<>`, unidades y decimales. Los estilos se guardan en la Mesh vinculada. La geometría mantiene el contrato SKM8.
- [x] 55/55 en Rust, compilación Release offline, AST de siete módulos, cinco suites headless en Blender 5.2 y validación del manifiesto y el ZIP. La prueba de 50 grupos registró 0,367 ms de mediana para el handler con una exportación local. La suite v170 cubre medidas, radio, rechazo de un bisel excesivo, normales, atributos, estilos compartidos y reapertura de un .blend.
- [x] Prueba de Viewport en perfil temporal con el ZIP instalado, panel lateral, normales, etiqueta de 200 cm y VCB `4s` seguido de `10cm`, cancelación y confirmación.
- [ ] Revisar la legibilidad del panel y los colores en el perfil habitual y en el motor propio. Probar Blender 4.2. Valorar biseles en esquinas compartidas y edición de curvas conectadas como ampliaciones posteriores.

### v1.8.0 — Fase G, presentación e intercambio

- [x] G1. Texto 3D generado por Rust a partir de contornos locales de Windows, con huecos, relieve y caras planas. El resultado es un subgrupo CAD. Las etiquetas con guía admiten dos clics con imanes, cancelación, edición y borrado. El portapapeles de grupos conserva etiquetas, estilos de cotas y tags.
- [x] G2. Páginas persistentes por escena, cámara, encuadre, visibilidad, estilo y estado de planos. La recuperación desactiva los planos creados después de guardar. Los tags controlan la visibilidad de los grupos asignados en la capa actual.
- [x] G3. Importación y exportación geométrica OBJ y DXF 2D de líneas en metros. El DXF conserva la orientación de planta al invertir un corte. La interfaz de archivos valida el formato y escribe a través de un archivo temporal. El alcance y los límites se detallan en README.
- [x] G4. Aristas, perfiles según punto de vista y rayos X con profundidad GPU. La topología sigue en Rust f64 y la serialización de geometría permanece en SKM8. El motor propio queda intacto.
- [x] 60/60 pruebas Rust offline, compilación Release y seis suites de Blender 5.2. AST de diez módulos. Regresión de 50 grupos con mediana de 0,370 ms y una exportación por movimiento local. El ZIP en un perfil temporal ejecuta las pruebas de eventos, dibujo, cancelación de etiquetas y recuperación de encuadre.
- [ ] Prueba manual con el motor propio, Blender 4.2 y un lector CAD externo. Match Photo sigue como ampliación opcional.

### v1.8.1 — Fase H, mantenimiento y pruebas

- [x] Se dividió el archivo de operadores en 18 módulos y se mantuvo la API en `modal_tools.py`. AST de 29 archivos sin duplicados. Se cotejaron 133 definiciones con v1.8.0. Una prueba comprueba que la flecha abajo en Multi-Push/Pull usa la última dirección capturada incluso al cambiar de arista.
- [x] Se incorporó la suite histórica de integración. El script de compilación ejecuta todas las suites y valida la integridad del paquete. Una prueba temporal fallida devolvió código 1 y dejó intacto el ZIP existente.
- [x] Se documentó [SKM8](skm8.md). Se comprobó la lectura de SKM5 y SKM6 sintéticos, SKM7 de v1.5.0 y la reescritura idéntica de los 1355 bytes del SKM8 de v1.8.0.
- [x] Rust reutiliza la información del sólido por contexto y revisión. Las pruebas cubren ediciones, restauración con igual revisión, Undo/Redo e instancias a distintas escalas. En el rótulo «Baño 08» de 634 caras, la mediana de 20 llamadas a `solid_info` pasó de 139,6 ms a menos de 0,001 ms. La primera consulta tardó 140,8 ms. Se midió el método, no el dibujo completo.
- [x] 62/62 pruebas Rust offline, Release y ocho suites headless en Blender 5.2. Con 50 grupos y 25 movimientos locales, la mediana del manejador fue de 0,376 ms con una exportación por movimiento. Se validaron la extensión y el ZIP y se probó el Viewport con el paquete instalado en un perfil temporal.

### v1.8.2 — Fase I, interacción CAD

- I1. Nuevo Grupo agrupa selección del mismo nivel, incluida la geometría seleccionada en Rust y objetos nativos. Conserva datos, transformaciones y modificadores. Prueba de agrupación mixta, Explode, instancia, copia y Undo/Redo.
- I2. Invalida el overlay al cambiar de herramienta para limpiar iconos, badges y previsualizaciones.
- I3. Modificadores de Flip antes del clic y aplicación al soltar el plano arrastrado.
- I4. Alt+P abre menú radial con cuatro modos. P activa Push/Pull clásico. Se conserva el identificador del atajo configurable.
- SKM8 y el motor de render propio permanecen intactos. Los objetos nativos mantienen su representación Blender.
- 62/62 Rust, nueve suites Blender 5.2, 29 archivos Python sin duplicados y 80 clases registradas. Release, validación del ZIP e instalación en perfil temporal. Los eventos reales verificaron Alt+P, Ctrl en Flip y copia al arrastrar y soltar.

### v1.9.0 — Historial de selección y Ajustar última operación

- [x] I5. Ctrl+Z y Ctrl+Shift+Z recuperan selección de caras, aristas y vértices, subgrupos y contexto abierto. Las acciones de selección y salida se registran directamente en Blender para que cada una aporte su paso de historial. Blender gestiona la selección de objetos.
- [x] I6, primera entrega. Push/Pull clásico, Normales, Individual, Vectorial y Offset guardan los datos de partida. Al cambiar parámetros se recupera la cara pulsada o la selección original y se ejecuta el cálculo en Rust. Se comprueba el contenido del grafo incluso cuando dos estados tienen la misma revisión.
- [x] Blender 5.2.0 LTS. Diez suites en segundo plano, incluida la prueba de espesor uniforme en dos caras perpendiculares con malla vinculada. Se cubrieron también la selección de vértices, la entrada a subgrupos, el rechazo de datos obsoletos y el reajuste de Offset con y sin preselección.
- [x] 62/62 pruebas Rust sin conexión, compilación Release, copia del binario y validación de fuentes y ZIP. AST sin duplicados. Prueba del ZIP en perfil temporal con eventos simulados. Se comprobó la selección, la salida del grupo y dos pasos de deshacer. Se abrió F9 y se reajustó el operador mediante la API de Blender de 1 a 2 y 3 m, cambiando Offset Even y el modo Vectorial. Un solo Ctrl+Z volvió al plano y Ctrl+Shift+Z recuperó los 3 m.
- [x] La suite específica de la v1.9.0 también pasó en Blender 4.4.3 en segundo plano. No se encontró el ejecutable 4.2.
- Se mantienen SKM5–SKM8 y el contrato del RenderEngine. El código de Rust permanece igual.

### v1.9.1 — I6b, transformaciones y copias con F9

- [x] Mover con desplazamiento XYZ, Rotar con ángulo, eje y pivote, Escalar con factor, pivote y restricción por ejes o dirección, y jaula con tirador original, centro y escala uniforme.
- [x] Las series lineales y radiales admiten cambio de cantidad y distribución (*N y /N). La colocación reutiliza los métodos de cada operador. transform_history.py valida el ámbito, la malla, la matriz y la geometría que Blender recupera con Undo. Las mallas vinculadas de las copias de grupos se conservan.
- [x] 62/62 pruebas Rust, compilación Release y once suites en Blender 5.2.0 LTS. La suite v191 también pasó en Blender 4.4.3. Se probaron geometría vinculada, pivotes, ejes, jaula, series, subgrupos anidados bajo un padre girado y rechazo de estados incompatibles.
- [x] Validación del manifiesto y del ZIP, instalación temporal y eventos simulados. G, R y S se iniciaron por teclado. Se abrió F9 y se ajustaron las propiedades mediante la API de Blender. Se comprobó la sustitución de una serie por otra, las copias de un subgrupo y Undo/Redo. La jaula se verificó en segundo plano.
- El núcleo Rust, SKM8 y el motor de render permanecen sin cambios.

### v1.9.2 — I6c, curvas y biseles con F9 (2026-12-29)

- [x] Integración de la base v1.9.1 en GitHub (`c2de317`). La v1.9.2 comparte la ejecución del trazado y el reajuste en `curve_history.py`. Comprueba grupo, estado CAD, malla, matriz y bloqueo, y admite el primer trazo que crea un grupo.
- [x] Radio y segmentos en círculos, polígonos y arcos. El núcleo Rust recalcula el arco de cuerda fija y conserva su lado y trayectoria. El arco de centro admite barrido y cierre de sector. El bisel recupera la selección original para cambiar tamaño y segmentos.
- [x] 64/64 pruebas Rust, compilación Release, doce suites Blender 5.2.0 LTS, manifiesto y ZIP validados. La suite v192 pasó también en 4.4.3. Incluye instancias vinculadas, radio insuficiente, grupo equivocado, estado obsoleto, bisel excesivo, deshacer y rehacer.
- [x] El ZIP instalado en un perfil temporal pasó la prueba de Viewport. Con eventos simulados se inició Círculo y se abrió F9. Los reajustes por API de 1, 2 y 3 m con 12, 24 y 16 segmentos dieron una sola figura. Ctrl+Z y Ctrl+Shift+Z pasaron. Se centró la vista de la prueba de Flip para pantallas bajas.
- SKM8 y el motor de render permanecen sin cambios.

### v1.9.3 — Corrección de la jaula en subgrupos (2026-12-29, local)

- El arrastre de un tirador X funcionaba en un hijo de un grupo girado 0,38 rad. Al fijar el factor en 2 mediante el campo real de F9, el giro mundial se duplicaba a 0,76 rad. Al restaurar con Undo, los canales del padre ya estaban disponibles y su matriz evaluada seguía en identidad.
- `hierarchy.set_object_world_matrix` deja como última escritura la base local calculada con la jerarquía, incluida `matrix_parent_inverse`. La prueba v193 reproduce el fallo anterior con giro, traslación y una inversa distinta de identidad.
- 64/64 pruebas Rust, Release, 13 suites en segundo plano en Blender 5.2, validación del manifiesto, ZIP y prueba general de Viewport. Instalación temporal, registro y suites v191–v193 en 4.4.3.
- `python tests/run_viewport_qa.py --mouse` usa el ZIP en un perfil temporal. Comprueba con eventos de ventana el radio y los segmentos, la cancelación y el arrastre de la jaula, su factor, los arcos, el cambio de chaflán a redondeo vinculado y el historial. No requiere controlar el puntero del sistema.
- Sin cambios en Rust, SKM8 ni el motor de render. Copia local, sin publicación.

### v1.9.4 — Verificación de la fase I (2026-12-29, local)

- I1–I3. Pasaron agrupación mixta y anidada, preservación de objetos nativos, copia y Explode, cursor y cambio de herramienta. En Viewport se comprobaron los iconos GPU y el indicador + de Flip, con copia al soltar el arrastre.
- I4. El recorrido de Alt+P selecciona Clásico, Individual, Vectorial y Normales. Se acortaron las etiquetas de dos casillas que se recortaban en F9. Espesor uniforme se alterna en una esquina de dos caras extruidas 0,5 m. La instancia conserva la malla y Undo restaura ambas caras seleccionadas.
- I5–I6. Nueva regresión en una jerarquía de tres niveles con giro y traslación. Comprueba selección CAD y de subgrupo, pivotes, matrices y geometría al deshacer y rehacer. Se probó el tirador de esquina con Ctrl, el polígono de seis lados y los ajustes de F9.
- Arco por Centro ignoraba las letras de la unidad. Se reprodujo un radio de 50 m al escribir 50cm. Ahora usa el lector común. Se probaron 50cm, 500mm, coma decimal, media pulgada, entradas inválidas y un sector de -90° cambiado a 180° mediante F9.
- 64/64 pruebas Rust, Release, 14 suites Blender 5.2.0 LTS, fuentes y ZIP validados, Viewport general y prueba --mouse. En Blender 4.4.3 pasaron v182 y v190 a v194. Instalación y reinicio en perfiles temporales en ambas versiones.
- No se modificaron las fuentes Rust, el formato SKM8 ni el motor de render. La entrega es local.

### Fase R — Aristas nativas y Loop Cut (2026-12-29)

- Blender 5.2.0 LTS en Windows. Prueba local de los paquetes 1.9.4 y 0.5.16 en perfiles temporales, con ambos órdenes de instalación y un control con el motor solo. En cada configuración se probaron Workbench y Sketch-Engine en modo Sólido. Se conservaron nueve capturas por modo.
- La previsualización nativa de Ctrl+R fue visible en los seis casos. Esc dejó el cubo en 8 vértices, 12 aristas y 6 caras. El corte central confirmado produjo 12 vértices, 20 aristas y 10 caras. El estado CAD serializado permaneció intacto. Se verificó que el color del tema se restaurara.
- En Objeto con Wire a 1,00 aparecen las diagonales de triangulación CAD. A 0,99 desaparecen junto con las líneas coplanares del corte nativo. Ambos modos coinciden. Las marcas HIDDEN del prisma se conservaron.
- Se añadió `tests/viewport_phase_r.py` y el informe local `dist/BlendSketch-1.9.4-Fase-R.html`. Sin cambios de código en los complementos ni nuevo instalador. No se repitió la compilación de Rust en esta fase de diagnóstico.

### v1.9.5 · Suprimir y copias de Move (2026-12-29, local)

- [x] J1. En v1.9.4, Supr desde la raíz eliminó dos padres y dejó sus dos hijos sueltos. El operador de Blender suprimía solo los objetos seleccionados. La v1.9.5 incluye sus descendientes al borrar árboles CAD desde la vista 3D y respeta las ramas protegidas. Dentro del grupo, Supr y X invocan directamente la acción con historial. No se cambió Explotar.
- [x] J2a. Mover y Rotar duplican los árboles con datos independientes. Cada árbol conserva sus propios vínculos internos. La copia de la malla conserva sus atributos y el estado SKM8. Al acceder a su geometría, se crea un contexto CAD independiente. Se conservan las instancias anteriores y los componentes explícitos.
- [x] J2b. Al simular el carácter * en la tecla PLUS con Shift en la versión anterior, el campo recibió solo el 5. El teclado numérico sí funcionaba. Se prioriza el carácter de teclado y se mantiene el respaldo por código de tecla. El campo acepta también centímetros durante Move. Una operación nueva o Ctrl+Z termina la serie anterior sin heredar sus valores.
- [x] 64 pruebas Rust, compilación Release, 15 suites en Blender 5.2.0 LTS, validación de fuentes y del ZIP. En 4.4.3 pasaron las suites v191 y v195. Prueba de guardado y reapertura con grupos anidados, mallas nativas y componentes vinculados. El núcleo Rust, SKM8 y Sketch-Engine se mantienen sin cambios.
- [x] En el ZIP instalado en un perfil temporal de 5.2, `--copy` comprobó la arista con G, 2 m y *5, /5, 3x y teclado numérico, deshacer y rehacer. Con M y clics confirmó *5, un nuevo G sin arrastre de valores y 50cm. Se probaron dos raíces con sus hijos y tres subgrupos con uno protegido. Se verificó Undo/Redo en raíz y Undo de Supr y X en el grupo.

- [x] En perfiles temporales de Blender 5.2 pasaron también el recorrido general del Viewport, la prueba de controles F9 con ratón y el reinicio con la extensión instalada.

### v1.9.6 · Move y vínculos (2026-12-29, local)

- [x] Ctrl o C copia de forma independiente. Al soltar Alt sin un gesto de navegación se activa la instancia de grupo. Alt+D duplica grupos seleccionados y Ctrl+L vincula datos al activo conservando hijos y matrices. Cotas pasa a Alt+Shift+D por defecto.
- [x] La vista previa cian (+) o violeta (L) desplaza los contornos en GPU. La medida numérica funciona antes del clic. Se comprobó la cancelación, sin crear mallas ni objetos durante el arrastre, y el cambio de *3 a /4 mediante las propiedades de F9.
- [x] Pasaron 64 pruebas Rust y 16 suites de Blender 5.2, compilación, manifiesto y ZIP. La prueba v196 en 4.4.3 y 5.2 cubre matrices con padre girado y escalado, hijos CAD y nativos, rechazo de selecciones incompatibles, vínculos, edición y reapertura. Se probaron el recorrido general, el ratón, --copy, --linked y --install-only en perfiles temporales de 5.2. La prueba de ratón y el recorrido general precedieron al ajuste final de la cabecera y el indicador del cursor.
- [x] Recorrido --linked en Workbench y Sketch-Engine 0.5.16, con capturas en qa196. Una malla hija de 106 260 aristas usa la caja envolvente durante la previsualización. Medianas observadas de la actualización Python para Move y copia en Workbench de 0,506 y 0,688 ms, y en Sketch-Engine de 0,584 y 0,608 ms. Muestra local breve de eventos simulados. Excluye el dibujo de la GPU y no mide la tasa de cuadros.
- Pendiente comprobar en el perfil habitual, Blender 4.2 y recortes diferentes sobre instancias compartidas. Se conserva sin cambios el código de Sketch-Engine y la persistencia SKM8.

### v1.9.7 · Bisel interactivo y normales

- [x] J4. Recálculo en Rust con selección por componentes, volumen firmado, referencia en superficies abiertas y aviso de ambigüedades. Shift+N, menú contextual y panel N.
- [x] J5. Herramienta Bevel junto a Offset. Movimiento horizontal con Shift, rueda de 1 a 64 segmentos, entrada numérica y vista previa. Pintura al final.
- [x] 66 pruebas Rust, compilación release y tests/check_v197_offline.py con Python del sistema. No se ejecutó Blender. Se conserva SKM8.
- [ ] Verificar registro, instalación, selección con ratón, escala de interfaz, deshacer, F9, atajos y persistencia en Blender.

### v1.9.8 · J6 sin Blender (2026-12-30)

- [x] El orden de objetos decidía empates y el dibujo consultaba planos independientes del Mesh exportado. La malla compartida ahora prioriza la instancia abierta y después su rama. Desempata por cantidad y ecuación de los planos. El panel informa de la fuente en conflicto. Las superficies de las instancias siguen compartiendo un solo corte. Evitar duplicaciones silenciosas.
- [x] Sincronizados recorte de contornos, selección, perfiles, suavizados y velo de atenuación. Recuperadas las aristas sueltas en la malla seccionada. Se conservan SKM8 y el código de Sketch-Engine.
- [x] Se ensayaron 0,65 m y 1,40 m, cambio de orden, edición, planos equivalentes, caché, restauración y separación con objetos simulados y núcleo real. Bisel de 2 cm con cada cantidad de segmentos de 1 a 64, normales, cotas, materiales y SKM5–SKM8 en Python externo. Ver tests/check_v198_offline.py y tests/check_v197_offline.py.
- [ ] Los recorridos viewport_sections.py y viewport_mouse_qa.py incluyen aserciones nuevas sin ejecutar. Falta comprobar el ZIP en Blender, el orden de la barra, avisos, F9, Undo/Redo, aislamiento y Rayos X con y sin Sketch-Engine. Las pruebas simuladas no miden la salida GPU.

## 2. Hoja de ruta restante

- [x] K8 / v1.10.8. Precisión en Move, Push/Pull, Offset y Rotate.
- [x] K9 / v1.10.9. Precisión de arcos, rectángulo girado, guías, escala y bisel.
- [x] K10 / v1.10.10. Revisión de interacción, accesos, mensajes, escala de cursor y salida de grupo.
- [x] K11 / v1.10.11. Rectángulo sobre cara y filtro de imanes traseros en Rust.
- [x] K12 / v1.10.12. Precisión de Scale por dimensión, pullback lineal bajo cizalla y política híbrida en grupos cerrados.
- [ ] Incidencia independiente en `Shift+A` (`"arco"` en `1160 × 610` con `BS_QA_UI_SCALE=1.5`).
- [ ] J6/R. Regresión integrada de instancias con planos de corte distintos y Fase 3 con el paquete `37f2f359...` cuando se aporte.

Ver [next_steps.md](next_steps.md). Quedan la verificación con teclado físico y preferencias del usuario y la prueba en 4.2, cuyo ejecutable no está disponible.
