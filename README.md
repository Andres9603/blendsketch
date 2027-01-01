# BlendSketch — SketchMode CAD Engine (Rust + Blender 4.2+ / 5.x)

Motor de modelado topológico no-manifold estilo SketchUp integrado como extensión nativa para Blender, con núcleo geométrico en **Rust (`f64` + PyO3 `abi3-py311`)** y puente de alto rendimiento con `foreach_set` hacia **Blender**.

## v1.10.19 · L6 · Transformaciones rápidas (fuentes en revisión)

Dentro de un grupo, selecciona la geometría y usa estos atajos. Confirma con clic o Enter. Esc cancela.

| Atajo | Uso |
|---|---|
| G | Mueve en el plano de la vista sin imanes automáticos. Pulsa X, Y o Z para un eje o Shift con la letra para excluirlo. Con B elige el punto base y después el destino con imanes. |
| G G | Desliza vértices o aristas por aristas vecinas. Mueve el ratón hacia el lado deseado y escribe, por ejemplo, `0.5` para llegar a la mitad de cada recorrido. |
| R | Rota alrededor de la selección. Pulsa R otra vez para activar Trackball y mueve el ratón horizontal y verticalmente. X, Y o Z vuelven a un eje. |
| Shift+R | Activa Rotate. Marca el centro, la dirección inicial y la final. X/→, Y/← y Z/↑ fijan el eje antes o después de marcar el centro. |
| S | Escala con respecto al pivote. Sigue disponible el aplanado con 0 y la entrada de medidas. |
| R B o S B | Haz clic en el origen y después en el extremo de referencia. Marca el destino con un tercer clic o escribe el valor y pulsa Enter. |

Con **S B**, `2` duplica la distancia y `3cm` fija la distancia final entre los puntos en tres centímetros. Con **R B**, `90` indica un cuarto de vuelta en el sentido elegido. **M** mantiene Move de dos puntos con Ctrl para copia, Alt para instancia de grupo y series `*5` o `/5`.

El deslizamiento necesita recorridos visibles para todos los vértices afectados. No se aplica a caras ni a grupos cerrados. En cruces complejos revisa la línea amarilla antes de confirmar. Es una implementación CAD propia. Aún falta probar la integración con Rust y la interacción real en Blender 5.2. Consulta [el registro de pruebas](agents/progress.md).

## v1.10.18 · L5 · Conversión de mallas (fuentes en revisión)

**Guarda una copia del archivo antes de desactivar BlendSketch.** Al desmarcarlo en Preferencias, los grupos CAD locales editables del archivo abierto, incluidas otras escenas, pasan a mallas nativas. La conversión descarta el grafo CAD, las guías, cotas y cortes propios. Reactivar la extensión no recupera esos datos. El complemento no guarda archivos automáticamente. Recargar los scripts conserva el modelo CAD.

En modo Objeto, selecciona una o varias mallas y abre el menú contextual o **N → BlendSketch**.

- **Convert to BlendSketch** usa la malla base, sin aplicar modificadores. Conserva las transformaciones, los polígonos planos, las aristas sueltas y las ranuras de material. Triangula caras alabeadas. Suaviza la arista común de dos caras suaves salvo que esté marcada como dura. Para editar, selecciona el grupo y pulsa Enter.
- **Convert to Blender Object** incluye los subgrupos del grupo seleccionado. Recupera el modelo sin recortes antes de retirar los datos CAD. Reúne los triángulos de caras simples y conserva la triangulación de caras perforadas. Edita el resultado en Edit Mode. Para volver a CAD tendrás que crear un grafo nuevo.
- Las instancias seleccionadas que compartían malla siguen compartiéndola entre ellas. Las que quedaron fuera de la selección conservan la original.

**Alcance.** Las capas UV se mantienen en la conversión inicial. Una reconstrucción de la malla por edición o corte CAD genera UV planas y puede reemplazar atributos por vértice. Usa una copia sin claves de forma para importar. Los datos externos de solo lectura y las sobrescrituras de biblioteca quedan fuera de la desactivación automática. Las mallas degeneradas pueden requerir limpieza previa.

Esta candidata requiere recompilar `sketch_core`. No hay instalador validado de L5. Consulta [las pruebas y sus límites](agents/progress.md).

## v1.10.17 · L4 · Dibujo, selección y simetría (fuentes en revisión)

- En **Shift+A** busca `diámetro` y marca los dos extremos del círculo. Puedes escribir `24s`, confirmar con Enter y luego escribir `40cm` para el diámetro. F9 permite cambiarlo manteniendo el primer punto. Para polígonos usa `6p` en Círculo.
- En **Rectángulo (B)** pulsa **Ctrl** para alternar entre esquina y centro. Las medidas indican el ancho y el alto totales. Tras el primer clic, mantén **Alt** para suspender los imanes. Alt en el primer clic sigue iniciando el rectángulo rotado.
- En **Select** elige Caja, Circle / Spray o Lazo. Arrastra y suelta para confirmar, usa la rueda para cambiar el radio y Esc para cancelar. Empieza con Shift para añadir o Ctrl para restar. Lazo comprueba el punto medio de cada arista y Spray alcanza cualquier tramo visible. Las caras se evalúan por el promedio de su contorno y los grupos por el centro de su caja.
- En **Mirror (Shift+M)** pulsa **Alt** para crear una instancia vinculada de un grupo cerrado, **Ctrl** para una copia independiente o **L** para alternar entre ejes locales y globales.

La selección requiere recompilar el núcleo con `stroke_targets`. Aún falta validar la integración con Rust y empaquetar el instalador. Consulta [el registro de pruebas](agents/progress.md).

## v1.10.16 · L3 · Guías, cortes y cotas (fuentes en revisión)

- Las guías existentes de Tape y Protractor pertenecen al grafo del grupo. Select permite marcarlas y Supr/X eliminarlas; Clear Guides se limita al nivel activo. Las referencias de selección se verifican antes de borrar.
- El marco de Section Plane puede seleccionarse o borrarse; X/Y/Z y las flechas →/←/↑ fijan sus ejes. Los cortes nuevos conservan la orientación al colocarlos dentro de un grupo transformado.
- Las cotas se dibujan negras y tienen representantes derivados `SketchMeasure` en el Outliner. La geometría sigue almacenada en SKM8, no en los empties.
- Fuentes reconstruidas sobre L2 después de perder la conexión con la copia Windows. No confundir con el ZIP de la implementación local anterior. Ver [estado de pruebas](agents/progress.md) antes de instalar.

## v1.10.15 · L2 · Offset múltiple, Bevel y vértices

- **Offset con F.** Selecciona varias caras coplanares o contornos cerrados. Pon el cursor dentro de uno para contraerlos todos o fuera del conjunto para expandirlos. Una medida negativa invierte el sentido de la selección. Si la distancia elimina un contorno completo, reduce la medida. Así se evita aplicar el cambio a una parte de la selección.
- **Bevel.** Haz clic en una arista, escribe `2cm`, pulsa `Tab` y escribe `6`. Pulsa `Shift+Tab` y escribe `3cm` para corregir el tamaño manteniendo los seis segmentos. Confirma con Enter o clic. Esc cancela. El campo activo se indica entre corchetes. Admite de 1 a 64 segmentos con teclado, rueda o sufijo `s`. Los dos bordes exteriores quedan marcados y los interiores quedan suavizados.
- **Tab → Activar vértices.** Los puntos oscuros y la selección naranja respetan las caras que tienen delante en sólido. Activa Rayos X con `Alt+Z` para ver y seleccionar a través de ellas. La selección global sigue incluyendo toda la geometría del grupo dentro del corte.

## v1.10.14 · L1 · Barra CAD y teclado

Selecciona un grupo en la vista 3D y pulsa **Enter** o **Enter numérico** para editarlo. Repite con un hijo seleccionado para entrar otro nivel. **Esc** retrocede un nivel. El doble clic sigue disponible. Al escribir medidas, Enter confirma la operación en curso.

Las 28 herramientas de la barra T aparecen sin el prefijo «Sketch». Durante la edición de un grupo se ocultan las herramientas nativas para añadir cubos, conos, cilindros y esferas UV e ico. Al salir vuelven a aparecer.

| Tecla en el grupo | Herramienta |
| --- | --- |
| Alt+X | Borrador |
| E | Push/Pull clásico |
| Alt+E | Menú de los cuatro modos de Push/Pull |
| F | Offset |
| Shift+M | Mirror (Flip 3D) |
| Shift+R | Rotar con transportador |
| Alt+S | Sígueme |
| Shift+Alt+S | Plano de corte |
| Shift+Alt+X | Ejes locales |

**R** conserva la rotación rápida y **Alt+C** abre Clean Up. Si personalizaste una combinación, revisa **N → BlendSketch → Atajos**. Los atajos guardados tienen prioridad sobre los nuevos valores predeterminados.

## v1.10.13 · Menú `Shift+A` en 2 columnas y validación J6/R

- **Menú `Shift+A` temático de Blender (`blender_addon/add_menu.py`).** Dentro de un grupo abierto, `Shift+A` abre un menú emergente compacto en 2 columnas (`Dibujo` + `Construcción` a la izquierda; `Recientes` + `Curvas` a la derecha) adaptado al tema y a la escala de interfaz de Blender (`system.ui_scale`), sin desbordarse en ventanas compactas (`1160 × 610` a escala `1.5`, efectiva `1.875`).
- **Búsqueda inmediata inmune al hover estático.** Al empezar a escribir se filtran las 13 herramientas únicas (sin tildes, español/inglés, sin duplicados de `Recientes`) con prioridad determinista (`arco` → `Arco · Arc (2 puntos)` en fila 0, seguido de `Arco por centro` y `Arco de 3 puntos`). El cursor inmóvil ya no roba el foco al recortarse la ventana en Blender 5.2; solo un desplazamiento real del ratón o las flechas cambian la fila activa. `Enter` confirma, `Retroceso` corrige y `Esc` / clic derecho / clic fuera cancelan. Al salir del grupo CAD, `Shift+A` vuelve al menú `Add` nativo de Blender.
- **Menú nativo `VIEW3D_MT_sketch_add` compacto.** En el menú superior `Add` y el panel `N → BlendSketch`, `VIEW3D_MT_sketch_add` se dibuja ahora en 2 columnas equilibradas para evitar recortes verticales en escalas altas, conservando intactas las 98 clases, 28 herramientas, etiquetas, orden y atajos.
- **Validación J6/R completada.** Comprobadas las 4 variantes de `tests/viewport_sections.py` (`default`, `--reverse-names`, `--unique` y `--cad-only`) en Workbench y Sketch-Engine `0.5.16` (compilación Fase R), además de `--mouse` (`Shift+N` y Bisel con rueda/`6s`/`2cm`). Ver [sección 8 de render_engine_spec.md](agents/render_engine_spec.md#8-fase-r).
- Para repetir la comprobación interactiva de `Shift+A`, ejecuta `python tests/run_viewport_qa.py --add-menu` (y `--draw`).

## v1.10.12 · Escala por dimensión

**Escala rápida (`S`)** y **Jaula de escala (`Shift+S`)** miden la extensión real de los vértices afectados a lo largo de la dirección activa y respetan los ejes personalizados (`Alt+X`) y jerarquías con rotación y escala no uniforme.

| Caso en `S` / `Shift+S` | Resultado |
| --- | --- |
| Ejes personalizados (`Shift+Alt+X`) o dirección oblicua (`↓`) | Escala exacta en espacio mundo mediante pullback lineal `L_loc = A⁻¹ M_w A` en Rust; las dimensiones perpendiculares permanecen sin cambios. |
| Caras oblicuas, círculos girados y padres con hijos girados | La referencia mide la extensión real de los vértices afectados en lugar de proyectar la caja local (`AABB`). Si la extensión es cero (p. ej. normal de un triángulo), avisa con `Sin extensión en este eje`. |
| Grupo cerrado girado con escala no uniforme | Si la base local no tiene cizalla, escala por matriz. Si tiene cizalla y es hoja única (`users == 1` sin hijos), hornea la deformación exacta en Rust (compatible con F9, Undo/Redo y Esc). Si es instancia compartida o tiene hijos, bloquea con aviso y sugiere escala uniforme, entrar al grupo o **Hacer único**. |
| Etiqueta junto al cursor y cabecera | Al escribir una longitud con unidad muestra `Medida X`, `Mayor XY (X)`, `Mayor (X)`, `Medida eje`, `Lado X`, `Diag. XY` o `Diag. 3D`. Sin unidad mantiene `Escala` (`0` aplana, `-1` espeja y factores adimensionales siguen directos). |

Para repetir la comprobación interactiva (incluida la vista doble 3D con paneles `T` y `N` independientes), ejecuta `python tests/run_viewport_qa.py --scale-precision`.

## v1.10.11 · Rectángulo sobre una cara

Con **B** y **On Face** activo, apunta al interior de una cara CAD. La primera esquina toma la cara más cercana y la opuesta se mueve sobre ese plano. Los vértices de detrás, las prolongaciones y las alineaciones memorizadas al pasar el ratón dejan de arrastrar el rectángulo. Las esquinas y guías del mismo plano siguen disponibles.

| Control en Rectángulo | Resultado |
| --- | --- |
| Rectángulo (px) en el encabezado | Radio propio entre 0 y 20 px. El valor inicial de 6 px admite puntos medios a 4,8 px y aristas a 3 px. Para otras herramientas se conserva el radio general. |
| Ctrl | Alterna esquina y centro. |
| Mantener Alt tras el primer clic | Suspende los imanes y la ayuda de cuadrado sin perder el plano. Suelta Alt para recuperarlos. |
| Radio 0 | Deja libre el trazado incluso sin mantener Alt. |
| Mantener Shift | Fuerza un cuadrado. La ayuda automática mueve la esquina como máximo 2 px. |
| X, Y o Z | Cambia el plano. Repite el eje para regresar a la cara inicial si está disponible. |
| Escribir `2,150cm` y Enter | Confirma un rectángulo de 2 m por 1,5 m. Las medidas escritas prevalecen. |

Para tomar como referencia una cara nativa de Blender, fija su plano con **Shift+W**. En esta versión el rectángulo normal solo acepta imanes en el plano, incluso al fijarlo manualmente. Rectángulo rotado (Alt+clic) conserva su comportamiento de tres puntos. Para repetir la prueba ejecuta `python tests/run_viewport_qa.py --rectangle-snap`.

## v1.10.10 · Menús, cursor y medidas

- Dentro del grupo, **Shift+A** resalta la herramienta de dibujo activa, **Tab** marca Bisel cuando está activo y **Alt+E** señala el modo de Push/Pull elegido. En edición de vértices, pulsa **V** y escribe el nombre de una acción para buscarla.
- Los avisos de medidas acompañan también al modo **Clásico**. En Rectángulo, prueba `2.5;1c` y completa la unidad con `m`. En Rectángulo girado, una base, un ancho o un ángulo incompletos dejan una indicación en el encabezado. Usa Retroceso para corregir o Esc para cancelar.
- El icono del cursor y los avisos se ajustan al tamaño de la interfaz y al espacio que dejan los paneles T y N. Al salir del último grupo se recupera la herramienta de Blender. El cambio de herramienta limpia la insignia de copia.
- Para repetir la comprobación usa `python tests/run_viewport_qa.py --interaction`. La variable de entorno `BS_QA_UI_SCALE` ajusta la escala de Blender en un perfil temporal. La escala final también depende de Windows.

## v1.10.9 · Medidas de dibujo y edición

| Herramienta | Ejemplo de uso |
| --- | --- |
| Arco de dos puntos | Marca la dirección, escribe `2` y confirma. Elige el lado y escribe `98cm` para la flecha. La medida exacta tiene prioridad sobre el ajuste a semicírculo. |
| Arco por centro | Escribe `50cm` para el radio, `24s` para los segmentos y `-90` para el barrido. Confirma cada entrada. |
| Arco de tres puntos | Tras fijar el punto intermedio, apunta al extremo y escribe el radio. El mínimo es media cuerda. El punto intermedio orienta el arco y puede quedar fuera de la curva al editar el radio. |
| Rectángulo girado | Define la base y escribe `50cm,-30` para el ancho y la inclinación. En plano fijo escribe solo el ancho. |
| Cinta y transportador | Escribe `50cm` para una guía o `1:12` para una pendiente. Tras medir entre dos puntos, confirma con Enter el cambio proporcional del grupo. Clic o Esc sale del paso de reescalado. |
| Escala rápida | `S` → `X` → `150cm` fija la dimensión en X. Sin eje se toma el lado mayor de la caja de referencia. Sin unidad se interpreta como factor. `0` sigue aplanando. |
| Jaula y bisel | En la jaula usa Ctrl para el pivote central. En Bevel, `6s` aplica seis segmentos y `2cm` fija el radio. |

Si el indicador avisa de una medida incorrecta, corrígela con Retroceso. Para reproducir las pruebas de interacción ejecuta `python tests/run_viewport_qa.py --tools-precision`. La verificación con Sketch-Engine se documenta en [la sección 9](agents/render_engine_spec.md#9-integración-de-fase-3).

## v1.10.8 · Precisión interactiva en transformaciones y modelado

**Move**, **Push/Pull** (clásico, Normales, Individual y Vectorial), **Offset** y **Rotate** comparten la misma validación numérica y la misma confirmación por **clic**, **arrastre y soltar** o **Enter**. La previsualización refleja exactamente la geometría que se confirmará, respetando unidades (`m`, `cm`, `mm`, `'`, `"`), signos, pendientes (`1:12`, `25%`), bloqueos de ejes, planos de trabajo y el reajuste con **F9**.

| Herramienta | Entrada | Resultado |
| --- | --- | --- |
| Move (`G` / `M`) | `50cm`, `-50cm`, `X`, `*5`, `/5` | Vista previa exacta sobre la dirección del ratón o el eje bloqueado; `50cm` seguido de `X` bloquea el eje rojo sin interferir con `5x`; `Ctrl` copia independiente y `Alt` instancia vinculada |
| Push/Pull (`E` / `Alt+E`) | `50cm`, `-20cm`, `Tab`, `Alt`, `X/Y/Z` | Vista previa y confirmación comparten conversión local/mundial y respetan escala/rotación del grupo; `Alt+Z` no altera *Espesor uniforme*; en modo Vectorial `X/Y/Z` funciona incluso tras escribir una distancia |
| Offset (`F`) | `20cm`, `-20cm` | Calcula el desfase en metros mundiales también en grupos escalados; conserva huecos en caras y avisa en rojo cuando una distancia es imposible sin modificar el grafo; el doble clic de repetición solo actúa con la entrada vacía |
| Rotate (`Shift+R` / `R`) | `45`, `-90`, `180`, `1:12`, `*3`, `/3` | Transportador, vista previa cian de grupos copiados (reutilizando lotes GPU) y confirmación coinciden; admite `:`/`%`/`°` y series sufijas (`3x`, `3*`) |

Si una entrada está incompleta o fuera de dominio (por ejemplo `50c`, `20c`, `1:`, `0` o `*0`), el indicador junto al cursor pasa a rojo y conserva el texto para corregirlo con **Retroceso**, impidiendo confirmar una operación distinta de la mostrada. Al iniciar **Move** sin mover el ratón ni bloquear un eje, la entrada numérica exige marcar la dirección para evitar desplazamientos accidentales por redondeo subpíxel.

## v1.10.7 · Vista previa con medidas exactas

Marca el primer punto y mueve el ratón para elegir la dirección. Al escribir, verás el contorno con la medida indicada. Mueve el ratón para cambiar la orientación o el cuadrante y confirma con **clic** o **Enter**.

| Herramienta | Entrada | Resultado |
| --- | --- | --- |
| Línea | `50cm` | Segmento de medio metro |
| Rectángulo | `2` | Cuadrado de 2 m de lado |
| Rectángulo | `2,150cm` | Ancho de 2 m y alto de 1,5 m |
| Rectángulo | `2,5;1,2` | Ancho de 2,5 m y alto de 1,2 m |
| Círculo o polígono | `8p` y Enter, luego `50cm` y Enter | Octágono de 50 cm de radio |

En Rectángulo, la coma sola separa los lados. Usa punto y coma entre lados para escribir decimales con coma o escribe `2.5,1.2`. En Círculo, elige de 3 a 256 lados con `p` para polígonos o `s` para segmentos suaves. La primera confirmación aplica la cantidad y la segunda crea la figura.

Si el valor está incompleto o fuera de rango, el indicador junto al cursor cambia a rojo. Pulsa **Retroceso** y corrige la entrada. El dibujo queda pendiente hasta que la medida sea válida.

## v1.10.6 · Medidas junto al cursor

El indicador azul sigue al ratón durante la operación. Al escribir, cambia a amarillo y muestra la entrada tal como la tecleaste. El color distingue las dos formas de entrada. La herramienta valida la medida al confirmar con **Enter**. Usa **Retroceso** para corregir un carácter.

En **N → BlendSketch → BlendSketch CAD → Visibilidad al Editar Grupo → Medidas** puedes elegir entre **Junto al cursor** (por defecto), **Al escribir** y **Clásico**. El último mantiene la entrada anterior junto al punto de ajuste o en la esquina. Puedes ocultar el icono de la herramienta independientemente de las medidas.

| Herramienta | Ejemplo |
| --- | --- |
| Rectángulo | Marca la primera esquina, indica la dirección y escribe `2,150cm` para dibujar 2 × 1,5 m. La coma separa los lados. Usa punto para los decimales de cada lado. |
| Línea o Push/Pull | Indica la dirección y escribe `50cm`. |
| Círculo | Escribe `24s`, confirma y luego introduce el radio. |
| Move en modo copia | Coloca la primera copia, escribe `*5` o `/4` y confirma. |
| Escala | Elige el eje y escribe `0` para aplanar. |

El indicador también muestra el ancho y la inclinación del rectángulo rotado, las etapas de arco con cuerda o centro, el bisel y sus segmentos, el desfase, las cotas, el transportador, la cinta métrica, las divisiones, la rotación y la jaula de escala. En vistas estrechas, se acorta la etiqueta y se conserva el final de la entrada. El valor completo sigue en la herramienta.

## v1.10.5 · Materiales y selección de vértices

En la vista 3D abre **N → BlendSketch → Materiales (Paint Bucket)**. En **En el modelo** puedes buscar por nombre, cambiar de página con las flechas e incluir materiales sin usar. En **Biblioteca** puedes elegir un preset o crear un material desde un color o una imagen. Con **K** pintas y con **Alt** tomas una muestra.

Para una pared de ladrillo, elige `Ladrillo_Color.png` con la detección PBR activa. El complemento busca en la misma carpeta nombres como `Ladrillo_Roughness.png`, `Ladrillo_Metallic.png`, `Ladrillo_Normal.png` o `Ladrillo_Height.png`. Si encuentra normal y altura, usa el mapa de normales. Las imágenes de color y de datos usan espacios de color independientes.

- Ajusta el tinte, la opacidad, el ancho y el alto. El candado conserva la proporción actual. Las dimensiones en metros presuponen una unidad UV por metro. En materiales de Blender con otras coordenadas, el tamaño depende de su mapeado.
- Al cambiar o quitar la textura, BlendSketch retira los mapas PBR del paquete anterior. Conserva los enlaces independientes de rugosidad, metal y normales de Blender. Si un mapa del nuevo paquete es ilegible, la importación se cancela.
- Editar el material afecta a todos sus usuarios. Para crear una variante, duplícalo primero y pinta con la copia. El editor rápido admite materiales Principled BSDF. Para grafos complejos, utiliza el editor de sombreado de Blender.
- Dentro del grupo, activa **Tab → Vértices** y pulsa **V** para seleccionar puntos sobre geometría pintada.

## v1.10.4 · Selección avanzada de vértices

Dentro de un grupo, usa **Tab → Activar vértices**, elige los puntos y pulsa **V**. También puedes abrir la selección desde Tab, el panel N o el contador de vértices en la cabecera. Los atajos se pueden cambiar en preferencias.

| Qué necesitas | Acción |
| --- | --- |
| Añadir una fila de puntos vecinos | **Ampliar un paso** o **Ctrl + más del teclado numérico**. |
| Retirar la fila exterior | **Reducir un paso** o **Ctrl + menos del teclado numérico**. Quita los puntos con algún vecino sin seleccionar y los puntos aislados. Un componente completo permanece seleccionado. |
| Seleccionar una pieza entera | Marca un punto y elige **Seleccionar conectados**. Puedes partir de varias piezas a la vez. |
| Marcar una ruta sobre la malla | Elige exactamente dos extremos y usa **Camino más corto**. La distancia tiene en cuenta la escala del grupo. |
| Editar una planta entera | Selecciona un punto y usa **Misma altura**. Se incluyen todas las piezas del grupo en esa cota Z global. |
| Editar una cubierta inclinada | Fija el plano con **Shift + W**, activa vértices y elige **Sobre el plano de trabajo**. No necesitas seleccionar un punto antes. |

La altura y el plano admiten una desviación de 0,1 mm. Los cortes limitan los puntos disponibles. Para recorrer aristas ocultas por el usuario o suavizadas, activa **Geometría oculta** y luego **Vértices**. Las aristas internas marcadas como ocultas quedan excluidas de los recorridos. Si no existe camino entre dos puntos, se mantiene la selección anterior. Usa **Ctrl + Z** para deshacer.

## v1.10.3 · Plano de trabajo e inferencias

Para dibujar sobre una cubierta inclinada, entra en el grupo de destino, pulsa **Shift + W** y apunta a una cara plana visible. Revisa la cuadrícula, gira los ejes con **R** si lo necesitas y haz clic. Activa **B** y escribe `2,1` después de marcar la primera esquina para obtener un rectángulo de 2 × 1 m sobre la pendiente. Puedes seguir con **C** o **L** fuera de la cubierta y mantener la inclinación.

También puedes abrir **Tab → Plano de trabajo** o usar el panel N de BlendSketch. Estos controles se usan mientras eliges el plano.

| Control | Acción |
| --- | --- |
| F | Tomar la cara de una malla visible de Blender o BlendSketch. El origen corresponde al punto señalado y el eje rojo sigue una de las aristas más largas. |
| T | Marcar tres puntos. El primero fija el origen, el segundo indica la dirección X y el tercero señala el lado positivo de Y. Se rechazan los puntos alineados. |
| X, Y, Z | Colocar respectivamente el plano YZ, XZ o XY de los ejes del grupo a la altura de la referencia señalada. |
| R | Girar los dos ejes del plano 90° sin cambiar la inclinación. |
| Clic o Enter | Aceptar la referencia actual. |
| Esc o clic derecho | Cancelar y mantener el plano anterior. |
| Retroceso | Liberar el plano. También puedes usar **Liberar** en el panel N. |

El plano queda fijo entre trazos de línea, rectángulo, rectángulo rotado, mano alzada, círculo, polígono y arcos. La cuadrícula sirve como referencia visual y se adapta al zoom. En Línea, X e Y corresponden a los ejes rojo y verde del plano. Z permite volver al trazo libre sobre ese plano. Para dibujar fuera de él, termina el trazo, pulsa **Shift + W** y después **Retroceso**.

Los imanes CAD pueden proyectar puntos de otros grupos visibles y mostrar la referencia original. La proyección de un vértice distante no cierra por sí sola una cadena. Si miras el plano de canto, orbita para ver la superficie. Las caras nativas permiten definir el plano y sus vértices no se añaden al índice de imanes CAD.

La referencia es temporal y sigue al grupo de destino. Puedes ocultar la cara usada para definirla. Si esa cara se mueve después, vuelve a fijar el plano. Al cambiar de grupo o abrir otro archivo se libera la referencia. Las transformaciones, los ejes guardados y los planos de corte mantienen su comportamiento.

## v1.10.2 · Limpiar geometría / Clean Up

Entra al grupo de BlendSketch con doble clic y pulsa **Alt + C** o **Tab → Clean Up**. También encontrarás la herramienta en el panel N y el menú contextual. Si seleccionaste geometría, el informe se limita a esa selección. Con la selección vacía se analiza el grupo abierto, sin recorrer subgrupos. Las correcciones empiezan desactivadas.

| Tecla | Qué revisa y qué cambia al confirmar |
| --- | --- |
| S | Alterna selección y grupo. Al cambiar el alcance debes volver a elegir las correcciones. |
| D | Marca en violeta duplicados de aristas o caras y líneas sueltas casi coincidentes. Conserva una copia. Comprueba la distancia antes de aplicarlo en detalles finos. |
| F | Retira caras degeneradas sin área útil o con vértices repetidos. Se marcan en rojo. |
| M | Retira por separado caras válidas de hasta 1 mm², en naranja. Conserva sus bordes. |
| G | Añade las conexiones verdes entre extremos libres que tienen un único vecino mutuo. Los círculos naranjas señalan extremos sin conexión segura. |
| I | Autoriza editar todas las instancias que comparten la malla. Aparece al editar un componente vinculado. |

Escribe la distancia en milímetros, por ejemplo `0,5`. Se admiten punto o coma y valores entre 0,001 y 100 mm. La distancia inicial de 1 mm controla D y G. Se mide en coordenadas mundiales del grupo activo. La opción M usa un área fija independiente. **Enter** aplica las categorías elegidas en un solo paso. **Esc** o clic derecho cancelan. **Ctrl + Z** revierte el conjunto.

Para limpiar un plano importado, empieza por una selección pequeña y revisa los candidatos. En D, dos líneas sueltas deben ser paralelas, tener ambos extremos dentro de la tolerancia y medir al menos diez veces esa distancia. Si son trazos intencionales, reduce la tolerancia o exclúyelos de la selección. Se conservan las demás aristas sueltas. Las caras con material, huecos o bordes de curva se protegen frente a F y M.

G evita cruces y conserva las caras existentes. Si un conjunto de cierres cambia una superficie, queda bloqueado y puedes acotar la selección. Los contornos cerrados quedan sin rellenar. Para crear la superficie selecciona sus bordes y pulsa **Alt + F**. Un corte de sección limita los indicadores visibles, aunque las correcciones incluyen la geometría del alcance completo. En vistas densas se limita la cantidad de marcadores puntuales y el informe mantiene el conteo completo.

## v1.10.1 · Crear caras / Make Face

Entra en un grupo de BlendSketch y selecciona todas las aristas visibles del contorno. Pulsa **Alt + F** o **Tab → Crear caras · Make Face**. También está en el panel N y en el menú contextual de aristas. Puedes cambiar el atajo en las preferencias de BlendSketch.

1. Revisa la vista previa. El azul indica caras nuevas, el naranja marca huecos interiores protegidos y el rojo señala aristas sin resolver. Los círculos rojos marcan extremos abiertos. Si el contorno está cerrado pero fuera de plano, revisa las alturas y los cruces.
2. **C** permite probar el cierre de separaciones de hasta 1 mm. Escribe el límite en milímetros, por ejemplo `0,5` o `2`, con un máximo de 100. Los cierres propuestos aparecen en verde. Cada cierre agrega una arista entre los dos extremos de una misma cadena aislada. Se descartan los cruces, las ramificaciones y los cierres que no produzcan una cara válida.
3. **H** permite rellenar también los contornos interiores seleccionados. Para conservar las perforaciones de una fachada, deja la opción desactivada y revisa que la abertura esté marcada en naranja. Los tramos conectados al borde exterior pueden formar regiones independientes.
4. Confirma con **Enter** o clic izquierdo. **Esc** y clic derecho cancelan. Las caras nuevas quedan seleccionadas. **Ctrl + Z** revierte toda la operación, incluidos los cierres.

Prueba rápida. Dibuja un rectángulo, elimina solo la cara, selecciona sus cuatro aristas y pulsa Alt + F. Al confirmar se recupera la cara sin duplicar las aristas. Las caras existentes se omiten. Un corte de sección recorta la vista previa y las caras se crean completas. Las instancias que comparten la malla reciben el mismo cambio.

## v1.10.0 · Añadir geometría

Entra en un grupo con doble clic y pulsa **Shift + A**. Escribe para buscar en español o inglés, elige con las flechas y confirma con Enter. También puedes abrir **Añadir geometría** en el panel N de BlendSketch. Las tres elecciones más recientes se muestran arriba durante la sesión. Esc cierra el menú sin dibujar. El primer clic en la vista define el inicio del trazo.

- **Dibujo** incluye Línea, Plano / Rectángulo, Rectángulo rotado y Mano alzada. Para el plano, marca dos esquinas sobre la superficie o el plano de trabajo. En Mano alzada mantén pulsado el botón mientras dibujas.
- **Curvas** incluye Círculo, Círculo de dos puntos y los arcos de dos puntos, tres puntos o centro. Para un polígono usa Círculo. Escribe por ejemplo `8p` y Enter para elegir ocho, luego indica el radio. La cantidad de lados se guarda por separado de los segmentos del círculo.
- **Construcción** incluye Guía, Transportador, Cota y Plano de corte.

Para cortar, busca **Corte de sección**. La barra T agrupa las variantes en los iconos de Línea, Rectángulo, Círculo y Arco. Los atajos L, B, C y A mantienen el modo clásico. El atajo del menú se puede reasignar en Atajos. Fuera de la edición CAD, Shift + A abre el menú habitual de Blender. Para incluir texto usa el objeto Texto de Blender. Se mantienen las anotaciones con guía y la geometría de rótulos anteriores.

## v1.9.9 · Edición rápida y aplanado

Dentro de un grupo de BlendSketch, pulsa **Tab** para abrir el menú radial. Durante Push/Pull, Tab conserva el cambio de modo. El atajo de edición rápida es configurable. Los dos interruptores también están en el panel N de BlendSketch.

| Opción | Uso |
| --- | --- |
| Activar vértices | Selecciona con clic o caja. Activa Alt+Z para incluir puntos detrás de las caras. La selección aparece en naranja. |
| Activar geometría oculta | Muestra las aristas ocultas y suavizadas con trazos discontinuos. Puedes seleccionar aristas y facetas individuales. Usa el borrador con Ctrl + Shift para volver visible una arista de forma permanente. |
| Bisel / Bevel | Mueve el ratón a los lados para cambiar el ancho y gira la rueda para cambiar los segmentos. |
| Recalcular normales | Corrige la orientación desde el mismo menú. |

En vértices, Shift alterna, Ctrl suma y Ctrl + Shift resta. Usa G para mover, R para rotar y S para escalar. Supr elimina los puntos y sus aristas incidentes. Al activar geometría oculta vuelves a la selección de aristas y caras. Puedes activar después los vértices para ver ambas cosas. Los cortes de sección limitan los puntos visibles y seleccionables.

Para nivelar una selección, pulsa **S → 0 → Enter**. La coordenada Z local de todos los puntos pasa a la altura del pivote. Usa **S → X, Y o Z → 0 → Enter** para elegir el eje. La jaula también admite cero. El centro de una cara aplana sobre el lado opuesto y Ctrl cambia el pivote al centro. Cuando coinciden dos caras pintadas queda un solo material. Si se perdería toda la geometría al reducirla a un punto, la operación se cancela.

En un grupo cerrado individual, el aplanado se aplica a la malla para conservar una matriz de objeto invertible. Si contiene objetos hijos, entra al grupo y selecciona la geometría. Si comparte malla, **Hacer único** permite modificar solo esa copia. Las ediciones dentro de una instancia se comparten.

Se compiló en Windows x64 sin ejecutar Blender. Falta comprobar el menú, la apariencia de los puntos, los atajos físicos, Deshacer y F9 en el visor.

## v1.9.8 · Cortes de instancias y comprobaciones sin Blender

Una malla vinculada comparte un único corte visible. Por ejemplo, si A corta a 0,65 m y B a 1,40 m, entra en B para ver 1,40 m en ambas instancias. Entra en A para volver al corte de 0,65 m. El panel N de BlendSketch indica el origen del corte cuando las instancias piden planos diferentes.

- Al editar, tiene prioridad la instancia abierta, incluso si carece de planos. Después se priorizan sus descendientes, la cantidad de semiespacios distintos y la ecuación de los planos. Renombrar los objetos conserva el resultado.
- Para ver las dos alturas simultáneamente, **Hacer único** separa la geometría. Las siguientes ediciones de esa copia dejan de propagarse. La extensión conserva el vínculo hasta que tú lo cambies.
- Las aristas CAD, la selección, los perfiles, las líneas punteadas y la atenuación usan el recorte de la malla visible. Las aristas sueltas se recortan incluso cuando no forman caras. Exportar el DXF de una sección conserva los planos propios del objeto.

El paquete se generó sin ejecutar Blender. Pasaron 67 pruebas de Rust y los controles externos de Python. Falta validar la instalación y la interfaz, incluidas las vistas en Workbench y Sketch-Engine.

## v1.9.7 · Bisel interactivo y normales

Dentro de un grupo, activa Bevel en la barra T junto a Offset. Haz clic sobre una arista recta compartida por dos caras. También puedes preseleccionar varias aristas independientes antes del clic.

- Mueve el ratón hacia la derecha para aumentar el ancho o radio y hacia la izquierda para disminuirlo. Mantén Shift para ajustar con precisión.
- Gira la rueda para cambiar entre 1 y 64 segmentos. Un segmento produce un chaflán. Varios generan un redondeo.
- Escribe 6s para seis segmentos o una medida como 2cm. Mientras haya una medida escrita, tendrá prioridad sobre el ratón. Usa Retroceso para borrarla.
- Clic o Enter confirma, Esc o clic derecho cancela. F9 permite reajustar. Los extremos y laterales compartidos entre biseles siguen sin admitirse.

Shift+N recalcula las normales de los componentes que toca la selección o de todo el grupo abierto si no hay selección. Está también en el menú contextual y en el panel N. En sólidos cerrados orienta hacia fuera. En superficies abiertas toma una cara como referencia y omite las uniones ambiguas. Pintura conserva K y queda después de Ejes.

Esta compilación se preparó sin abrir Blender. Se comprobó el núcleo y se simularon los controles por separado. Quedan pendientes las pruebas de instalación e interfaz en Blender.

## v1.9.6 · Copiar o vincular con Move

Abre un grupo y selecciona uno o varios subgrupos cerrados del mismo nivel. Pulsa **G** o elige **M** y marca el punto de partida. Durante el desplazamiento, toca y suelta el modificador. Si lo repites, vuelves a mover. Puedes pasar de un modo al otro directamente.

| Acción | Resultado |
| --- | --- |
| Ctrl o C | Copia independiente en cian con el signo +. Cada copia se puede editar por separado. |
| Alt | Instancia en violeta con la letra L. Comparte la geometría y conserva su propia posición. |
| Alt+D | Inicia Move directamente en modo instancia con los grupos seleccionados. |
| Ctrl+L → Link Object Data | Sustituye los datos de malla de los destinos por los del grupo activo. Selecciona la fuente al final. |
| Alt+Shift+D | Cotas 3D. El icono sigue disponible. Puedes personalizar los atajos en el panel N. |

**Diferencia al trabajar con hijos.** Al duplicar con Alt se replica la jerarquía y cada objeto conserva el vínculo con su malla de origen. Ctrl+L vincula únicamente las mallas de los grupos elegidos. Conserva los hijos, padres y transformaciones existentes. Revisa la selección antes de confirmar, porque se reemplaza la geometría propia de cada destino. Ctrl+Z deshace la operación. No se admiten grupos bloqueados, la mezcla de objetos nativos y CAD ni una selección simultánea de geometría suelta.

La vista previa sigue los imanes, ejes y medidas escritas. Para mallas de más de 100 000 aristas se dibuja la caja envolvente durante la colocación. Esc cancela antes de colocar. Para repetir, escribe `*5` o `/5` tras colocar y pulsa Enter. F9 permite reajustar el modo y la serie. Alt+Z y la navegación con Alt conservan su función. Para vincular una arista o una cara, agrúpala primero. Fuera del nivel de edición se mantienen los comandos nativos de Blender.

Si ya tenías una combinación personalizada, revisa el panel de atajos. Un atajo guardado tiene prioridad sobre un nuevo valor predeterminado. Para modelos con secciones distintas por instancia, la malla compartida mantiene un único recorte.

## Series y borrado

1. Selecciona una arista, una cara o un subgrupo. Pulsa M, marca el origen, pulsa Ctrl y señala el destino. También puedes iniciar con G y pulsar Ctrl. El signo + indica que estás copiando.
2. Tras colocar la primera copia, escribe `*5` y pulsa Enter. Si desplazaste 2 m, quedan el original y cinco copias situadas a 2, 4, 6, 8 y 10 m. Puedes escribir `3x` o `/5` y pulsar Enter para sustituir la serie. Con `/5` las copias quedan a 0,4, 0,8, 1,2, 1,6 y 2 m.
3. Enter sin texto termina la serie. También puedes pasar a otra herramienta o usar F9. Esc durante el desplazamiento cancela. Tras colocar la copia, Esc conserva la serie confirmada. Ctrl+Z deshace el conjunto.

Las copias con Ctrl de grupos y subgrupos de Mover y Rotar son independientes del original y entre sí. Se conservan los vínculos internos de un mismo árbol copiado y los materiales de Blender. Las aristas y caras siguen perteneciendo al grupo abierto. Si ese grupo ya tiene instancias, editar su geometría sigue actualizando esas instancias. Para obtener una instancia explícita puedes seguir usando el navegador de componentes.

En la vista 3D, Supr borra los grupos cerrados seleccionados junto con sus hijos. Si una rama contiene un bloqueo, un plano de sección o datos protegidos, se conserva y se avisa. X pide confirmación al borrar jerarquías desde la raíz. Explotar sigue disponible por separado.

La prueba `python tests/run_viewport_qa.py --copy` instala el ZIP en un perfil temporal y verifica el teclado principal, el numérico, los clics, las series y el borrado con historial.

## Fase I · v1.9.4 — Radio con unidades en Arco por Centro

Elige el centro, orienta el radio con el ratón, escribe `50cm` y pulsa Enter. Escribe `-90` y pulsa Enter para trazar un cuarto de vuelta en sentido negativo. Con P puedes cerrar el sector. F9 permite cambiar el radio, los segmentos, el barrido y el cierre.

El radio se interpreta en metros si omites la unidad. También admite cm, mm y fracciones de pulgada. Las versiones anteriores podían interpretar `50cm` como 50 m en esta herramienta. Si dibujaste arcos así, comprueba las dimensiones existentes. La corrección se aplica a los nuevos trazados.

En Push/Pull por normales, las casillas de F9 se llaman **Espesor uniforme** y **Conservar base** para que el texto quepa en el panel.

## Fase I · v1.9.3 — Escala en subgrupos girados

Al arrastrar un tirador de la jaula (Shift+S) y ajustar el factor con F9, el subgrupo conserva sus ejes locales y el punto de apoyo. Se corrigió un giro adicional que podía aparecer al recuperar la transformación del padre durante el reajuste.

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
- **Copiar** en Mover y Rotar permite cambiar la cantidad y la distribución. Con un desplazamiento de 6 m y tres copias, Multiplicar crea copias a 6, 12 y 18 m. Dividir las coloca a 2, 4 y 6 m. El original se conserva. En v1.9.1 las copias de subgrupos compartían las mallas. Esta regla cambió en v1.9.5.
- **Escalar (S)** permite cambiar factor, ejes, dirección personalizada y pivote. En la **jaula (Shift+S)** se conserva el tirador elegido y puedes ajustar el factor, escalar desde el centro o forzar escala uniforme.

Cada cambio parte del estado anterior a la operación. Ajustar el factor de 2 a 3 deja la selección al triple del tamaño original. Ctrl+Z deshace el conjunto. Si cambió la geometría de partida o el grupo ya no está en el mismo nivel, se cancela el reajuste.

## Fase I · v1.9.0

- **Historial de selección.** Con el deshacer global de Blender activo, Ctrl+Z y Ctrl+Shift+Z recuperan la selección CAD y el nivel de edición. Puedes deshacer una deselección o volver al grupo del que acabas de salir. Al abrir un archivo se inicia una sesión de edición nueva.
- **Ajustar última operación.** Tras confirmar Push/Pull o Equidistancia (Offset), abre el panel inferior izquierdo o pulsa F9 antes de realizar otra operación. Modifica la distancia. En Push/Pull por Normales también puedes cambiar Espesor uniforme (Offset Even) sobre las caras originales sin volver a seleccionarlas. Para ver el efecto prueba dos caras perpendiculares de un cubo.
- El ajuste recalcula desde la geometría previa. Pasar de 1 m a 2 m y luego a 3 m da una extrusión final de 3 m. Si el grupo o el estado de partida ya no coincide, la repetición se cancela. Esta versión cubre los cuatro modos de Push/Pull y Offset. Las transformaciones se incorporaron en v1.9.1.

## Fase I · v1.8.2

- **Nuevo Grupo** agrupa varios SketchGroups seleccionados del mismo nivel, una selección geométrica del grupo abierto, objetos nativos o una selección mixta. Sin selección, y con un solo SketchGroup cerrado seleccionado, crea un grupo vacío como antes. El contenedor conserva los objetos nativos, sus materiales, modificadores y transformaciones. Se mantiene la protección de la raíz. Los objetos nativos se editan con Blender y no se convierten a SKM8.
- **Flip 3D (Shift+M).** Ctrl alterna la copia y muestra el signo + incluso antes de pulsar un plano. Arrastra un plano y suelta para aplicar la simetría. Esc cancela.
- **Alt+E.** Menú radial con Clásico, Normales, Individual y Vectorial. E sigue activando Clásico.
- El estado del cursor y las previsualizaciones se limpian al cambiar de herramienta. Los atajos siguen limitados al grupo abierto.
- El portapapeles CAD puede copiar objetos nativos presentes en el grupo original; el corte de contenedores con objetos nativos se rechaza para conservar los originales. Los objetos nativos pueden copiarse mediante las funciones nativas de Blender.

## Fase H · v1.8.1

Los operadores se organizan por herramienta en `blender_addon/operators/`. Se conservan las importaciones desde `modal_tools.py`, los identificadores y los atajos. El panel de información reutiliza el cálculo de volumen mientras no cambie la geometría del grupo. La primera consulta de una geometría compleja puede seguir tardando.

El [contrato SKM8](agents/skm8.md) describe el orden de los campos, sus tipos y la migración de SKM5, SKM6 y SKM7. Las pruebas comparan la escritura actual con una muestra binaria producida por v1.8.0.

## Fase G · v1.8.0

Abre **N → BlendSketch** en el Viewport. Las páginas y los estilos están disponibles tanto dentro como fuera de un grupo. Para colocar etiquetas e intercambiar archivos, entra en un grupo con doble clic.

### Texto y etiquetas

- En la versión 1.10.0 se usa el texto nativo de Blender. Para añadirlo, sal del grupo y usa Shift + A → Texto.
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
│   └── sketch_mode_core-1.10.11.zip
├── rust_core/
│   ├── Cargo.toml
│   └── src/
│       ├── lib.rs               # SketchKernel (PyO3, contextos aislados, serialización SKM8, lectura SKM5–8)
│       ├── exchange.rs          # Geometría OBJ y DXF 2D
│       ├── lettering.rs         # Contornos tipográficos y relieve en Rust
│       ├── cad.rs               # Mediciones, edición de curvas, biseles y redondeos en f64
│       ├── booleans.rs          # Intersect Faces 3D, Solid Tools CSG (6 booleanas + volumen) y Soften angular
│       ├── topology.rs          # Grafo no-manifold f64, Guías constructivas y metadatos de curva/centro
│       ├── cleanup.rs           # Diagnóstico y limpieza opcional del grupo CAD
│       ├── make_face.rs         # Recuperación de caras y cierre de contornos seleccionados
│       ├── faces.rs             # Detección de ciclos coplanares 3D, poda Tarjan y huecos DCEL
│       ├── mesher.rs            # Triangulación con huecos, orientación exterior y aristas HIDDEN/SOFT
│       ├── inference.rs         # Índice espacial R-Tree, Guías, Intersecciones, Centro, Extensión y Hover Pins
│       ├── operations.rs        # Push/Pull XOR, Follow Me (Sígueme 3D/Revolución/XOR), Círculo, Rotar y Offset
│       └── selection.rs         # Selección Sketch (clic, caja ventana/cruce, triple clic, Supr y Ctrl+G)
└── blender_addon/
    ├── blender_manifest.toml    # Manifiesto oficial Blender Extensions (v1.10.11)
    ├── __init__.py              # Registro de las 22 herramientas en barra T, panel N, operadores y handlers
    ├── annotations.py           # Rótulos y etiquetas de dos clics
    ├── exchange.py              # Selectores de importación y exportación
    ├── pages.py                 # Páginas y visibilidad por tag
    ├── entity_info.py           # Inspector, VCB del bisel y edición individual de cotas
    ├── edit_history.py          # Datos originales de la operación y comprobaciones para F9
    ├── transform_history.py     # Reajuste de geometría y subgrupos vinculados con F9
    ├── hierarchy.py             # Organización 100% en SketchGroups, cambio automático de modo y foreach_set
    ├── shortcuts.py             # Atajos estilo SketchUp exclusivos dentro de Grupos + Panel N personalizable
    ├── add_menu.py              # Menú modal Shift+A en 2 columnas con búsqueda inmune al hover
    ├── modal_tools.py           # Compatibilidad con los nombres públicos anteriores
    ├── workplane.py             # Marco temporal, cuadrícula y selector de plano
    ├── operators/               # Operadores, entrada numérica e imanes
    ├── tools_toolbar.py         # WorkSpaceTools, Gizmo pre-clic y controles de Imán + Guías + Grupos
    └── viewport_overlay.py      # Overlay GPU (marcadores CAD, guías infinitas, transportador 3D y BBox)
```

## Comprobar sin abrir Blender

Ejecuta `python -X utf8 build_offline.py` desde la raíz en Windows x64. Usa Python 3.11 o posterior con las dependencias de Rust disponibles localmente. El script corre las pruebas de Rust, compila, ejecuta los controles externos, verifica los archivos del ZIP y conserva el manifiesto en la raíz. El instalador queda en dist. La validación oficial y las pruebas visuales se hacen en otra sesión con Blender.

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
python tests/run_viewport_qa.py --mouse
python tests/run_viewport_qa.py --copy
python tests/run_viewport_qa.py --linked
python tests/run_viewport_qa.py --draw
python tests/run_viewport_qa.py --add-menu
python tests/run_viewport_qa.py --scale-precision
python tests/run_viewport_qa.py --faces
python tests/run_viewport_qa.py --cleanup
python tests/run_viewport_qa.py --plane
python tests/run_viewport_qa.py --install-only
```

El recorrido `--linked` comprueba el cambio de modo, la vista previa, Alt+Z, F9, el menú Ctrl+L, el historial y la caja para mallas densas. Para registrar las capturas, define `BS_QA_CAPTURES` con una carpeta existente. Para probar Sketch-Engine, define `BS_QA_ENGINE` con la carpeta que contiene el módulo `sketch_engine` en Blender 5.2.

El script abre Blender 5.2 con un perfil temporal sin conexión, instala el ZIP en ese perfil y usa el bucle de eventos del Viewport para probar las herramientas. Se cierra al terminar. Si tu instalación está en otra ruta, define `BLENDER_EXE`. Se comprueban las teclas con y sin modificadores, el primer uso de pintura y cuentagotas, los iconos GPU, Tab y Esc en Multi-Push/Pull, la división de aristas, la creación de componentes y Alt+D fuera del grupo. También simula los atajos de selección y deshacer. Para comprobar F9, abre y cierra el panel y modifica las propiedades del último operador mediante la API de Blender. El proceso falla si detecta excepciones de Python o bloques sin liberar al salir.

La segunda orden prueba los controles del panel F9 mediante pulsaciones y clics simulados en la ventana de Blender. Prueba el círculo, el arrastre y cancelación de la jaula en un grupo girado, arcos y bisel vinculado. Las posiciones de los campos corresponden a Blender 5.2 con el perfil de fábrica. Si cambia el diseño del panel, comprueba las coordenadas en `tests/viewport_mouse_qa.py`.

Con `--workspace` se comprueban la barra CAD, Enter, el teclado numérico, los nuevos atajos, las medidas de un rectángulo y el retorno a Blender. Con `--install-only` el script instala el paquete y reinicia Blender en segundo plano con el mismo perfil temporal. Comprueba el registro del operador de escala y la carga del núcleo. Con `--mouse` se comprueban también las cuatro entradas de Alt+E, el pivote central con Ctrl, el polígono, el sector y la casilla de espesor sobre una instancia vinculada.

## Instalar en Blender 5.2

1. Abre **Blender 5.2** → `Edit` → `Preferences` → `Get Extensions` (o `Add-ons`).
2. Haz clic en la flecha superior derecha (`▾`) → **Install from Disk...**
3. Selecciona el ZIP de la extensión compilada. El último instalador comprobado es `dist\sketch_mode_core-1.10.15.zip` y aún no incluye L3, L4 ni L5.
4. Al crear cualquier elemento (o desde la pestaña lateral `N` → **BlendSketch** → *Nuevo Grupo Sketch*), se crea y abre automáticamente dentro de un **`SketchGroup`**, activando los atajos personalizables estilo SketchUp (`Espacio` Seleccionar, `M` Mover, `L` Línea, `B` Rectángulo, `P` Push/Pull, `F` Sígueme, `O` Offset, `X` Eliminar, `Esc` Salir) únicamente mientras estás dentro del grupo.

## Hoja de Ruta

- [x] **Fase 1:** Esqueleto Rust (`PyO3`) + Grafo con soldadura e intersección/corte 3D + Herramienta *Sketch Line* en Panel T + Header de Snaps + Persistencia `.blend` y `Undo/Redo`.
- [x] **Fase 2:** Detector automático de caras planas y huecos (*DCEL Minimal Cycles* + poda de ramas Tarjan + triangulación con huecos y diagonales `HIDDEN` + atributo `sketch_face_id`).
- [x] **Fase 3:** Motor de Snaps/Inferencias en Rust (`rstar` R-Tree, *Endpoint*, *Midpoint*, *On Edge*, *On Face*, *Perpendicular*) + Bloqueo de ejes (Flechas/`Shift`) + VCB numérico + Overlay GPU.
- [x] **Fase 4:** Herramientas *Push/Pull* inteligente (apertura automática de vanos pasantes y hornacinas), *Rectángulo* (planos X/Y/Z + cuadrado + `ancho,alto`), *Offset* equidistante y *Arco* de 2 puntos.
- [x] **Fase 5:** Jerarquía de Grupos/Componentes (`Alt + D` vinculado vs `Shift + D` independiente, doble clic / `Esc` para entrar y salir, caja punteada 3D + atenuación de escena y *Move/Copy Array* `*N` / `/N`).
