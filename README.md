# CLI de la Inmobiliaria Mendoza

Aplicación de consola en Python para administrar propiedades, clientes, asesores
y sus relaciones. Se puede seleccionar Memgraph o PostgreSQL (por ejemplo, un
servidor administrado por Aiven) mediante la configuración del entorno.

## Arquitectura

```mermaid
flowchart LR
    U[Usuario] --> CLI[CLI Python]
    CLI --> M[Menús por rol y entidad]
    M --> C[Database controller]
    C --> B{Seleccionar base de datos}
    B -->|memgraph| G[GQLAlchemy]
    G -->|Bolt cifrado TLS| MG[(Memgraph remoto / Cloud)]
    B -->|postgres| PG[psycopg2]
    PG -->|PostgreSQL con SSL| PDB[(PostgreSQL remoto / Aiven)]
    ENV[.env local] -. configuración y credenciales .-> CLI
```

`main.py` carga el archivo local `.env`, crea la conexión del backend
seleccionado y entrega su controlador a los menús. Los menús gestionan
entrada/salida y permisos de interfaz; los controladores aplican las mismas
reglas de acceso usando Cypher en Memgraph o SQL parametrizado en PostgreSQL.
El modelo relacional mantiene las asignaciones, intereses, asesor responsable y
distancias en tablas de unión.

## Modelo de grafo

Las etiquetas de nodos y los nombres de relaciones son iguales en el diagrama,
el código y `seed.cypher`. Las flechas muestran el sentido semántico:

```mermaid
flowchart LR
    A[Asesor] -->|ASSIGNED_TO| P[Propiedad]
    A -->|RESPONSIBLE_FOR| C[Cliente]
    C -->|INTERESTED_IN| P
    P <-->|DISTANCE_TO: distance| P
```

| Etiqueta | Propiedades del nodo |
| --- | --- |
| `Propiedad` | `id` (string), `direccion` (string), `precio` (float), `habitaciones` (integer), `baños` (integer), `metros_cuadrados` (float) |
| `Asesor` | `id` (string), `nombre` (string), `correo_electronico` (string), `telefono` (string) |
| `Cliente` | `id` (string), `nombre` (string), `correo_electronico` (string), `telefono` (string), `created_by` (ID del asesor creador o `boss`) |

| Relación | Dirección y propiedades |
| --- | --- |
| `ASSIGNED_TO` | `(Asesor)-[:ASSIGNED_TO]->(Propiedad)`, sin propiedades |
| `RESPONSIBLE_FOR` | `(Asesor)-[:RESPONSIBLE_FOR]->(Cliente)`, sin propiedades; un cliente tiene como máximo un asesor responsable |
| `INTERESTED_IN` | `(Cliente)-[:INTERESTED_IN]->(Propiedad)`, sin propiedades |
| `DISTANCE_TO` | `(Propiedad)-[:DISTANCE_TO {distance: float} ]-(Propiedad)`, conexión no dirigida; `distance` se mide en metros y debe ser finita y no negativa |

La identidad vive en `id` y `created_by` modela la autoría. El responsable,
las asignaciones, los intereses y las distancias se representan como relaciones,
no como booleanos redundantes almacenados en ellas.

### Restricciones e índices

`seed.cypher` crea restricciones de unicidad para `id` en cada etiqueta e
indexa `Cliente.created_by`, usado al filtrar los clientes visibles para un
asesor. Ejecuta las instrucciones de esquema una vez en una base nueva; las
restricciones/indexación se preparan antes de cargar los nodos de ejemplo.

## Almacenamiento y consultas

Ambos backends soportan las operaciones de la aplicación. Memgraph representa
las relaciones como aristas del grafo; PostgreSQL las representa con claves
foráneas y tablas de unión. La búsqueda de ruta de distancia mínima usa
Dijkstra en Python en ambos casos. En PostgreSQL, las contraseñas de asesores se
guardan como hashes PBKDF2; Memgraph continúa usando sus cuentas de usuario.

## Catálogo de operaciones y consultas

Los siguientes patrones corresponden a `MemgraphController` y describen las
consultas parametrizadas. `$id`, `$properties`, `$updates` y otros `$...` son
parámetros enviados por GQLAlchemy, no texto concatenado en Cypher. En las
consultas genéricas, la etiqueta se sustituye únicamente por `Propiedad`,
`Cliente` o `Asesor`, validadas por el controlador.

### CRUD de nodos

**Create — crear una propiedad** (también se aplica a `Asesor` con su etiqueta):

```cypher
CREATE (node:Propiedad)
SET node += $properties
RETURN node.id AS id
```

Al crear un asesor, además se crea su usuario de Memgraph. El ID usado como
nombre de usuario debe cumplir el formato permitido por el controlador; la
contraseña inicial proviene de `ASESOR_DEFAULT_PASSWORD` y se escapa antes de
formar el comando de administración.

**Create — crear un cliente** registra al creador. Cuando se proporciona un
asesor responsable, el controlador añade el `MATCH` del asesor y esta relación;
sin asesor, solo crea el nodo:

```cypher
MATCH (advisor:Asesor {id: $responsible_advisor_id})
CREATE (node:Cliente)
SET node += $properties, node.created_by = $actor_id
CREATE (advisor)-[:RESPONSIBLE_FOR]->(node)
RETURN node.id AS id
```

**Read — consultar nodos**; para clientes se agrega opcionalmente el asesor
responsable. Este patrón muestra el filtro de propiedad que se aplica al leer
como asesor (el jefe consulta sin ese filtro):

```cypher
MATCH (node:Propiedad)
RETURN properties(node) AS properties
ORDER BY node.id
```

```cypher
MATCH (node:Cliente)
WHERE node.created_by = $actor_id
OPTIONAL MATCH (advisor:Asesor)-[:RESPONSIBLE_FOR]->(node)
RETURN properties(node) AS properties, advisor.id AS advisor_id
ORDER BY node.id
```

**Update — actualizar campos permitidos** (el ID no se puede actualizar):

```cypher
MATCH (node:Propiedad {id: $id})
SET node += $updates
RETURN properties(node) AS properties
```

**Delete — eliminar un nodo y sus relaciones incidentes**; para clientes el
controlador añade el filtro de creador, salvo para el jefe:

```cypher
MATCH (node:Propiedad {id: $id})
WITH collect(node) AS matches
FOREACH (node IN matches | DETACH DELETE node)
RETURN size(matches) AS deleted
```

### Relaciones y consultas de grafo

**Asignación de propiedad a asesor:**

```cypher
MATCH (property:Propiedad {id: $property_id})
MATCH (advisor:Asesor {id: $advisor_id})
MERGE (advisor)-[:ASSIGNED_TO]->(property)
RETURN property.id AS id
```

**Cambiar asesor responsable:** elimina cualquier relación anterior y conserva
una sola relación en el sentido asesor → cliente. La operación verifica que el
actor tenga permiso sobre el cliente.

```cypher
MATCH (client:Cliente {id: $client_id})
MATCH (advisor:Asesor {id: $advisor_id})
OPTIONAL MATCH (:Asesor)-[previous:RESPONSIBLE_FOR]->(client)
WITH client, advisor, collect(previous) AS previous_relations
FOREACH (previous IN previous_relations | DELETE previous)
MERGE (advisor)-[:RESPONSIBLE_FOR]->(client)
RETURN client.id AS id
```

**Crear o actualizar distancia entre propiedades:**

```cypher
MATCH (p1:Propiedad {id: $property1_id})
MATCH (p2:Propiedad {id: $property2_id})
WHERE p1 <> p2
MERGE (p1)-[r:DISTANCE_TO]-(p2)
SET r.distance = $distance
RETURN r.distance AS distance
```

**Cercanía directa:** devuelve propiedades conectadas a la propiedad inicial
por una arista cuya distancia es menor o igual al radio indicado. No suma
distancias de varias aristas.

```cypher
MATCH (p:Propiedad {id: $entity_id})-[r:DISTANCE_TO]-(other:Propiedad)
WHERE r.distance <= $radius
RETURN other.id AS id, other.direccion AS direccion, other.precio AS precio,
       other.habitaciones AS habitaciones, other.baños AS baños,
       other.metros_cuadrados AS metros_cuadrados
```

**Ruta de distancia total mínima:** el controlador obtiene las aristas con esta
consulta y aplica Dijkstra en Python usando `r.distance` como peso; devuelve
los IDs de las propiedades del recorrido y la distancia acumulada. No usa
`shortestPath()` de Cypher, que busca una ruta por cantidad de saltos y no
minimiza este peso.

```cypher
MATCH (p1:Propiedad)-[r:DISTANCE_TO]-(p2:Propiedad)
RETURN p1.id AS source_id, p2.id AS target_id, r.distance AS distance
```

El menú del jefe cubre crear, consultar, actualizar y eliminar en las tres
entidades. El menú de asesor limita las operaciones a su perfil, propiedades
asignadas y clientes que creó; el menú de relaciones permite asignar
propiedades, establecer distancias, buscar por radio y calcular rutas. Los
intereses se incluyen en el grafo de ejemplo de `seed.cypher`.

## Configuración y ejecución

Para ejecución local: Python 3.14, [uv](https://docs.astral.sh/uv/) y una
instancia accesible por red del backend seleccionado. Para ejecución con Docker,
consulta la sección Docker.

1. Copia `.env.example` a `.env`. Al iniciar, elige Memgraph o PostgreSQL en el
   menú de selección de base de datos, antes del menú de rol.
2. Para Memgraph, configura `MEMGRAPH_HOST`, `MEMGRAPH_PORT`,
   `MEMGRAPH_USERNAME` y `MEMGRAPH_PASSWORD`. Para PostgreSQL, configura
   `POSTGRES_URL` con la URL de conexión de Aiven y `sslmode=require`; codifica
   los caracteres especiales de usuario o contraseña según el formato URL.
   La selección elige el destino de la aplicación; no copia ni sincroniza datos
   entre servidores.
3. `BOSS_PASSWORD` protege el menú de jefe y `ASESOR_DEFAULT_PASSWORD` es la
   contraseña inicial de los asesores nuevos y de los asesores incluidos en el
   seed de PostgreSQL. Las contraseñas de asesores PostgreSQL se almacenan como
   hashes PBKDF2, no como texto plano.
4. No subas `.env` ni reutilices credenciales de ejemplo. PostgreSQL crea sus
   tablas e índices al iniciar la aplicación.
5. En PowerShell:

```powershell
uv venv --python 3.14 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Después de iniciar sesión como jefe, elige `5. Cargar seed de ejemplo`. Memgraph
ejecuta `seed.cypher`; PostgreSQL inserta el mismo conjunto de entidades y
relaciones de forma idempotente. El ejemplo contiene 15 entidades: 3 asesores,
6 propiedades y 6 clientes.

## Docker

Requisito: Docker Desktop o Docker Engine con Docker Compose v2. La imagen
incluye Python y las dependencias; no instala ni incluye credenciales. Para
conectar con Aiven o Memgraph, crea `.env` desde `.env.example`, configura los
valores necesarios y ejecuta:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose run --rm app
```

Para probar la aplicación completamente en local, sin conectarse a un servicio
remoto, ejecuta el perfil `local`. Este inicia PostgreSQL en un contenedor y
configura la aplicación para usarlo:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose --profile local run --rm app-local
```

El perfil local persiste sus datos en un volumen Docker. Para borrar ese entorno
y sus datos de prueba, ejecuta `docker compose --profile local down -v`; para
detenerlo sin borrar los datos, usa `docker compose --profile local down`.
Las credenciales de PostgreSQL definidas para este perfil son solo para la red
local de Docker; no las reutilices en un servicio externo.

Las pruebas unitarias también se pueden ejecutar dentro de la imagen:

```powershell
docker compose run --rm --no-deps app python -m unittest discover -s tests -v
```

Para vaciar los datos, el jefe puede elegir `6. Vaciar todos los datos`. La
operación conserva el esquema y requiere tres confirmaciones exactas: el destino
configurado, `DROP` y `YES`.

Para visualizar los nodos y relaciones en Memgraph Lab, ejecuta esta consulta
(solo aplica al backend Memgraph):

```cypher
MATCH (n)
OPTIONAL MATCH (n)-[r]-(neighbor)
RETURN n, r, neighbor
```

## Estructura y pruebas

- `main.py`: carga `.env`, selecciona el backend y configura la autenticación.
- `menu.py` y `menu_*.py`: menús de entrada y separación por entidad/relaciones.
- `menu_common.py`: flujos comunes CRUD, permisos de interfaz y navegación.
- `controllers.py`: operaciones del controlador Memgraph.
- `controller_common.py`: modelos, validación y lógica de rutas compartidos sin dependencia del backend.
- `postgres_controller.py`: esquema SQL, operaciones PostgreSQL y autenticación de asesores.
- `seed.cypher`: restricciones, índice y conjunto de datos inicial de ejemplo.
- `tests/`: pruebas unitarias de menús, controladores y arranque.

Ejecuta las pruebas desde PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
