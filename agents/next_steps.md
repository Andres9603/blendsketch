# BlendSketch — Plan de Continuación (`next_steps.md`)

> **Base v1.10.19 (L3–L6 en revisión de fuentes)** · 2026-12-31. Conservar v1.10.14 como referencia.
> Leer [agents.md](agents.md), [progress.md](progress.md) y [render_engine_spec.md](render_engine_spec.md).

## Nuevo plan prioritario · Fase L (`L1`–`L6`, solicitudes del usuario)

L1 y L2 están completadas. Validar **L3–L6 con el nuevo núcleo**. Después siguen las verificaciones anteriores del teclado físico, Fase 3 y Blender 4.2.

### L1 completada (`v1.10.14`) · Limpieza de interfaz, nombres, atajos y entrada a grupos
- [x] **Quitar prefijo `Sketch `** de los nombres visibles de herramientas (`Bevel`, `Line`, `Move / Array`, etc.) sincronizando `SKETCH_WORKSPACE_TOOL_LABELS` y sus keymaps.
- [x] **`Enter` / `Numpad Enter` para entrar al grupo** `SketchGroup` seleccionado (junto al doble clic).
- [x] **Retirar herramientas nativas `Add Cube / Cone / Cylinder...`** del espacio de trabajo/edición CAD de BlendSketch para no mezclar con Blender (conservándolas fuera de CAD).
- [x] **Atajos predeterminados** · `Alt+X` Borrador, `E` Push/Pull clásico, `Alt+E` menú Push/Pull, `F` Offset, `Shift+M` Mirror, `Shift+R` Rotar, `Alt+S` Sígueme, `Shift+Alt+S` Corte y `Shift+Alt+X` Ejes. Mantener `R` rápido y `Alt+C` Clean Up.
- [x] Probar el registro reversible y los atajos guardados con `test_blender_v11014.py`. Probar las entradas y salidas con `--workspace` y los cuatro modos de Push/Pull con `--mouse`.

### L2 completada (`v1.10.15`) · Correcciones de `Offset`, `Bevel` y visualización de `Vértices`
- [x] **Bug de `Offset` múltiple hacia adentro:** corregir la dirección/signo cuando se aplica sobre varias caras/elementos para que todos vayan hacia adentro y no reboten hacia afuera al llegar a la arista.
- [x] **`Bevel` con bordes externos marcados:** dejar `HARD` las dos aristas exteriores del bisel y `SOFT` únicamente las aristas internas intermedias.
- [x] **Entrada de Bevel solicitada por el usuario.** Tras el primer clic, escribir el ancho. Tab pasa a segmentos enteros. Shift+Tab vuelve al ancho. Resaltar el campo activo, conservar ambos valores al alternar y actualizar la vista previa sin confirmar ni abrir el menú de edición. Conservar arrastre horizontal, rueda, sufijo `8s`, unidades, Enter, Esc, Deshacer y F9. Probar `2cm → Tab → 6 → Shift+Tab → 3cm → Enter`, valores inválidos y cancelación. Comprobar que Tab sigue abriendo el menú fuera de una operación.
- [x] **Vértices discretos estilo Blender + oclusión real:** sustituir el azul exagerado por puntos discretos estilo Blender y ocultar vértices detrás de caras en modo sólido normal, revelándolos solo con `Alt+Z` (Rayos X).

### L3 (`v1.10.16`) · Guías, Cortes y Cotas dentro del grupo

Fuentes reconstruidas y publicadas en rama separada. No marcar completada hasta comparar la copia Windows y pasar la QA con el núcleo real. Los siguientes puntos ya tienen implementación candidata; falta validar el recorrido completo. Ver progress.md.
- [ ] **Guías (`Tape` / `Protractor`):** guardarlas dentro del grupo abierto (como SketchUp) y mejorar su selección y borrado (`Select` + `Supr`/`X` y `Eraser`).
- [ ] **Planos de Corte (`Section Plane`):** guardarlos dentro del grupo abierto, facilitar selección/borrado y añadir bloqueo de eje con `X`/`Y`/`Z` y flechas `↑`/`→`/`←` al colocarlos (estilo SketchUp).
- [ ] **Cotas 3D (`Dimensions`):** color negro por defecto y visibilidad en el Outliner bajo el nombre `SketchMeasure` (dentro de su grupo).

### L4 (`v1.10.17`) · Dibujo, selección y Mirror vinculado

Cambios implementados en las fuentes. Lista pendiente de verificación con el núcleo real en Blender.

- [ ] Compilar Rust, ejecutar la regresión `stroke_targets_respect_clips_and_leave_the_graph_untouched`, renovar el módulo nativo y correr `test_blender_v11016.py`, `test_blender_v11017.py`, las suites históricas y los cuatro controles offline.
- [ ] En Shift+A buscar diámetro. Probar dos extremos, medida exacta, lados, F9 y polígonos con `6p` en Circle. Repetir `--add-menu` y `--draw`.
- [ ] En B probar Ctrl antes y después del anclaje, medidas totales, Shift cuadrado y Alt temporal sobre una cara densa. Mantener el inicio de rectángulo rotado con Alt+clic. Repetir `--rectangle-snap`.
- [ ] Probar Caja, Circle / Spray y Lazo en distintos niveles, con rueda, Shift, Ctrl, Esc, Undo/Redo, cortes, vértices, geometría oculta y Alt+Z. Revisar caras cóncavas y grupos solapados.
- [ ] En Shift+M comparar Ctrl y Alt al editar la copia. Probar L, Esc y padres con escala no uniforme. Revisar la geometría suelta y grupos anidados antes de empaquetar.

### L5 (`v1.10.18`) · Conversión Blender ↔ BlendSketch y desactivación

Fuentes implementadas. La prueba de Blender con sustituto del núcleo no cubre el importador Rust.

- [ ] Desde rust_core ejecutar `cargo test --locked --no-default-features` y compilar la extensión Windows x64. Confirmar los métodos nuevos en el módulo cargado.
- [ ] Ejecutar en perfiles temporales, sin `--stub`, las suites `tests/test_blender_v11016.py`, `tests/test_blender_v11017.py` y `tests/test_blender_v11018.py`. Repetir las regresiones y los controles offline.
- [ ] Comprobar con una extensión instalada en Blender 5.2 la desactivación por Preferencias, la recarga de scripts, la actualización y el cierre. Solo la desactivación explícita debe convertir. Verificar Edit Mode, guardar, reabrir y reactivar.
- [ ] Validar en escenas desechables grupos anidados, instancias seleccionadas parcialmente, cortes con huecos, aristas sueltas, PBR, UV antes y después de una edición, normales, Undo/Redo y rendimiento en mallas densas. Comprobar el manejo de errores ante grafos dañados.
- [ ] Validar el ZIP antes de distribuirlo. No confundir las fuentes con un instalador.

### L6 (`v1.10.19`) · Transformaciones rápidas y referencias

Implementación en fuentes. Pendientes de integración y QA en perfil temporal.

- [ ] Ejecutar `cargo test --locked --no-default-features` desde rust_core y compilar la extensión Windows x64. Probar `tests/test_blender_v11019.py` sin `--stub` junto con L3–L5. No reutilizar el .pyd anterior.
- [ ] En Blender 5.2 verificar G sin saltos, G B con destino magnético, X/Y/Z, planos y desplazamiento escrito. Probar M, Ctrl, Alt, Alt+D, *5 y /5. Repetir las suites de copias, instancias y precisión de transformaciones.
- [ ] En G G probar vértices y aristas de distinta longitud, cruces, extremos, selección parcial, proyección de canto, materiales, Esc, F9 y Undo/Redo. La elección depende de la dirección proyectada y requiere un recorrido por vértice.
- [ ] Probar Shift+R sin imán, sobre cara y vértice, eje antes y después del clic, flechas y copias radiales. Comparar R, R R y R B en vista ortográfica y perspectiva, incluyendo grupos reflejados y con escala desigual.
- [ ] Probar S B con tres puntos, factor, longitud exacta y restricciones. Conservar S 0, S -1, la jaula y las regresiones K12. Revisar dos vistas y teclado latinoamericano. Validar el instalador antes de distribuir.

## Pendientes posteriores (después de Fase L · plan previo conservado)

K13 y J6/R (`v1.10.13`) quedaron completadas. Estos puntos del plan anterior se conservan para retomarlos después de Fase L (o antes si el usuario cambia prioridad):

- [ ] **QA manual en perfil habitual.** Teclado físico latinoamericano (coma, punto y coma, `*`, `/`, `Alt+Z`), escala de interfaz habitual, dos vistas 3D simultáneas, revisión visual del nuevo menú `Shift+A` y sensibilidad de Rectángulo (`B`) en escenas densas del usuario.
- [ ] **Integración Fase 3.** Repetir `tests/phase3_integration.py` cuando se disponga del paquete aislado de Sketch-Engine `0.5.16` SHA-256 `37f2f359...` (ni en `v1.10.12` ni en `v1.10.13` se tocaron `viewport_overlay.py`, `materials.py` ni `SKM8`).
- [ ] **Blender 4.2.** Repetir `--install-only` y suites headless cuando exista ejecutable de Blender 4.2 en el equipo.

## K13 y validación J6/R · v1.10.13 completada

- [x] **Incidencia independiente del buscador (`Shift+A`).** Reproducida en Blender 5.2 (`1160 × 610`, `BS_QA_UI_SCALE=1.5` → `1.875×`): confirmada como bug del `ui_searchbox` nativo de Blender 5.2 al recortarse sobre el cursor (afecta también al `Shift+A` nativo de Blender; en Blender 4.4.3 pasa), más desbordamiento de `VIEW3D_MT_sketch_add` y duplicados de `Recientes`.
- [x] Implementado menú modal temático en 2 columnas (`blender_addon/add_menu.py` + `SKETCH_OT_choose_drawing(interactive=True)` en `shortcuts.py`) con búsqueda ES/EN sin tildes, sin duplicados y foco inmune al cursor estático; compactado `VIEW3D_MT_sketch_add` a 2 columnas conservando 98 clases, 28 herramientas, etiquetas, orden y atajos, sin tocar `viewport_overlay.py`, `materials.py` ni `rust_core/`.
- [x] Validados `build.ps1` (90 pruebas Rust, 31 suites Blender 5.2 incluida `test_blender_v11013.py`, ZIP), 4 suites offline, Blender 4.4.3 (`v11013`, `v11010`, `v1100`, `v181`, `--install-only`, `--draw` en `1160 × 610` `1.5×`) y Viewport QA en Blender 5.2 (`--install-only`, `--add-menu` en `1.5` y `1.0`, `--draw` en `1.0` y `825 px` `1.5`, `--mouse`, `--interaction`, `--vertices`, `--scale-precision`).
- [x] **J6/R completada (`tests/viewport_sections.py` + `--mouse`).** Ejecutadas y revisadas visualmente las 4 variantes (`default`, `--reverse-names`, `--unique`, `--cad-only`) en directorios independientes con Sketch-Engine `0.5.16` (`0b3c2bf6...`) y BlendSketch `1.10.13`, sin modificar el renderizador. Se conserva explícita la limitación de malla compartida en Blender (`Make Unique` para cortes distintos simultáneos).

## K12 · v1.10.12 completada

- [x] Medida la diferencia entre proyectar la caja (`AABB`) y vértices reales en jerarquías con rotación y escala no uniforme, `Sketch Axes`, triángulo oblicuo, círculo girado 45° y padre cerrado con hijos girados. Reproducido y corregido el bug de `CUSTOM` en Rust bajo cizalla (`linear_local = A⁻¹ M_w A`) y añadido `measure_world_spans`.
- [x] Política híbrida para grupos cerrados con cizalla (`matrix_has_shear` + `bake_group_scale`): hornea exacto en Rust en hojas únicas y bloquea con aviso claro en instancias compartidas o grupos con hijos (sin descarte silencioso de cizalla en `matrix_basis`).
- [x] Etiquetas claras de dimensión (`Medida X`, `Mayor XY (X)`, `Mayor (X)`, `Medida eje`, `Lado X`, `Diag. XY`, `Diag. 3D`, `Sin extensión en este eje`) y preservación de `Escala` sin unidad, `0`, `-1` y pivote central.
- [x] Validados `build.ps1` (90 pruebas Rust, 30 suites Blender 5.2, ZIP), 4 suites Python offline, Blender 4.4.3 (`v11012`, `v191`, `v193`, `--install-only`) y 9 recorridos de Viewport en Blender 5.2 (`--scale-precision` en escalas `1.0` y `1.5` con dos vistas 3D, `--tools-precision`, `--transform-precision`, `--measures`, `--interaction`, `--mouse`, `--rectangle-snap`, `--plane`).
- [ ] Pendiente: repetición de Fase 3 con el ZIP `37f2f359...` y revisión manual en teclado latinoamericano.

## K11 · v1.10.11 completada

- [x] Reproducidos extremo, punto medio y origen detrás de una cara. Filtrado en Rust antes de elegir el candidato. Verificada la prioridad de una esquina válida a 4 px.
- [x] Radio propio, Ctrl temporal, Shift explícito y límite en pantalla al sugerir un cuadrado. Se conserva la sensibilidad de las demás herramientas.
- [x] Incorporadas pruebas de Rust, test_blender_v11011.py y --rectangle-snap con vista ortográfica, perspectiva, confirmación y cancelación.
- [ ] QA adicional cuando haya escena de usuario. Probar caras diminutas, zoom extremo, recortes, referencias de otra instancia en el mismo plano tapadas por un tercer grupo, Ctrl desde el primer clic y latencia en archivos grandes.

## K10 · v1.10.10 completada

- [x] Menús de dibujo, edición, vértices y Push/Pull. Restauración de herramienta y limpieza de estados transitorios.
- [x] Clásico con mensajes de error, medidas entre paneles, cursor a escala, encabezado del rectángulo girado y teclado simulado.
- [x] Pruebas de ejes personalizados en jerarquía, F9, Undo/Redo, plano oblicuo, instalación y Fase 3. Los resultados y límites están en [progress.md](progress.md).

## K9 · v1.10.9 completada

- [x] Arcos de cuerda, por centro y de tres puntos. Segmentos, radios, barrido y corrección.
- [x] Rectángulo rotado con base, ancho e inclinación, restringiendo la inclinación en plano fijo.
- [x] Cinta métrica, reescalado proporcional, guía angular y pendiente.
- [x] Escala rápida por dimensión, jaula, validación de bisel y entrada con Retroceso.
- [x] Añadidos test_blender_v1109.py, --tools-precision y phase3_integration.py. Ver resultados y límites en [progress.md](progress.md).

## K8 — v1.10.8 precisión en transformaciones y modelado (completada)

**Objetivo.** Conseguir que la medida introducida, la geometría previsualizada y el resultado confirmado representen la misma operación en las herramientas principales, incluyendo las variantes de teclado, ratón y F9.

### K8.0 — Diagnóstico y línea base

- [x] Revisados los operadores y reproducida la línea base sobre v1.10.7 (`tests/test_blender_v1107.py`, `viewport_precision.py`, `--copy`, `--linked`, F9).
- [x] Endurecidos `parse_vcb_length_meters` y `parse_vcb_angle_or_slope_rad` en `operators/input.py` y añadidos `signed_vcb_length` y `signed_vcb_angle_rad` para distinguir vacío, inválido/incompleto, fuera de dominio y cero, manteniendo `measure_error` y el texto hasta corregirlo.
- [x] Mantenido el núcleo `rust_core/` intacto (`SKM8` sin cambios); la paridad `preview == apply` se verifica con el núcleo compilado en `tests/test_blender_v1108.py`.

### K8.1 — Move y series

- [x] Unificados `_refresh_dragging`, `_accept_drag` y `_accept_post_array` en `SKETCH_OT_move_array` (`operators/transform.py`). Se añade `is_array_input`, guard `pointer_moved` (sin dirección aleatoria por redondeo subpíxel), bloqueo `X` preservando `5x` (`self.typed_buffer.isdigit()`), fallback con `get_working_axes_world`, limpieza de buffer al pasar a `POST_ARRAY` tras clic y filtro de modificadores en `_array_char`.
- [x] Probados `50cm`, `-50cm`, bloqueo de eje, dirección no definida, copias independientes (`Ctrl`), instancias (`Alt` + hijo nativo), `*0` conservado, `*5`, `/5` (normales y numpad), `Esc`, `F9`, `Undo/Redo` y rechazo de hermano nativo.

### K8.2 — Push/Pull

- [x] Revisados `SKETCH_OT_push_pull` y `SKETCH_OT_multi_push_pull` (`operators/extrude.py`). Añadido `_multi_push_pull_local_params` compartido entre vista previa y confirmación, unificado `_accept`, `alt_pending` para aislar `Alt+Z` de *Espesor uniforme*, `TAB` refrescando normales/resaltado, bloqueo `X/Y/Z` en `VECTOR` incluso con medida escrita y guarda de doble clic cuando hay texto activo.
- [x] Probadas extrusiones `+0.5 m`/`-0.5 m`/`-0.2 m`, dos caras no coplanares en grupo rotado y escalado, los cuatro modos, instancia vinculada, `Esc`, `F9` y `Undo/Redo`.

### K8.3 — Offset

- [x] Revisado `SKETCH_OT_offset_face` (`operators/offset.py`). Añadido `_offset_plane_scale` con `get_effective_world_matrix`, compatibilidad con tokens F9 heredados, unificado `_accept`, `measure_error` para distancia inválida/excesiva sin mutar el grafo, `Alt+Z` y guarda de doble clic con entrada activa.
- [x] Probados interior/exterior `20cm`, cara con hueco (hueco conservado), cadena abierta de 3 aristas, grupo escalado 2×, distancia imposible (`-5.0`/`-10.0`), instancia vinculada, `Esc`, `F9` y `Undo/Redo`.

### K8.4 — Rotate

- [x] Revisado `SKETCH_OT_rotate_array` (`operators/transform.py`). Añadido `parse_rotate_char`, vista previa numérica/pendiente en transportador y en copias (`_draw_move_preview` acepta `Matrix` 4×4), unificados `_accept_step2` y `_accept_step3`, `BACK_SPACE` refrescando vista previa y `X` reservado a `self.typed_buffer.isdigit()` para `3x`.
- [x] Probados `45°`, `-90°`, `180°`, pendiente `1:12`, `0`/`1:` inválidos + Retroceso, copia con vista previa cian, `*0` conservado, `*3`/`/3`, subgrupo transformado, `Esc`, `F9` y `Undo/Redo`.

### K8.5 — Criterios de cierre

- [x] Añadidos `tests/test_blender_v1108.py` y `tests/viewport_transform_precision.py` (`--transform-precision` en `tests/run_viewport_qa.py`, con soporte `BS_QA_X`/`BS_QA_WIDTH`).
- [x] Verificado que no se crean objetos ni se muta el grafo durante vista previa/errores y que `Esc` restaura el estado previo.
- [x] Ejecutados `build.ps1` (86 tests Rust, 26 suites Blender 5.2, validación SHA256), las 4 suites `check*_offline.py`, `--install-only`, `--transform-precision`, `--precision`, `--measures`, `--copy`, `--linked`, `--draw` y `--plane` en Blender 5.2, y `test_blender_v1108.py` + `--install-only` en Blender 4.4.3. *(Pendiente: Blender 4.2 por ejecutable ausente).*
- [x] Actualizados `README.md`, `blender_manifest.toml`, `progress.md`, `agents.md` y `next_steps.md`; generados `sketch_mode_core-1.10.8.zip` y `BlendSketch-1.10.8-proyecto.zip` localmente sin tocar `D:\workspace\BlendSketch-1.10.7`.

## Fase K · Acceso y edición de geometría

- [x] K0 y K1 en v1.10.0. Regresión de la base v1.9.9 y acceso a las herramientas de dibujo desde Shift + A. Conservar el texto nativo de Blender.
- [x] K2 en v1.10.1. Make Face desde Alt + F, Tab, panel N y menú contextual. Crear caras en contornos seleccionados. Mostrar en la vista previa los huecos, los extremos abiertos y los contornos fuera del plano. Respetar perforaciones deliberadas. Exigir confirmación para cerrar separaciones con tolerancia y permitir deshacer en un paso.
- [x] K3 en v1.10.2. Clean Up desde Alt + C, Tab, panel N y menú contextual. Limpieza con informe previo de duplicados, caras degeneradas y discontinuidades. Permitir elegir qué corregir. Conservar por defecto aristas sueltas, materiales, cotas, curvas e instancias.
- [x] K4 en v1.10.3. Plano temporal desde Shift + W, Tab y panel N. Cara nativa o CAD, tres puntos, planos del grupo, giro, guías de proyección y bloqueos en el plano.
- [x] K5 en v1.10.4. Selección por vecinos, componentes, camino más corto, altura y plano. Menú V, Tab, cabecera y panel N.
- [x] Integración en v1.10.5. Materiales PBR de la rama modificada, búsqueda, paginación y selección K5.
- [x] K6 en v1.10.6. Indicador de medidas en vivo, modo al escribir y visualización clásica. Verificar con --measures y --copy.
- [x] K7 en v1.10.7. Medidas exactas durante el dibujo de líneas, rectángulos, círculos y polígonos. Confirmación con clic o Enter y corrección con Retroceso. Verificar con --precision.
- [x] K8 en v1.10.8. Precisión unificada en Move, Push/Pull (4 modos), Offset y Rotate; verificación con --transform-precision, 26 suites Blender 5.2 y Blender 4.4.3.
- [x] K9 en v1.10.9. Medidas de dibujo y edición. Ver --tools-precision.
- [ ] Verificar el teclado físico y la escala de interfaz habitual. Mantener las pruebas de cortes de instancias con Sketch-Engine como validación independiente.

## Fase J · Flujo de modelado y estabilidad

### Entrega v1.9.5

- [x] J1. En la vista 3D, Supr y X tratan los grupos seleccionados como jerarquías. Antes, Blender borraba los padres seleccionados en modo Objeto y dejaba los hijos sueltos. Se preservan las ramas protegidas y el deshacer. Explode continúa como operación explícita.
- [x] J2a. Las copias de grupos con Move y Rotate se independizan del origen. Conservar vínculos internos en cada árbol, mallas nativas, transformaciones, datos de caras y materiales. Los vínculos existentes permanecen. Flip sigue fuera de esta entrega.
- [x] J2b. El asterisco y la división se leen según el carácter escrito y el teclado numérico. Una nueva expresión reemplaza la serie vigente. Comprobar `tests/viewport_copy.py` y `tests/test_blender_v195.py`.

### Entrega v1.9.6 · J2a y J3

- [x] Move permite elegir Ctrl para copia independiente y Alt para instancia en grupos cerrados. El gesto de navegación y Alt+Z dejan intacto el modo. Se conserva la elección en series y F9.
- [x] Alt+D inicia el desplazamiento vinculado de la selección. Ctrl+L abre Link Object Data para vincular al activo y conservar los hijos de cada destino. Se valida la selección antes de reemplazar datos. Cotas usa Alt+Shift+D por defecto.
- [x] Vista previa de la jerarquía en cian o violeta. Reutiliza lotes GPU y aplica la traslación de la medida, el eje y el imán. Si una malla supera las 100 000 aristas, se muestra su caja. Las aristas y caras sueltas siguen usando la previsualización del núcleo.
- [x] Las pruebas `test_blender_v196.py` y `viewport_linked.py` cubren la edición vinculada, la independencia de las copias, el guardado, F9, el historial, los atajos y la cancelación. Consultar [progress.md](progress.md) para resultados y límites.

### Estado v1.9.7

J4 y J5 implementados. Los puntos siguientes se mantienen abiertos hasta validar la interfaz. Verificar también el ancho con movimiento horizontal y Shift, la rueda en ambos sentidos de 1 a 64, 6s y 2cm. Confirmar con clic y Enter. Probar Esc y F9. El instalador se creó con Python sin ejecutar Blender por petición del usuario.

### J4 — Recalcular normales (v1.9.7 implementada, QA pendiente)

- [ ] Incorporar una acción visible **Recalcular normales**, accesible desde el menú contextual y el panel N; proponer Shift+N en el grupo abierto, como Blender, después de validar que no colisiona. Ya existen Reverse Faces y Orient Faces; el segundo llama a `KERNEL.orient_faces` con la primera cara seleccionada. Ampliar el flujo en Rust cuando haga falta para recorrer los componentes correspondientes a la selección (o toda la geometría del grupo abierto si no hay selección), sin exigir elegir una cara de referencia para cada sólido. Preservar Reverse Faces como inversión explícita.
- [ ] Orientar los sólidos cerrados coherentemente hacia fuera utilizando topología y volumen firmado; para superficies abiertas conservar una referencia estable (cara seleccionada/activa cuando exista, criterio determinista en caso contrario). Informar de las ambigüedades de superficies no manifold o abiertas y no prometer exterior geométrico donde no está definido. No modificar otras propiedades: materiales, UV, huecos, flags HIDDEN/SOFT, IDs y selección. Sincronizar instancias vinculadas y preservar independencia de copias.
- **Aceptación:** cubo con caras invertidas, varios sólidos desconectados, superficie abierta, hueco, cilindro, topología no manifold, grupo girado/espejado y objetos vinculados. Verificar orientación visual frente/dorso, volumen cuando sea aplicable, Undo/Redo, guardado y reapertura. No usar bmesh para sustituir el cálculo CAD f64.

### J5 — Herramientas e iconos (v1.9.7 implementada, QA pendiente)

- [ ] **Bevel / Fillet** como herramienta independiente con icono en barra T, situada junto a Offset y las herramientas de modelado, con indicación en cursor y encabezado. Reutilizar `SKETCH_OT_bevel_edges` en `entity_info.py` y su historial F9; añadir selección de aristas y acceso desde la herramienta, sin duplicar el cálculo Rust. Mantener ancho/radio, segmentos (`Ns`), chaflán/redondeo y Esc. Los límites geométricos actuales permanecen hasta una ampliación específica.
- [ ] **Bote de pintura (K)** al final del bloque de herramientas CAD de la barra T (después de las herramientas de construcción y medición). Actualmente se registra entre Borrador y Línea en `__init__.py`. Actualizar el orden de registro sin alterar el grupo desplegable Push/Pull ni su índice, ajustar iconos/cursor y conservar el atajo K, cuentagotas, pintura y controles actuales.
- **Aceptación:** revisar la barra en una y dos columnas, escalas de UI 100 % y 150 %, selección por icono, cambio de herramienta, encabezado/insignia, entrada/salida de grupo, tecla K, F9 y Ctrl+Z del bisel. Comparar el nuevo acceso al bisel con la operación ya existente.

### J6 — Cierre y regresión integrada

- [x] v1.9.8. Ruta sin Blender en build_offline.py. La prueba de instancias a dos alturas usa el mismo sincronizador y exportación Rust con una malla simulada. El recorte de una instancia está ligado a las otras. Ver progress.md.
- [x] v1.10.13: probado el ZIP y corrido `viewport_sections.py` con Sketch-Engine `0.5.16` (`0b3c2bf6...`) y `sketch_mode_core-1.10.13.zip` en 4 directorios nuevos (`default`, `--reverse-names`, `--unique` y `--cad-only`, todos `PHASE R PASS` con capturas revisadas) y `--mouse` (`Shift+N` y bisel con rueda/`6s`/`2cm`/F9/vinculada). Queda solo QA manual física en el perfil habitual.

- [ ] Seguir el flujo de compilación y pruebas de la base (Rust offline, suites Blender históricas, nuevas suites por entrega, validación e instalación de ZIP y recorridos de Viewport). Reproducir las secuencias del usuario con eventos de clic y teclado, y registrar resultados antes/después. Añadir pruebas específicas del teclado físico y diferentes distribuciones en el perfil habitual cuando esté disponible.
- [x] Completada en `v1.10.13` la comprobación R de instancias con planos de corte distintos en Workbench y Sketch-Engine `0.5.16` (`default`, `--reverse-names`, `--unique`, `--cad-only`), manteniendo intacto el renderizador y conservando la limitación de recorte de mallas compartidas como riesgo explícito.
- [ ] Conservar compatibilidad SKM5–SKM8, archivos de versiones anteriores, componentes, cotas y materiales; no cambiar el contrato de renderizado. Probar Blender 5.2 y 4.4.3; 4.2 cuando esté disponible. Actualizar README, ayuda de atajos, progress.md y versiones únicamente al entregar cada implementación.

### J7 · Edición rápida y geometría de control

- [x] v1.9.9. Tab, vértices, aristas ocultas y suavizadas, bisel, normales y escala cero. Validación externa en tests/check_v199_offline.py.
- [ ] Validar el menú en un grupo, el Tab nativo fuera y el cambio de modo durante Push/Pull. Revisar en ambos motores los puntos recortados, el resaltado de selección y los trazos ocultos.
- [ ] Ensayar G, R, Supr, S → 0 y S → X → 0 con varios puntos y una arista oculta. Repetir con Ctrl + Z, F9, jaula, grupos rotados, mallas vinculadas y grupos con hijos.

## Estado de la fase I

I1 a I6c pasaron las pruebas automáticas en 5.2. Los eventos de ventana no sustituyen la comprobación física en el perfil habitual. La instalación de Blender 4.2 sigue pendiente porque falta el ejecutable.

### Base de trabajo

1. Partir de la rama `codex/v1.10.19-l6` en v1.10.19, verificar L3–L6 antes de distribuir y conservar las suites históricas, incluyendo `test_blender_v11015.py`, `test_blender_v11014.py`, `viewport_workspace.py`, `test_blender_v1108.py`, `test_blender_v11011.py`, `test_blender_v11012.py`, `test_blender_v11013.py`, `viewport_transform_precision.py`, `viewport_scale_precision.py` y `viewport_add_menu.py`. Mantener las versiones en ramas separadas de main.
2. Con Blender 5.2, `.\build.ps1` ejecuta 91 pruebas Rust y 33 suites Blender en la v1.10.15. Probar el ZIP con `python tests/run_viewport_qa.py --install-only`. Los recorridos sin argumentos y con `--mouse` abren ventanas. Respetar la preferencia del usuario de usar el monitor 2.
3. Si hay Blender 4.2, apuntar `BLENDER_EXE` a su ejecutable, repetir `--install-only` y ejecutar las suites v182 y v190–v194 en segundo plano. Registrar versión y resultados. No deducir compatibilidad a partir de Blender 4.4.3.
4. En el perfil habitual, revisar la selección por caja, el menú radial, Mirror con Ctrl, el panel inferior izquierdo y el sombreado de polígonos. Comparar el panel con F9 en la misma esquina. Comprobar el rechazo de un radio insuficiente sin perder la operación previa.
5. Diagnóstico R de aristas y Ctrl+R completado. Consultar [resultados y reproducción](render_engine_spec.md#8-fase-r). El fallo original no apareció con los paquetes probados.
6. Siguiente comprobación sugerida en la fase R. Probar la misma malla CAD en dos instancias con planos de corte diferentes. Comparar Workbench y Sketch-Engine al alternar el nivel de edición, Hide Rest of Model y Rayos X. Registrar qué se recorta en cada instancia y comprobar que los datos compartidos se conserven. Mantener el motor en solo lectura. Si falla Ctrl+R en el perfil habitual, registrar versión y opciones de Wire y Overlays antes de atribuirlo a uno de los complementos.

### I6c — Casos de regresión

1. **Círculo y polígono.** Comprueba `SKETCH_OT_draw_circle` en `blender_addon/operators/curves.py`. Conserva centro, plano, orientación y tipo. Expón radio y segmentos en F9. Prueba 1 → 2 → 3 m y 12 → 24 → 16 segmentos. Debe quedar una sola figura de 3 m y 16 segmentos, con el tipo de arista original.
2. **Arcos.** Revisa los operadores de dos puntos, centro y tres puntos. Conserva el sentido y los anclajes de cada modalidad. En un arco con extremos fijos rechaza un radio menor que la mitad de la cuerda. Comprueba que invertir la orientación del plano preserve el arco elegido.
3. **Bisel y redondeo.** Revisa `SKETCH_OT_bevel_edges` en `blender_addon/entity_info.py`. Recupera las aristas originales al variar ancho, radio o segmentos. Prueba el paso de chaflán a redondeo y un radio excesivo sin dejar geometría parcial.

**Criterios de cierre.** Comparar cada reajuste con una ejecución directa del valor final. Probar instancias vinculadas, grupo equivocado, datos obsoletos, cancelación y un único Ctrl+Z seguido de Ctrl+Shift+Z. Mantener la suite de regresión v192 y la prueba de Viewport con el ZIP instalado.

## 1. Dónde quedamos

| Versión | Contenido | Verificación |
| :--- | :--- | :--- |
| `v1.4.0` | Lápiz sobre `SOFT`, grupos anidados, atenuación para RenderEngine propio, `Axes`, `Protractor`, `Tape Resize`, VCB global | Rust + Blender headless |
| `v1.5.0` | Iconos GPU en cursor (`draw_cursor`), `Flip 3D` en barra `T`, grupo desplegable Push/Pull (Normales / Individual / Vectorial) | Rust + Blender headless |
| `v1.6.0` | `SKM8` (materiales por cara, UVs 1m, cotas), `Paint Bucket` (`K`), `Section Plane` (`Alt+S`) + *Slice*, Componentes (`Alt+G`), Cotas 3D (`Alt+D`) | Rust + Blender headless |
| `v1.6.1` | Migración sin renumerar, huecos pasantes, actualización local del corte e instancias | Rust + Blender headless + Viewport parcial |
| `v1.6.2` | Pintura sin escritura durante el dibujo, cursor y cierre de operadores modales | Rust + cuatro suites headless + Viewport con ZIP instalado |
| `v1.7.0` | Entity Info, bisel y redondeo prismáticos, inspección de normales y cotas individuales | Rust, cinco suites headless y Viewport en perfil temporal |
| `v1.8.0` | Texto, etiquetas, páginas, tags, OBJ, DXF de secciones y estilos GPU | Rust, seis suites headless y Viewport con el ZIP instalado |
| `v1.8.1` | Operadores modulares, verificación local, caché de volumen y contrato SKM8 | Rust, ocho suites y Viewport con el ZIP instalado |
| v1.8.2 | Agrupación mixta, cursor, Mirror y menú radial de Push/Pull | Rust, nueve suites y Viewport |
| v1.9.0 | Historial CAD y F9 en Push/Pull y Offset | 62 pruebas Rust, diez suites Blender 5.2 y Viewport con el ZIP instalado |
| v1.9.1 | F9 en transformaciones, jaula y series | 62 pruebas Rust, once suites Blender 5.2 y Viewport. Suite v191 en 4.4.3 |
| v1.9.2 | F9 en curvas, biseles y redondeos | 64 pruebas Rust, doce suites Blender 5.2 y Viewport. Suite v192 en 4.4.3 |
| v1.9.3 | Jaula con padre girado y prueba de controles F9 | 64 pruebas Rust, trece suites Blender 5.2 y dos recorridos de Viewport. Suites v191–v193 en 4.4.3 |
| v1.9.4 | Fase I, unidades en arcos, pruebas de interfaz e instalación | 64 pruebas Rust, 14 suites y dos recorridos en 5.2. Seis suites en 4.4.3 |
| v1.9.5 | J1 y J2, borrado de jerarquías, series y copias independientes | 64 pruebas Rust, 15 suites de Blender 5.2 y prueba de teclado y ratón de Move. Suites v191 y v195 en 4.4.3 |
| v1.9.6 | J2a y J3, Move con instancias y vista previa | 64 pruebas Rust, 16 suites de Blender 5.2, v196 en 4.4.3 y pruebas del ZIP |
| v1.9.7 | J4 y J5, normales y bisel interactivo | 66 pruebas Rust y controles externos |
| v1.9.8 | J6 parcial, recorte y regresión | 67 pruebas Rust y dos suites externas de Python |
| v1.9.9 | J7, edición rápida y aplanado | 69 pruebas Rust y tres suites externas de Python |
| v1.10.0 | K0 y K1, menú de dibujo | Ver progress.md |
| v1.10.1 | K2, Make Face | Ver progress.md |
| v1.10.2 | K3, Clean Up | Ver progress.md |
| v1.10.3 | K4, plano temporal | Ver progress.md |
| v1.10.4 | K5, selección avanzada de vértices | Ver progress.md |
| v1.10.5 | Integración de materiales PBR y K5 | Ver progress.md |
| v1.10.6 | K6, indicador dinámico de medidas | Ver progress.md |
| v1.10.7 | K7, dibujo con medidas exactas | 86 pruebas Rust, 25 suites Blender 5.2, 4 suites Python, 4 recorridos de Viewport e instalación/reinicio |
| v1.10.8 | K8, precisión en Move, Push/Pull, Offset y Rotate | 86 pruebas Rust, 26 suites Blender 5.2, 4 suites Python, 8 recorridos Viewport (incluido `--install-only`) y Blender 4.4.3 |
| v1.10.9 | K9, precisión de dibujo y edición | 86 pruebas Rust, 27 suites de Blender 5.2 y Fase 3 con Sketch-Engine |
| v1.10.10 | K10, menús, cursor a escala y salida de grupo | 86 pruebas Rust, 28 suites de Blender 5.2, `--interaction` y Fase 3 |
| v1.10.11 | K11, imanes de Rectángulo sobre cara | 88 pruebas Rust, 29 suites de Blender 5.2, `--rectangle-snap` y Fase 3 |
| v1.10.12 | K12, precisión de Scale por dimensión, pullback lineal y política híbrida | 90 pruebas Rust, 30 suites Blender 5.2, 4 offline, Blender 4.4.3 y 9 recorridos Viewport |
| v1.10.13 | K13, menú modal `Shift+A` en 2 columnas inmune al hover + `VIEW3D_MT_sketch_add` compacto + validación J6/R | 90 pruebas Rust, 31 suites Blender 5.2, 4 offline, Blender 4.4.3, `--add-menu`, `--draw`, `--mouse` y 4 variantes `viewport_sections.py` |
| v1.10.14 | L1, entrada a grupos con Enter, barra contextual y atajos | 90 pruebas Rust, 32 suites Blender 5.2, 4 offline, recorridos de viewport y L1 en Blender 4.4.3 |
| v1.10.15 | L2, Offset múltiple, Bevel con Tab y visibilidad de vértices | 91 pruebas Rust, 33 suites Blender 5.2, 4 offline, recorridos de viewport y prueba de vértices en Blender 4.4.3 |

## 2. Riesgos pendientes

- Una sola malla vinculada no admite geometrías recortadas distintas por instancia. Si los ámbitos difieren, se prioriza la instancia en edición y su rama antes de comparar los planos. Verificar con el motor propio sin modificarlo.
- Confirmar los nuevos atajos de L1 con el teclado físico y las preferencias del usuario. En particular, probar Alt+X y Shift+Alt+X, Alt+S y Shift+Alt+S.
- Revisar la legibilidad de los iconos y de sus insignias junto a los bordes con distintas escalas de interfaz. La prueba GPU detecta excepciones de dibujo. La inspección visual sigue pendiente.

## 3. Plan por fases

### Fase 0 — Estabilización v1.6.1 y v1.6.2

- [x] Migración de un SKM7 real, apertura de un .blend de v1.5.0 y reapertura en SKM8. Lectura básica de SKM5 y SKM6.
- [x] Nuevas pruebas en Rust para Multi-Push/Pull y cotas, incluido remove_dimension de la API. La edición individual en la interfaz queda en F4.
- [x] Suites en tests/ con rutas relativas. Pruebas de registro de las cinco herramientas superiores y el grupo de cuatro variantes. Revisión de las seis combinaciones y del ámbito de los atajos.
- [x] Pintura vinculada y Undo/Redo, correcciones de metadatos, planos móviles, inversión, cambio de ámbito, eliminación y desplazamiento del grupo con plano fijo.
- [x] Medición de 50 grupos y 25 desplazamientos. Mediana del handler de 6,696 a 0,381 ms. Una reexportación por movimiento local y cero sin cambios. Atenuación CPU de 0,163 ms.
- [x] Instalar el ZIP en un perfil temporal de Blender 5.2 y verificar los atajos con eventos simulados, incluidos Shift+D y Alt+G con selección válida y Alt+D al salir del grupo.
- [x] Ejecutar `python tests/run_viewport_qa.py`. Cubrir dibujo GPU de los 22 iconos, pintura sin preset, Alt+clic, Tab y Esc, tres cancelaciones de Dividir y una división en tres segmentos. Repetición adicional con interfaz al 150 %.
- [ ] Completar la revisión visual de la sección 5 en el perfil habitual y con el RenderEngine propio.
- [x] Fase F autorizada.

### Fase F (`v1.7.0`) — Inspector y herramientas Pro
- [x] **F1. *Entity Info* en `N -> BlendSketch`:** longitud de arista/curva, **área m²** de caras seleccionadas, radio y segmentos de círculos/arcos editables, material, volumen m³.
- [x] **F2. `Bevel / Fillet` CAD:** biselar/redondear aristas con VCB (radio/ancho, `Ns` segmentos) preservando `SOFT`.
- [x] **F3. Inspección de normales:** modo frente/dorso (azul/gris) + *Orient Faces* mejorado.
- [x] **F4. Edición de cotas:** seleccionar/mover/borrar una cota individual, editar texto, estilos (unidad, decimales).

La edición de longitud, radio y segmentos requiere geometría libre, sin huecos ni intersecciones. Los biseles admiten aristas prismáticas rectas con tres aristas en cada extremo, tapas perpendiculares y sin laterales compartidos. La edición de cotas se realiza desde el panel mediante desplazamiento local.

### Fase G (`v1.8.0`) — Flujo de trabajo y entrega
- [x] **G1. Texto 3D / etiquetas** (`3D Text`, *Leader Text*).
- [x] **G2. Escenas / Páginas** (guardar cámaras + estado de capas/secciones) y *Tags/Layers* por grupo.
- [x] **G3. Importar/Exportar:** `OBJ`/`DXF` de geometría y líneas 2D de un único corte.
- [x] **G4. Estilos de visualización** (aristas, perfiles, *X-ray*) según el contrato de `render_engine_spec.md`. Falta la validación visual en el motor propio.
- [ ] *Match Photo* queda como ampliación opcional.

### Fase H (`v1.8.1`) — Refactor y calidad continua
- [x] Dividir `modal_tools.py` en 18 módulos dentro de `operators/` y conservar las importaciones existentes.
- [x] Integrar las suites externas en `tests/` y ejecutarlas desde `build.ps1`. Añadir la opción `-Viewport` para comprobar el ZIP instalado.
- [x] Documentar los campos y el orden de [SKM8](skm8.md) y verificar la reescritura byte a byte.
- [x] Evitar recalcular el volumen de la misma revisión en cada consulta de Entity Info.

### Fase I — Experiencia de modelado
- [x] I1. Nuevo Grupo con selección de grupos, objetos nativos y geometría CAD.
- [x] I2. Invalidar cursor y previsualización al cambiar de herramienta.
- [x] I3. Ctrl con indicador + en Flip, confirmación al soltar arrastre.
- [x] I4. Menú radial Alt+P de los cuatro Push/Pull.
- [x] I5. Historial de selección y restauración de contexto con Undo/Redo.
- [x] I6a. Ajustar última operación en Push/Pull clásico, Normales, Individual, Vectorial y Offset. Recuperar la selección o la cara pulsada sin acumular cambios.
- [x] I6b (v1.9.1). Ampliar F9 a transformaciones, copias y series. Comprobar el pivote, el eje, los subgrupos y las instancias.
- [x] I6c (v1.9.2). F9 en curvas y biseles, con radio, segmentos y validación del resultado.
- [x] v1.9.3. Corregir la escala de subgrupos con padre girado y probar el panel F9 con eventos de ratón.
- [x] v1.9.4. Revalidar I1–I6c, corregir unidades y comprobar los controles F9 en perfiles temporales.
- [x] Fase R. Comparación de aristas nativas, Ctrl+R y Wire en Workbench y Sketch-Engine 0.5.16.

## 4. Reglas que NO se deben romper
- Todo elemento nace dentro de un `SketchGroup`; nunca se explota el último grupo raíz.
- Geometría/topología `f64` en `rust_core/`; Python solo UI, modales, `foreach_set` y overlays GPU.
- Los atajos CAD solo funcionan dentro de un grupo abierto. En la vista 3D, Supr y X también protegen jerarquías CAD cerradas en la raíz.
- Retrocompatibilidad de blobs (`SKM5`…`SKM8`).
- No tocar el motor de render del usuario: solo el contrato `blendsketch_*` y atributos (`sketch_edge_flags`, `sketch_face_id`, `material_index`, `UVMap`).
- Flujo: tests Rust → `cargo build --release` + copiar `sketch_core.dll` → `blender_addon/sketch_core.pyd` → suite Blender headless → `blender --command extension build/validate` → actualizar `progress.md` y la versión en `blender_manifest.toml` y `README.md`. El script `build.ps1` toma la versión del manifiesto.

## 5. Lista de comprobación de QA manual (Fase 0)
En Blender 5.2 se verificaron visualmente el panel Atajos, la barra T en dos columnas, la cabecera de cuatro modos, K y la pintura de caras, el interruptor del icono, los tres planos de Flip desde la barra T, Alt+P, la previsualización de Alt+S y una cota de 4 m con Alt+D y VCB. Repetir las acciones pendientes con el ZIP instalado y registrar herramienta, pasos y resultado.

1. **Cursor:** cada herramienta muestra su icono; cambia el badge con `Ctrl`/`Shift`/`Alt`; se oculta con el interruptor en `N`.
2. **Flip 3D (`Shift+F`):** sin selección → clic en grupo muestra 3 planos; clic en plano voltea; arrastrar mueve con imán; `Ctrl` copia; `Alt` local/global; con 2 grupos seleccionados.
3. **Push/Pull:** menú desplegable de la barra `T`; botones del encabezado; `Tab` cicla modos; Normales sobre cilindro/bóveda; Individual sobre varias caras; Vectorial con `X/Y/Z`.
4. **Paint Bucket (`K`):** pintar cara, superficie curva, grupo cerrado; `Alt` cuentagotas; `Ctrl`/`Shift`; dividir cara pintada; extruir cara pintada; UVs en metros con textura de prueba; *Undo/Redo*.
5. **Section Plane (`Alt+S`):** colocar sobre cara y con `X/Y/Z`; mover/rotar el plano (recorte en vivo); invertir; desactivar; *Create Group from Slice*; verificar en Workbench y en el RenderEngine propio.
6. **Componentes (`Alt+G`) y Cotas (`Alt+D`):** crear, insertar instancia, editar una y ver actualizar las demás; cota con VCB; reescalar grupo y ver cota.
7. **Guardar y reabrir `.blend`** tras todo lo anterior; abrir un `.blend` creado con `v1.5.0` o anterior.

---

### QA manual de la fase F

1. Probar un círculo suelto, un arco y una línea. Cambiar longitud y radio. Verificar áreas con huecos y volumen con escala de grupo.
2. Sobre un prisma, probar un chaflán de `20mm` y un redondeo de `6s` seguido de `20mm`. Verificar el acabado y la reversibilidad con Ctrl+Z.
3. Invertir una cara, comprobar el dorso gris y orientar desde esa misma cara. Revisar el color con espejo, recorte y el RenderEngine habitual.
4. Alternar dos cotas en el panel, cambiar el texto a `Altura <>`, mover una, eliminar la otra y revisar el resultado al reabrir el archivo.

### QA manual de la fase G

1. En un grupo abierto, colocar un rótulo con caracteres acentuados sobre una fachada y comprobar los huecos, la escala y los imanes. Editar una etiqueta en dos instancias vinculadas.
2. Alternar dos páginas con distinta cámara, visibilidad por tag y plano invertido. Repetir después de guardar y reabrir.
3. Exportar una planta asimétrica en DXF y un volumen en OBJ. Verificar dimensiones, orientación y origen con una aplicación externa. Probar los límites documentados en README.
4. Revisar aristas, siluetas de superficies curvas y líneas ocluidas en el motor habitual y en Blender 4.2. El test de eventos comprueba ejecución y estado, no la calidad visual.

### QA manual de la fase I

1. En el perfil habitual, seleccionar una cara con clic y otras con caja, entrar a un subgrupo y salir con Esc. Probar Ctrl+Z y Ctrl+Shift+Z paso a paso. Comprobar que los atajos nativos funcionan al salir.
2. En un cubo, seleccionar dos caras perpendiculares y extruir 0,5 m por Normales. Desmarcar Espesor uniforme en el panel inferior izquierdo con el ratón. La esquina debe cambiar sin pedir otra selección. Repetir con F9 y revisar la instancia vinculada.
3. Probar una cara sin preselección y pasar de 1 a 2 y 3 m. Confirmar una altura final de 3 m. Repetir con Offset en una cadena de aristas. La prueba de Viewport abre F9 con eventos simulados y modifica las propiedades mediante la API. Queda pendiente el uso manual del panel en Blender 5.2 y la comprobación en 4.2.
4. Abrir F9 con el ratón sobre el Viewport y editar los controles del círculo. Probar radios de 1, 2 y 3 m y pasar de 12 a 24 y 16 segmentos. La prueba --mouse cambia ambos campos con clics y escritura simulados. Hacer lo mismo con el polígono y revisar el sombreado.
5. En un arco con extremos separados 2 m, probar 0,9 m y luego 1,5 m de radio. Confirmar el rechazo del primero y comprobar los extremos y el lado del segundo. En tres puntos, el punto intermedio orienta el arco y puede quedar fuera al cambiar el radio. Revisar también el barrido y el cierre del sector por centro.
6. Cambiar de chaflán a redondeo en un prisma, deshacer y rehacer. Comprobar que sigue vinculado a su instancia. Revisar los tiradores de la jaula de escala en un subgrupo girado.

## 6. Continuación

Retomar la base v1.10.12 y los pendientes abiertos al comienzo de este documento (`Shift+A` `"arco"` en `1160 × 610` a escala `1.5`, QA manual con teclado latinoamericano y Fase 3 con `37f2f359...`). Completar las comprobaciones pendientes de J4 y J5 sobre la versión vigente, sin volver a una base antigua. J6 se ejecuta durante todas las entregas y al cierre. Mantener la QA manual de la sección 5 y cubrir cada fallo reproducible con una prueba. Consultar [skm8.md](skm8.md) antes de cambiar la persistencia.
