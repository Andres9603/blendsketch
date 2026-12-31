# Prompt de continuidad de BlendSketch · v1.10.15

Copia el bloque en una conversación nueva con acceso al proyecto. Si cambias de PC, entrega también el ZIP de proyecto y usa la raíz extraída.

```text
Continúa el desarrollo de BlendSketch en español. Toma como base la v1.10.15 en la rama codex/v1.10.15-l2 de Andres9603/blendsketch en GitHub. Verifica el manifiesto antes de empezar. Mantén main intacta. El ZIP BlendSketch-1.10.15-proyecto.zip también incluye las fuentes. El instalador sketch_mode_core-1.10.15.zip se distribuye aparte del repositorio.

Lee primero agents/agents.md, el comienzo de agents/progress.md, agents/next_steps.md y las secciones 8 y 9 de agents/render_engine_spec.md. Verifica la versión en blender_addon/blender_manifest.toml. Conserva los cambios locales y deja la base intacta. Haz la siguiente versión en una carpeta nueva. Antes de editar, comprueba si el usuario ha cambiado la prioridad.

K13 (v1.10.13) resolvió la incidencia independiente de Shift+A ("arco" → arc_3pt_tool en 1160 × 610 con BS_QA_UI_SCALE=1.5), confirmada como bug del ui_searchbox nativo de Blender 5.2 al recortarse sobre el cursor (afecta también al Shift+A nativo de Blender), más desbordamiento vertical de VIEW3D_MT_sketch_add y duplicados de Recientes. Se añadió blender_addon/add_menu.py (menú modal temático de Blender en 2 columnas con búsqueda ES/EN sin tildes, sin duplicados y foco inmune al cursor estático, activado por SKETCH_OT_choose_drawing(interactive=True)) y se compactó VIEW3D_MT_sketch_add a 2 columnas conservando exactas 98 clases, 28 herramientas, etiquetas, orden y atajos, sin tocar viewport_overlay.py, materials.py, tools_toolbar.py ni rust_core/. Reproduce con python tests/run_viewport_qa.py --add-menu (y --draw). También se completaron las 4 variantes J6/R de tests/viewport_sections.py (default, --reverse-names, --unique, --cad-only) con Sketch-Engine 0.5.16 (0b3c2bf6...) y --mouse.

Conserva las mejoras de K12 (precisión de Scale por dimensión, measure_world_spans, pullback lineal linear_local, política híbrida en grupos cerrados con cizalla y etiquetas explícitas), Escala sin unidad, Scale 0, espejo (-1), pivote central, el filtro de Rectángulo (B) de K11 (6 px por defecto, Ctrl temporal, Shift cuadrado), Ctrl copia, Alt instancia, Bevel con rueda, materiales PBR, edición de geometría oculta y Texto nativo de Blender. No reutilices un sketch_core.pyd de otra versión.

L1 ya está hecha. Mantén las 28 etiquetas cortas, mapas privados, Enter y Enter numérico, el filtro de primitivas limitado al grupo y los atajos documentados en README. Probar con python tests/run_viewport_qa.py --workspace y --mouse.

L2 quedó implementada. Conserva la dirección común del Offset de contornos, los bordes HARD y las divisiones SOFT de Bevel, los campos Tab y Shift+Tab y la oclusión de vértices con Alt+Z. Mantén los recorridos --mouse y --vertices.

Continúa con L3 en v1.10.16. Guarda guías y planos de corte en el grupo abierto. Mejora su selección y borrado con Supr, X y Borrador. Durante la colocación de cortes admite X/Y/Z y flechas. Crea las cotas negras y visibles como SketchMeasure bajo su grupo en el Outliner. Antes de elegir la representación, verifica transformaciones anidadas, instancias, persistencia y deshacer. Consulta agents/next_steps.md.

Después siguen L4 (Círculo 2 puntos sin Polygon, Rectángulo con `Ctrl` desde centro, `Select` Spray/Lasso, `Alt` instancia en Mirror), L5 (conversión `Blender ↔ BlendSketch` y desactivación limpia irreversible sin wireframe/reversión) y L6 (`Rotate` SketchUp corregido + `G`/`G+G`, `R`/`R+R` Trackball, `S` estilo Blender + punto base `B` con referencia en 3 puntos). Los pendientes anteriores (QA manual teclado latinoamericano, repetición de `tests/phase3_integration.py` con el ZIP `37f2f359...` y Blender 4.2) quedan conservados para después de Fase L.

Usa Blender 5.2 en perfiles temporales, en la segunda pantalla cuando sea posible. No instales en el perfil habitual. Mantén Sketch-Engine separado y no inspecciones ni modifiques Sketch-Engine-Dev-Modificado. No publiques en GitHub sin petición.

Ejecuta build.ps1, tests/check*_offline.py y las pruebas de viewport aplicables. Entrega en dist el instalador validado y el proyecto completo con fuentes, pruebas, documentación e instalador, excluyendo target, cachés y perfiles. Actualiza README.md, agents/agents.md, agents/progress.md, agents/next_steps.md y este prompt. Separa resultados comprobados, límites y trabajo pendiente. Indica al usuario qué puede probar directamente en Blender.
```
