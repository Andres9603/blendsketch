# Prompt de continuidad de BlendSketch · v1.10.19

```text
Continúa en español desde Andres9603/blendsketch, rama codex/v1.10.19-l6. Verifica el manifiesto y lee agents/agents.md, el comienzo de agents/progress.md, agents/next_steps.md y las secciones 8 y 9 de agents/render_engine_spec.md. Respeta el trabajo existente, las ramas anteriores y main. Para la siguiente versión usa una rama separada.

L3, L4, L5 y L6 están en revisión. El último instalador verificado fue v1.10.15. L3 se reconstruyó en GitHub desde L2. Si aparece la copia de Windows, compara las diferencias y conserva los cambios útiles. L4 requiere stroke_targets. L5 incorpora import_blender_mesh y discard_context. L6 requiere slide_rails, slide_edges, apply_slide y el argumento basis en rotación. Compila el núcleo desde estas fuentes sin reutilizar otro sketch_core.pyd. Ejecuta las pruebas Rust, tests/test_blender_v11016.py, tests/test_blender_v11017.py, tests/test_blender_v11018.py y tests/test_blender_v11019.py sin --stub, las regresiones históricas y la QA de viewport indicada en next_steps.md. Corrige los fallos y valida el ZIP antes de dar por terminada la versión. Las pruebas en Blender 4.3.2 con sustituto del núcleo no cubren esa integración.

Conserva Shift+A con búsqueda, Texto nativo, materiales PBR, Scale 0, las mejoras de escala de K12, los atajos de L1, Offset múltiple, Bevel con rueda y Tab/Shift+Tab, vértices ocluidos con Alt+Z y guías, cortes y SketchMeasure por grupo. En B, Ctrl alterna el centro y Alt después del primer punto suspende los imanes. Alt+clic inicial mantiene el rectángulo rotado. Conserva el círculo de dos puntos y Np en Circle. Comprueba Caja, Spray y Lazo. En Move y Mirror, Ctrl copia y Alt vincula. L cambia los ejes en Mirror.

L5 ya está implementada en las fuentes. Solo en escenas desechables, comprueba que Convert to Blender Object y la desactivación explícita retiran el grafo del objeto y la malla sin perder la geometría completa bajo cortes. Verifica en Blender 5.2 que recargar o cerrar no convierte. Prueba Convert to BlendSketch con aristas duras y suaves, materiales y subgrupos. El .blend guardado tras Edit Mode debe conservar los cambios al reactivar. Las pruebas de 4.3.2 usaron un sustituto del núcleo.

Las fuentes de L6 están en revisión. Prioriza compilar, probar y corregir L3–L6 antes de abrir otra fase. Revisa el anclaje y bloqueo de Rotate, G/G+G, R/R+R, S y punto base B con referencias de tres puntos según next_steps.md. Conserva Move de dos puntos y sus matrices de copias. Mantén los pendientes de teclado latinoamericano, Fase 3 con el paquete 37f2f359... y Blender 4.2.

Usa un perfil temporal de Blender 5.2, en segundo plano o en la segunda pantalla cuando sea posible. Mantén Sketch-Engine separado y no inspecciones ni cambies Sketch-Engine-Dev-Modificado. Actualiza la documentación de agents con las pruebas reales y los pendientes.
```
