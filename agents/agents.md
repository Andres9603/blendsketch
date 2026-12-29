# BlendSketch — Guía de Proyecto y Reglas para Agentes (`agents.md`)

> **Proyecto:** **BlendSketch — SketchMode CAD Engine** (`id = "sketch_mode_core"`)  
> **Plataforma objetivo:** Blender **4.2+ / 5.x** (Windows x64)  
> **Objetivo final:** Lograr una experiencia de modelado arquitectónico/CAD **idéntica a SketchUp** dentro de Blender, potenciándola con las transformaciones rápidas y la comodidad de teclado de **Blender** (`G`, `R`, `S`, `Shift + X/Y/Z`, etc.).

---

## Estado de trabajo

La última versión probada es **v1.9.1**. I5, I6a e I6b están completos. Si el manifiesto aún indica v1.9.0, primero integra el código de la v1.9.1 siguiendo [la guía de continuación](next_steps.md#base-de-trabajo). No vuelvas a implementar las transformaciones. Revisa [el registro de pruebas](progress.md) antes de iniciar **I6c, F9 para curvas y biseles**.

Para I6c conserva el grupo, la geometría previa y los parámetros de construcción. Reutiliza la validación de `edit_history.py` y consulta `transform_history.py` de la v1.9.1 para las comprobaciones de matriz e instancias. Mantén el formato SKM8 y deja el RenderEngine fuera de esta fase.

- Al confirmar una selección o cambiar de grupo, usar save_edit_history. Blender conserva los objetos y la malla. La escena guarda el nivel de edición y los identificadores CAD, fuera de SKM8. Evitar guardar selecciones auxiliares de herramientas como pasos independientes.
- Para F9, conservar los datos originales con edit_history.py. Validar el grupo y el contenido del grafo antes de recalcular en Rust. Ejecutar la misma operación desde el modal y desde execute. Probar varios reajustes consecutivos con la misma revisión y datos distintos.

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
> Los atajos de BlendSketch **SOLO se activan cuando estás dentro de un `SketchGroup` abierto** (tras darle doble clic o crear un grupo nuevo). Al salir del grupo (`Esc` o doble clic fuera), Blender vuelve automáticamente a su modo y atajos estándar al 100%.  
> Todos los atajos son editables en vivo desde el botón **`Atajos`** en la barra superior del Viewport 3D (y en `N -> BlendSketch` o Preferencias del Add-on).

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
| **`Espacio`** | Seleccionar (*Sketch Select*) | Clic simple, doble clic (cara+borde o entrar a grupo), triple clic (todo lo conectado), caja Ventana/Cruce. |
| **`M`** | Mover 2 Puntos / Array | Igual que SketchUp: clic en vértice/arista/cara o punto base + destino, `Ctrl`/`C` para copiar, `*N` y `/N` para arrays. |
| **`Q`** | Rotar con Transportador | Transportador 3D en planos X/Y/Z o cara tocada, `Ctrl`/`C` copiar + array radial `*N`/`/N`. |
| **`Shift + S`** | Herramienta Escalar | Activa la herramienta Escalar en barra `T` (preparada para futuros Grips 3D de 27 puntos). |
| **`L`** | Línea (Lápiz) | Dibujo continuo con inferencias, ejes y VCB. |
| **`B`** | Rectángulo / Caja | Rectángulo orientado en planos X/Y/Z (bloqueable con `X/Y/Z` o flechas) y medida `ancho,alto`. |
| **`C`** | Círculo / Polígono | `Ns` para lados de círculo (suave) o `Np` para polígono (aristas duras). |
| **`A`** | Arco 2 Puntos | Con inferencia de tangencia y flecha exacta. |
| **`P`** | Empujar / Tirar (*Push/Pull Clásico*) | Extrusión inteligente con perforación XOR de vanos (submenú en barra `T` con 4 modos). |
| **`Alt + P`** | Menú radial Push/Pull | Clásico, Normales, Individual y Vectorial. |
| **`F`** | Sígueme (*Follow Me*) | Ruta preseleccionada + 1 clic en perfil, o arrastre interactivo (`Alt` perímetro de cara). |
| **`Shift + F`** | Herramienta Mirror / *Sketch Flip 3D* | Herramienta en barra `T` con 3 planos de color Rojo/Verde/Azul en vivo, flechas de eje, `Ctrl` Copia (`+`) y `Alt` Local/Global. |
| **`O`** | Equidistancia (*Offset*) | Opera sobre la selección activa o cara bajo el cursor, con limpieza automática de auto-intersecciones e islas. |
| **`Shift + T`** | Cinta Métrica / Guías | Mide distancias, crea líneas/puntos guía y redimensiona el Grupo al escribir medida real + `Enter`. |
| **`Alt + Q`** | Transportador de Guías (*Protractor*) | Crea líneas guía constructivas infinitas por ángulo (`30°`) o pendiente (`1:12`, `25%`). |
| **`Alt + X`** | Ejes Locales (*Sketch Axes*) | Reorienta en 3 clics los ejes Rojo/Verde/Azul del Grupo abierto (Origen → `+X` → `+Y`). |
| **`E`** | Borrador (*Eraser*) | Arrastrar sobre aristas/guías para borrar; `Ctrl` suavizar (`SOFT`), `Shift` ocultar (`USER_HIDDEN`), `Ctrl+Shift` mostrar/endurecer. |
| **`K`** | Bote de Pintura (*Paint Bucket*) | Pinta caras/superficies curvas (UV 1m×1m); `Alt` Cuentagotas, `Ctrl` conectadas, `Shift` reemplazar material similar. |
| **`Alt + S`** | Plano de Corte (*Section Plane*) | Corte arquitectónico no destructivo en vivo + extracción de planta 2D (*Create Group from Slice*). |
| **`Alt + D`** | Cotas 3D (*Sketch Dimensions*) | Acota distancias 3D en 3 clics con líneas de referencia y trazos a 45° persistentes en `SKM8`. |
| **`Alt + G`** | Crear Componente (*Make Component*) | Convierte la selección o grupo en Componente reutilizable cuyas instancias se actualizan juntas en vivo. |
| **`Shift + D`** | Dividir Arista (*Divide*) | Divide una arista en `N` segmentos iguales fijados con vista previa en vivo. |
| **`W` / `Clic Derecho`** | Menú Contextual Sketch | *Dividir*, *Reverse/Orient Faces*, *Soften/Hide/Unhide*, *Flip Along X/Y/Z*, *Subgrupos*. |

### C. Jerarquía de Grupos y Restricciones Modales (Comunes a Todas las Herramientas)
| Tecla | Acción |
| :--- | :--- |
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
1. **Leer primero** este archivo (`agents/agents.md`) y `agents/progress.md` para conocer el estado exacto y no romper invariantes (y `agents/render_engine_spec.md` al ajustar o depurar el motor de renderizado).
2. **Mantener la arquitectura:** lógica geométrica `f64` en `rust_core/`, interacción modal y render GPU en `blender_addon/`.
3. **Pruebas obligatorias antes de empaquetar:**
   - Tests unitarios Rust: `cargo test --offline --manifest-path rust_core/Cargo.toml --no-default-features`
   - Compilación Release: `cargo build --release --offline --manifest-path rust_core/Cargo.toml` y copiar `rust_core/target/release/sketch_core.dll` → `blender_addon/sketch_core.pyd`.
   - Validación en Blender 5.2 headless + `blender --command extension build --source-dir blender_addon --output-dir dist` y `extension validate blender_addon`.
   - `.\build.ps1` automatiza este flujo. Con `-Viewport` comprueba también el ZIP instalado en un perfil temporal.
4. **Actualizar siempre `agents/progress.md`:** marcar lo completado, registrar la nueva versión, y detallar cualquier ajuste de diseño o prioridad.
