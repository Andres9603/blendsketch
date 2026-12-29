# BlendSketch — Plan de Continuación (`next_steps.md`)

> **Entrega del 2026-12-29** · v1.9.2 (I6c). La base v1.9.1 está integrada en GitHub desde `c2de317`.
> Leer antes [agents.md](agents.md), [progress.md](progress.md) y [render_engine_spec.md](render_engine_spec.md).

## Estado de la fase I

I6c está implementado. El siguiente paso es **validar la interacción con el ratón y comprobar Blender 4.2** antes de pasar al diagnóstico de la fase R.

### Base de trabajo

1. Comprueba `version = "1.9.2"` en el manifiesto, `blender_addon/curve_history.py` y `tests/test_blender_v192.py`. Usa el binario compilado para esta versión. El anterior carece de `preview_radius_arc`.
2. En Windows ejecuta `.\build.ps1 -Viewport` con Blender 5.2 para repetir las 64 pruebas Rust, doce suites de Blender y la prueba del ZIP instalado. Para trabajar sin ventanas omite `-Viewport`. No publiques binarios ni cachés en Git.
3. Repite los casos de la sección 5 con el ratón. En Blender 4.2 verifica la instalación, el registro y la suite v192. Anota versión, operación, parámetros y resultado. La suite v192 ya pasó en Blender 4.4.3.
4. Mantén el diagnóstico de aristas nativas y Loop Cut separado del trabajo en el complemento. No modificar `sketch-engine`.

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

## 2. Riesgos pendientes

- Una sola malla vinculada no admite geometrías recortadas distintas por instancia. Si los ámbitos difieren, se prioriza la instancia con más planos aplicables. Verificar con el motor propio sin modificarlo.
- Blender 5.2 distinguió F y Shift+F en las pruebas de eventos del ZIP. Confirmar con el teclado físico y las preferencias del usuario, dado el resultado distinto de la primera sesión remota.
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
- [ ] Fase R aparte. Aristas nativas y Loop Cut en RenderEngine propio, diagnosticar sin modificarlo en esta fase.

## 4. Reglas que NO se deben romper
- Todo elemento nace dentro de un `SketchGroup`; nunca se explota el último grupo raíz.
- Geometría/topología `f64` en `rust_core/`; Python solo UI, modales, `foreach_set` y overlays GPU.
- Los atajos solo funcionan dentro de un grupo abierto.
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
4. Abrir F9 con el ratón sobre el Viewport y editar los controles del círculo. Probar radios de 1, 2 y 3 m y pasar de 12 a 24 y 16 segmentos. El test automático abre F9 con teclado simulado y cambia las propiedades por API. Hacer lo mismo con el polígono y revisar el sombreado.
5. En un arco con extremos separados 2 m, probar 0,9 m y luego 1,5 m de radio. Confirmar el rechazo del primero y comprobar los extremos y el lado del segundo. En tres puntos, el punto intermedio orienta el arco y puede quedar fuera al cambiar el radio. Revisar también el barrido y el cierre del sector por centro.
6. Cambiar de chaflán a redondeo en un prisma, deshacer y rehacer. Comprobar que sigue vinculado a su instancia. Revisar los tiradores de la jaula de escala en un subgrupo girado.

## 6. Continuación

Retomar desde [Base de trabajo](#base-de-trabajo). Mantener la QA manual de la sección 5 y cubrir cada fallo reproducible con una prueba. Consultar [skm8.md](skm8.md) antes de cambiar la persistencia.
