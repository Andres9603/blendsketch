# Formato SKM8 de BlendSketch

SKM8 guarda un grafo local por malla. El mismo formato se usa para el portapapeles de geometría. El archivo de Blender guarda el contexto completo en `Mesh["sketch_blob"]` como Base64 y replica los metadatos en el objeto. Al abrir o restaurar se prefiere la copia de la malla. Las instancias vinculadas comparten esa copia.

## Codificación

El escritor es `SketchKernel::serialize_context` y el lector es `SketchKernel::decode_graph` en [lib.rs](../rust_core/src/lib.rs). Las estructuras se declaran en [topology.rs](../rust_core/src/topology.rs). Se usan Serde y las funciones libres `bincode::serialize` y `bincode::deserialize` de bincode 1.3.3. Es un formato posicional, sin nombres de campos ni relleno de alineación.

- Los enteros tienen ancho fijo y los bytes se ordenan de menor a mayor peso. Los números reales se codifican en IEEE 754 de 64 bits. Un `DVec3` contiene tres `f64` consecutivos en orden X, Y, Z. Las longitudes están en metros locales.
- Un `bool` ocupa un byte, 0 o 1. Una `Option<T>` empieza por un byte, 0 para ausencia y 1 seguido de T para presencia.
- Un vector o conjunto empieza por el número de elementos como `u64`. Un mapa comienza con el número de entradas como `u64`, seguido por los pares clave y valor. Los mapas y conjuntos se recorren en el orden de sus árboles BTree. Las tuplas y arreglos de longitud fija se escriben en orden sin prefijo de longitud.
- Los identificadores de vértice, arista y cara son `u64`. En las tablas, `Ciclo` significa `Vec<u64>`. Una firma canónica empieza en el vértice con menor ID y elige el menor de los dos recorridos en orden lexicográfico. Se calcula con `canonical_cycle_signature`.

## Cabecera y orden de campos

`SerializedPayload` empieza con `magic: [u8; 4]` y `version: u32`. Su tercer campo es `graph: TopologicalGraph`. Los primeros ocho bytes de SKM8 son `53 4B 4D 38 08 00 00 00` en hexadecimal.

La columna de posición indica el byte inicial desde cero **solo para [v180.skm8](../tests/fixtures/v180.skm8)**. Desde el segundo campo del grafo, la posición depende de la geometría.

| Orden | Campo del grafo | Tipo en Rust | Byte de la muestra |
|---|---|---|---:|
| 1 | vertices | `BTreeMap<u64, DVec3>` | 8 |
| 2 | edges | `BTreeMap<u64, Edge>` | 272 |
| 3 | faces | `BTreeMap<u64, Face>` | 664 |
| 4 | void_cycles | `BTreeSet<Ciclo>` | 824 |
| 5 | guide_lines | `Vec<GuideLine>` | 832 |
| 6 | guide_points | `Vec<GuidePoint>` | 888 |
| 7 | flipped_cycles | `BTreeSet<Ciclo>` | 945 |
| 8 | pinned_vertices | `BTreeSet<u64>` | 1001 |
| 9 | face_materials | `BTreeMap<Ciclo, u16>` | 1017 |
| 10 | dimensions | `Vec<Dimension3D>` | 1075 |
| 11 | edge_lookup | `BTreeMap<(u64, u64), u64>` | 1155 |
| 12 | next_vertex_id | `u64` | 1331 |
| 13 | next_edge_id | `u64` | 1339 |
| 14 | next_curve_id | `u64` | 1347 |

`edge_lookup` asocia el par de vértices ordenado de menor a mayor con el ID de la arista. Los contadores se conservan aunque existan huecos en la numeración. Un contador de curva a cero se inicializa al asignar la siguiente curva.

## Estructuras anidadas en orden binario

| Tipo | Campos de primero a último |
|---|---|
| Edge | `v1: u64`, `v2: u64`, `flags: i32`, `user_drawn: bool`, `adjacent_faces: Vec<u64>`, `is_smooth_curve: bool`, `curve_center: Option<DVec3>`, `curve_id: Option<u64>` |
| Face | `id: u64`, `normal: DVec3`, `plane_d: f64`, `basis_u: DVec3`, `basis_v: DVec3`, `outer_loop: Ciclo`, `holes: Vec<Ciclo>` |
| GuideLine | `origin: DVec3`, `dir: DVec3` |
| GuidePoint | `pos: DVec3`, `anchor: Option<DVec3>` |
| Dimension3D | `p1: DVec3`, `p2: DVec3`, `offset_vec: DVec3` |

Las banderas de arista son HARD = 0, SOFT = 1, HIDDEN = 2, PROFILE = 4 y USER_HIDDEN = 8. Las claves de materiales son firmas del contorno exterior. La ausencia de una clave equivale al slot 0. Las cotas guardan dos puntos y un desplazamiento vectorial.

## Compatibilidad y límites

- SKM7 conserva el mismo orden salvo que omite los campos 9 y 10. Su lector crea ambos vacíos y conserva vértices, aristas, caras, índices y contadores.
- SKM6 también omite `Edge.curve_id` y `next_curve_id`. SKM5 omite además `flipped_cycles` y `pinned_vertices`. Los dos lectores reconstruyen el grafo a partir de segmentos y pueden cambiar IDs. La escritura posterior usa SKM8.
- La cabecera SKM8 con versión distinta de 8 y los datos truncados se rechazan. La lectura binaria no comprueba todas las invariantes geométricas. Los blobs están destinados al almacenamiento interno.
- Quedan fuera del grafo la transformación del objeto, el contexto, la revisión, la selección y las cachés de inferencias, perfiles y volumen. Los materiales de Blender, los estilos de cotas, las etiquetas, los tags y las páginas tienen almacenamiento propio en el archivo `.blend`.
- Para cambiar tipos u orden, conservar un lector explícito del diseño anterior y versionar el formato. `serde(default)` por sí solo no permite insertar campos entre valores posicionales.

## Verificación reproducible

La muestra contiene 1355 bytes. Se creó con el binario v1.8.0 al importar [v150.skm7](../tests/fixtures/v150.skm7), pintar la cara 1 con el slot 3 y añadir una cota de (0, 0, 0) a (4, 0, 0) con desplazamiento `(0, -0.5, 0)`. Los últimos contadores son 8, 8 y 2. La prueba de Rust carga y vuelve a escribir la muestra tras consultar el volumen, calcular perfiles y cambiar la selección. Comprueba cada byte. La suite v181 también comprueba la versión y el rechazo de datos truncados.

```powershell
cargo test --offline --manifest-path rust_core/Cargo.toml --no-default-features skm8_v180
```

