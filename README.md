# BlendSketch — SketchMode CAD Engine (Rust + Blender 4.2+ / 5.x)

Motor de modelado topológico no-manifold estilo SketchUp integrado como extensión nativa para Blender, con núcleo geométrico en **Rust (`f64` + PyO3 `abi3-py311`)** y puente de alto rendimiento con `foreach_set` hacia **Blender**.

## Fase I · v1.9.2 — Curvas y biseles con F9

Confirma el trazado y pulsa **F9** antes de comenzar la siguiente operación. Activa el deshacer global de Blender. Cada ajuste vuelve a la geometría de partida y Ctrl+Z deshace el resultado completo.

- **Círculos y polígonos**. Ajusta radio y segmentos. Se conservan el centro, el plano, la orientación y el tipo de aristas. Por ejemplo, al pasar de 1 a 2 y luego a 3 m queda una sola figura de 3 m de radio.
- **Arcos de dos y tres puntos**. Se mantienen los extremos y el lado elegido. El radio mínimo es la mitad de la distancia entre los extremos. Al cambiarlo, el arco de tres puntos puede dejar de pasar por el punto intermedio, que sirve de guía para elegir la trayectoria.
- **Arco desde el centro**. Cambia el radio, los segmentos o el ángulo de barrido. Puedes cerrar el sector hasta el centro.
- **Bisel y redondeo**. Ajusta el tamaño y los segmentos sobre las aristas originales. Usa un segmento para un chaflán y varios para redondear. Se mantienen las restricciones geométricas del bisel.

Si el grupo, la malla o la geometría de origen han cambiado, vuelve a iniciar la herramienta desde la selección correcta.

## Fase I · v1.9.1 — Reajustar transformaciones con F9

Dentro del grupo, confirma la herramienta y pulsa **F9** antes de iniciar otra operación. Si estás creando una serie, termina también el paso de copias con Enter. Mantén activo el deshacer global de Blender.

- **Mover (G o M)** permite editar el desplazamiento X, Y y Z en coordenadas mundiales. Al mover un vértice aislado bajo el cursor se conserva la restricción de movimiento sin copia.
- **Rotar (R o Q)** permite editar el ángulo, el eje y el pivote mundial. Para girar en planta usa el eje (0, 0, 1).
- **Copiar** en Mover y Rotar permite cambiar la cantidad y la distribución. Con un desplazamiento de 6 m y tres copias, Multiplicar crea copias a 6, 12 y 18 m. Dividir las coloca a 2, 4 y 6 m. El original se conserva. Las copias de subgrupos comparten las mallas.
- **Escalar (S)** permite cambiar factor, ejes, dirección personalizada y pivote. En la **jaula (Shift+S)** se conserva el tirador elegido y puedes ajustar el factor, escalar desde el centro o forzar escala uniforme.

Cada cambio parte del estado anterior a la operación. Ajustar el factor de 2 a 3 deja la selección al triple del tamaño original. Ctrl+Z deshace el conjunto. Si cambió la geometría de partida o el grupo ya no está en el mismo nivel, se cancela el reajuste.

## Fase I · v1.9.0

- **Historial de selección.** Con el deshacer global de Blender activo, Ctrl+Z y Ctrl+Shift+Z recuperan la selección CAD y el nivel de edición. Puedes deshacer una deselección o volver al grupo del que acabas de salir. Al abrir un archivo se inicia una sesión de edición nueva.
- **Ajustar última operación.** Tras confirmar Push/Pull o Equidistancia (Offset), abre el panel inferior izquierdo o pulsa F9 antes de realizar otra operación. Modifica la distancia. En Push/Pull por Normales también puedes cambiar Espesor uniforme (Offset Even) sobre las caras originales sin volver a seleccionarlas. Para ver el efecto prueba dos caras perpendiculares de un cubo.
- El ajuste recalcula desde la geometría previa. Pasar de 1 m a 2 m y luego a 3 m da una extrusión final de 3 m. Si el grupo o el estado de partida ya no coincide, la repetición se cancela. Esta versión cubre los cuatro modos de Push/Pull y Offset. Las transformaciones se incorporaron en v1.9.1.

## Fase I · v1.8.2

- **Nuevo Grupo** agrupa varios SketchGroups seleccionados del mismo nivel, una selección geométrica del grupo abierto, objetos nativos o una selección mixta. Sin selección, y con un solo SketchGroup cerrado seleccionado, crea un grupo vacío como antes. El contenedor conserva los objetos nativos, sus materiales, modificadores y transformaciones. Se mantiene la protección de la raíz. Los objetos nativos se editan con Blender y no se convierten a SKM8.
- **Flip 3D (Shift+F).** Ctrl alterna la copia y muestra el signo + incluso antes de pulsar un plano. Arrastra un plano y suelta para aplicar la simetría. Esc cancela.
- **Alt+P.** Menú radial con Clásico, Normales, Individual y Vectorial. P sigue activando Clásico.
- El estado del cursor y las previsualizaciones se limpian al cambiar de herramienta. Los atajos siguen limitados al grupo abierto.
- El portapapeles CAD puede copiar objetos nativos presentes en el grupo original; el corte de contenedores con objetos nativos se rechaza para conservar los originales. Los objetos nativos pueden copiarse mediante las funciones nativas de Blender.

## Fase H · v1.8.1

Los operadores se organizan por herramienta en `blender_addon/operators/`. Se conservan las importaciones desde `modal_tools.py`, los identificadores y los atajos. El panel de información reutiliza el cálculo de volumen mientras no cambie la geometría del grupo. La primera consulta de una geometría compleja puede seguir tardando.

El [contrato SKM8](agents/skm8.md) describe el orden de los campos, sus tipos y la migración de SKM5, SKM6 y SKM7. Las pruebas comparan la escritura actual con una muestra binaria producida por v1.8.0.

## Fase G · v1.8.0

Abre **N → BlendSketch** en el Viewport. Las páginas y los estilos están disponibles tanto dentro como fuera de un grupo. Para crear texto, colocar etiquetas e intercambiar archivos, entra en un grupo con doble clic.

### Texto y etiquetas

- Sitúa el cursor 3D y elige **Texto 3D**. Ajusta texto, negrita, altura, relieve y plano local XY, XZ o YZ. El resultado es un subgrupo de geometría CAD editable. La altura mide los contornos visibles en metros locales. Con relieve cero se crean caras planas. La fuente se obtiene de Windows (Arial). Se admiten textos de hasta 64 caracteres y 2500 puntos de contorno. Usa varias piezas para rótulos largos.
- Para una etiqueta, escribe el texto y pulsa **Colocar**. Haz clic en el punto de referencia y luego en el extremo de la guía. Esc cancela. Usa el lápiz para cambiar el texto o ambos puntos y la X para borrarla. Las etiquetas se guardan en la malla y se comparten con sus instancias. Se dibujan solo en el Viewport.

### Páginas y visibilidad

- **Asignar tag** aplica una etiqueta de visibilidad a los grupos seleccionados. Un nombre vacío quita la etiqueta. El ojo alterna la visibilidad de los objetos con ese tag en la capa de vista. Etiqueta también los subgrupos que quieras alternar conjuntamente.
- **Guardar vista** conserva el encuadre, cámara activa, transformaciones locales de cámara y planos, visibilidad de grupos, cortes y estilo. Pulsa el nombre para recuperar la página, la flecha circular para actualizarla o la X para eliminarla. Desactiva Aislar para guardar. Sal del grupo si una página debe ocultarlo.
- Recuperar una página mueve la cámara registrada y cambia su óptica. Usa una cámara independiente para presentaciones cuando trabajes con cámaras animadas. La página guarda la visibilidad de los objetos existentes. Los planos creados después se desactivan al volver.
- **Aristas**, **Perfiles** y **Rayos X** controlan el dibujo GPU. Los perfiles resaltan siluetas y bordes abiertos. Rayos X muestra aristas ocluidas en azul sin cambiar el material ni el motor. Requiere un búfer de profundidad válido.

### OBJ y DXF

**Importar** crea un subgrupo en coordenadas mundiales. Los botones de exportación procesan la geometría propia del grupo abierto. Entra en el subgrupo que quieras exportar. Los archivos de entrada admiten hasta 16 MiB.

- **OBJ** intercambia geometría en metros, con Z vertical. Admite vértices, caras poligonales planas y líneas, incluidos índices relativos. Las caras con huecos se triangulan al exportar. Se exporta el grupo completo sin recorte visual. Los materiales MTL, las UV, las normales externas y la jerarquía quedan fuera del intercambio. El importador admite hasta 10 000 vértices y 60 000 referencias.
- **DXF** exporta en metros la sección 2D de un único plano activo o un grupo plano. Invertir el corte conserva las coordenadas de la planta. Se importan hasta 10 000 entidades LINE en XY de DXF ASCII. Se reconocen milímetros, centímetros, metros, pulgadas y pies. Sin unidad declarada se asumen metros. Para importar polilíneas o arcos, conviértelos previamente a segmentos LINE.

## Fase F · v1.7.0

Abre un grupo con doble clic y entra en **N → BlendSketch → Entity Info**.

- **Medidas.** Selecciona aristas o caras para consultar longitud, área total en m² y materiales. Los grupos sólidos simples muestran el volumen en m³. Las medidas incluyen la escala del objeto. El inspector mide la geometría completa aunque haya un corte de visualización.
- **Curvas.** En una arista libre puedes editar la longitud. En círculos y arcos libres puedes modificar longitud, radio o segmentos. El arco se mide por su recorrido circular y un polígono por la suma de sus lados. Los vértices compartidos, los huecos y la escala que deforma una circunferencia en elipse limitan la edición.
- **Bisel / Redondeo.** Selecciona una arista recta de un prisma entre dos caras, con tres aristas por extremo y tapas perpendiculares. Escribe `20mm` y pulsa Enter para un chaflán, o escribe `6s`, luego `20mm` y Enter para un radio de 20 mm con seis segmentos. Se admiten de 1 a 64 segmentos. Esc cancela. La selección múltiple requiere biseles independientes sin laterales compartidos.
- **Normales.** Activa el interruptor azul/gris. El azul indica el frente y el gris, el dorso. Orientar caras calcula el exterior del componente cerrado que contiene la cara de referencia. En superficies abiertas respeta el sentido de esa cara.
- **Cotas.** Selecciona una fila, usa el lápiz para cambiar la separación local, el texto, la unidad y los decimales o pulsa la X para borrar esa cota. El marcador `<>` inserta el valor medido, por ejemplo `Altura <>`. Los estilos se guardan en la malla y se comparten entre instancias vinculadas en el archivo `.blend`. El blob SKM8 conserva los puntos y el desplazamiento.

## Estructura del Proyecto

```text
blendSketch/
├── build.ps1                    # Compila Rust (release), corre tests y genera el .zip
├── dist/
│   └── sketch_mode_core-1.9.2.zip
├── rust_core/
│   ├── Cargo.toml
│   └── src/
│       ├── lib.rs               # SketchKernel (PyO3, contextos aislados, serialización SKM8, lectura SKM5–8)
│       ├── exchange.rs          # Geometría OBJ y DXF 2D
│       ├── lettering.rs         # Contornos tipográficos y relieve en Rust
│       ├── cad.rs               # Mediciones, edición de curvas, biseles y redondeos en f64
│       ├── booleans.rs          # Intersect Faces 3D, Solid Tools CSG (6 booleanas + volumen) y Soften angular
│       ├── topology.rs          # Grafo no-manifold f64, Guías constructivas y metadatos de curva/centro
│       ├── faces.rs             # Detección de ciclos coplanares 3D, poda Tarjan y huecos DCEL
│       ├── mesher.rs            # Triangulación con huecos, orientación exterior y aristas HIDDEN/SOFT
│       ├── inference.rs         # Índice espacial R-Tree, Guías, Intersecciones, Centro, Extensión y Hover Pins
│       ├── operations.rs        # Push/Pull XOR, Follow Me (Sígueme 3D/Revolución/XOR), Círculo, Rotar y Offset
│       └── selection.rs         # Selección Sketch (clic, caja ventana/cruce, triple clic, Supr y Ctrl+G)
└── blender_addon/
    ├── blender_manifest.toml    # Manifiesto oficial Blender Extensions (v1.9.2)
    ├── __init__.py              # Registro de las 22 herramientas en barra T, panel N, operadores y handlers
    ├── annotations.py           # Rótulos y etiquetas de dos clics
    ├── exchange.py              # Selectores de importación y exportación
    ├── pages.py                 # Páginas y visibilidad por tag
    ├── entity_info.py           # Inspector, VCB del bisel y edición individual de cotas
    ├── edit_history.py          # Datos originales de la operación y comprobaciones para F9
    ├── transform_history.py     # Reajuste de geometría y subgrupos vinculados con F9
    ├── hierarchy.py             # Organización 100% en SketchGroups, cambio automático de modo y foreach_set
    ├── shortcuts.py             # Atajos estilo SketchUp exclusivos dentro de Grupos + Panel N personalizable
    ├── modal_tools.py           # Compatibilidad con los nombres públicos anteriores
    ├── operators/               # Operadores, entrada numérica e imanes
    ├── tools_toolbar.py         # WorkSpaceTools, Gizmo pre-clic y controles de Imán + Guías + Grupos
    └── viewport_overlay.py      # Overlay GPU (marcadores CAD, guías infinitas, transportador 3D y BBox)
```

## Compilar y verificar en Windows

Ejecuta una de estas opciones desde la raíz en PowerShell. Se requiere Rust con las dependencias de Cargo ya descargadas, las herramientas de compilación y Blender 5.2. Si Blender está en otra ruta, usa `-BlenderExe` o define `BLENDER_EXE`.

```powershell
.\build.ps1
# Para incluir también las pruebas con interfaz y Python 3.11 o superior
.\build.ps1 -Viewport
```

El script lee la versión del manifiesto, ejecuta los tests de Rust sin conexión, compila en Release y copia la DLL a `sketch_core.pyd`. Descubre todas las suites `tests/test_blender_*.py` y ejecuta cada una en un proceso de Blender con configuración de fábrica. Un fallo de estas pruebas interrumpe el proceso antes del empaquetado. Por último valida los fuentes y el ZIP y compara sus archivos Python, binario y manifiesto por SHA-256.

La muestra `tests/fixtures/v150.skm7` procede del binario v1.5.0. Contiene un rectángulo de 4 × 3 m con la arista 1 dividida en dos, una curva, una guía lineal, un punto guía y una cara invertida. La suite v161 mide 25 movimientos de un plano local en 50 grupos y prueba pintura vinculada, Undo/Redo y persistencia. Consulta la sección 5 de [next_steps.md](agents/next_steps.md) para la QA visual.

### Prueba de Viewport con el ZIP instalado

Con Python 3.11 o posterior y el ZIP de esta versión ya generado, ejecuta desde la raíz:

```powershell
python tests/run_viewport_qa.py
```

El script abre Blender 5.2 con un perfil temporal sin conexión, instala el ZIP en ese perfil y usa el bucle de eventos del Viewport para probar las herramientas. Se cierra al terminar. Si tu instalación está en otra ruta, define `BLENDER_EXE`. Se comprueban las teclas con y sin modificadores, el primer uso de pintura y cuentagotas, los iconos GPU, Tab y Esc en Multi-Push/Pull, la división de aristas, la creación de componentes y Alt+D fuera del grupo. También simula los atajos de selección y deshacer. Para comprobar F9, abre y cierra el panel y modifica las propiedades del último operador mediante la API de Blender. El proceso falla si detecta excepciones de Python o bloques sin liberar al salir.

## Instalar en Blender 5.2

1. Abre **Blender 5.2** → `Edit` → `Preferences` → `Get Extensions` (o `Add-ons`).
2. Haz clic en la flecha superior derecha (`▾`) → **Install from Disk...**
3. Selecciona `dist\sketch_mode_core-1.9.2.zip`.
4. Al crear cualquier elemento (o desde la pestaña lateral `N` → **BlendSketch** → *Nuevo Grupo Sketch*), se crea y abre automáticamente dentro de un **`SketchGroup`**, activando los atajos personalizables estilo SketchUp (`Espacio` Seleccionar, `M` Mover, `L` Línea, `B` Rectángulo, `P` Push/Pull, `F` Sígueme, `O` Offset, `X` Eliminar, `Esc` Salir) únicamente mientras estás dentro del grupo.

## Hoja de Ruta

- [x] **Fase 1:** Esqueleto Rust (`PyO3`) + Grafo con soldadura e intersección/corte 3D + Herramienta *Sketch Line* en Panel T + Header de Snaps + Persistencia `.blend` y `Undo/Redo`.
- [x] **Fase 2:** Detector automático de caras planas y huecos (*DCEL Minimal Cycles* + poda de ramas Tarjan + triangulación con huecos y diagonales `HIDDEN` + atributo `sketch_face_id`).
- [x] **Fase 3:** Motor de Snaps/Inferencias en Rust (`rstar` R-Tree, *Endpoint*, *Midpoint*, *On Edge*, *On Face*, *Perpendicular*) + Bloqueo de ejes (Flechas/`Shift`) + VCB numérico + Overlay GPU.
- [x] **Fase 4:** Herramientas *Push/Pull* inteligente (apertura automática de vanos pasantes y hornacinas), *Rectángulo* (planos X/Y/Z + cuadrado + `ancho,alto`), *Offset* equidistante y *Arco* de 2 puntos.
- [x] **Fase 5:** Jerarquía de Grupos/Componentes (`Alt + D` vinculado vs `Shift + D` independiente, doble clic / `Esc` para entrar y salir, caja punteada 3D + atenuación de escena y *Move/Copy Array* `*N` / `/N`).
