# BlendSketch — Registro de Progreso y Hoja de Ruta (`progress.md`)

> **Versión actual empaquetada:** `v1.9.2` ([sketch_mode_core-1.9.2.zip](../dist/sketch_mode_core-1.9.2.zip))  
> **Estado de pruebas:** `64/64` tests unitarios en Rust (`cargo test`) + doce suites en segundo plano y prueba automática de Viewport en **Blender 5.2.0 LTS** + manifiesto oficial validado.  
> **Última actualización:** 2026-12-29

---

## 1. Historial de Lo Implementado (v0.1.0 → v1.9.2)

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

## 2. Hoja de ruta restante

Comprobar manualmente F9 y los tiradores de la jaula con el ratón. Probar en Blender 4.2. Ver [next_steps.md](next_steps.md).
