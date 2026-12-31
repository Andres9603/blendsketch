# Prompt de continuidad de BlendSketch · v1.10.17

```text
Continúa en español desde Andres9603/blendsketch, rama codex/v1.10.17-l4. Verifica el manifiesto y lee agents/agents.md, el comienzo de agents/progress.md, agents/next_steps.md y las secciones 8 y 9 de agents/render_engine_spec.md. Respeta el trabajo existente, las ramas anteriores y main. Para la siguiente versión usa una rama separada.

L3 y L4 están en revisión. El último instalador verificado fue v1.10.15. L3 se reconstruyó en GitHub desde L2. Si aparece la copia de Windows, compara las diferencias y conserva los cambios útiles. L4 requiere stroke_targets. Compila el núcleo desde estas fuentes sin reutilizar otro sketch_core.pyd. Ejecuta las pruebas Rust, tests/test_blender_v11016.py, tests/test_blender_v11017.py, las regresiones históricas y la QA de viewport indicada en next_steps.md. Corrige los fallos y valida el ZIP antes de dar por terminada la versión. Las pruebas en Blender 4.3.2 con sustituto del núcleo no cubren esa integración.

Conserva Shift+A con búsqueda, Texto nativo, materiales PBR, Scale 0, las mejoras de escala de K12, los atajos de L1, Offset múltiple, Bevel con rueda y Tab/Shift+Tab, vértices ocluidos con Alt+Z y guías, cortes y SketchMeasure por grupo. En B, Ctrl alterna el centro y Alt después del primer punto suspende los imanes. Alt+clic inicial mantiene el rectángulo rotado. Conserva el círculo de dos puntos y Np en Circle. Comprueba Caja, Spray y Lazo. En Move y Mirror, Ctrl copia y Alt vincula. L cambia los ejes en Mirror.

El siguiente desarrollo es L5 v1.10.18, conversión Blender ↔ BlendSketch y desactivación limpia. Prueba con escenas desechables la conservación de geometría, jerarquías y materiales, la edición nativa y la reactivación. Distingue la desactivación explícita de una recarga o cierre. Después sigue L6, transformaciones. Mantén los pendientes de teclado latinoamericano, Fase 3 con el paquete 37f2f359... y Blender 4.2.

Usa un perfil temporal de Blender 5.2, en segundo plano o en la segunda pantalla cuando sea posible. Mantén Sketch-Engine separado y no inspecciones ni cambies Sketch-Engine-Dev-Modificado. Actualiza la documentación de agents con las pruebas reales y los pendientes.
```
