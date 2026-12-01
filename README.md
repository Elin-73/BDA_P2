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
Al iniciar, ambos backends rellenan el nombre de propiedades existentes que no
lo tengan, usando su dirección como valor inicial.

## Seguimiento CRM de clientes

Cada cliente incluye `estado`, `notas` y `proximo_seguimiento`. Los estados
disponibles son `Nuevo`, `Contactado`, `Calificado`, `Visita programada`,
`Negociación`, `Ganado` y `Perdido`; un cliente nuevo comienza en `Nuevo`, con
notas vacías y sin fecha de seguimiento. Los asesores pueden buscar por nombre,
correo o teléfono, filtrar por estado y seguimientos vencidos o para hoy, y
ordenar por nombre o fecha de seguimiento. También pueden consultar y gestionar
clientes que crearon o que tienen asignados como responsables.

## Transacciones y escrituras concurrentes

Cada acción de escritura en PostgreSQL se ejecuta dentro de una transacción de
la conexión. Las escrituras concurrentes sobre la misma fila se serializan con
los bloqueos de fila de PostgreSQL, y las altas sin ID explícito reservan su ID
en `entity_id_counters` dentro de la misma transacción que inserta el registro.
Si una operación falla, PostgreSQL revierte tanto la reserva como los cambios
de esa acción.

En Memgraph, cada consulta Cypher de escritura es una transacción implícita:
Memgraph confirma la consulta completa o revierte sus cambios. Los errores
transitorios de conflicto se reintentan de forma acotada. Las operaciones de
autenticación de cuentas de asesor usan la API de usuarios de Memgraph y no
pueden participar en la misma transacción que la escritura del nodo; el resto
de cada acción de grafo sí se ejecuta en una sola consulta de escritura.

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
| `Propiedad` | `id` (string), `nombre` (string), `direccion` (string), `precio` (float), `habitaciones` (integer), `baños` (integer), `metros_cuadrados` (float) |
| `Asesor` | `id` (string), `nombre` (string), `correo_electronico` (string), `telefono` (string) |
| `Cliente` | `id` (string), `nombre` (string), `correo_electronico` (string), `telefono` (string), `estado`, `notas`, `proximo_seguimiento`, `created_by` (ID del asesor creador o `boss`) |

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

## Modelo relacional de PostgreSQL

El backend PostgreSQL utiliza tablas normalizadas. La aplicación crea el esquema
automáticamente al iniciar y conserva los datos existentes al iniciar de nuevo.
El diagrama publicado en Aiven debe interpretarse así:

| Tabla | Propósito | Columnas principales |
| --- | --- | --- |
| `asesores` | Perfiles y acceso de asesores | `id`, `nombre`, `correo_electronico`, `telefono`, `password_hash` |
| `propiedades` | Propiedades inmobiliarias | `id`, `nombre`, `direccion`, `precio`, `habitaciones`, `baños`, `metros_cuadrados` |
| `clientes` | Clientes, seguimiento CRM y creador/asesor responsable | `id`, `nombre`, `correo_electronico`, `telefono`, `estado`, `notas`, `proximo_seguimiento`, `created_by`, `responsible_advisor_id` |
| `entity_id_counters` | Asignación transaccional de IDs numéricos | `entity`, `last_value` |
| `property_assignments` | Relación asesor → propiedad | `advisor_id`, `property_id` |
| `property_distances` | Distancia no dirigida entre propiedades | `property_id_1`, `property_id_2`, `distance` |
| `client_interests` | Relación cliente → propiedad de interés | `client_id`, `property_id` |

Las claves primarias son `id` en las tres tablas de entidades. Las columnas
`responsible_advisor_id`, `advisor_id`, `property_id`, `client_id` y las otras
referencias usan claves foráneas: al eliminar una entidad, PostgreSQL elimina o
desvincula automáticamente las filas relacionadas según su definición.
`property_distances` exige que `property_id_1 < property_id_2` y almacena cada
distancia una sola vez, evitando duplicar la misma conexión en sentidos opuestos.
La tabla `clientes` guarda `responsible_advisor_id` y `created_by` por separado:
el primero representa al asesor actual responsable y el segundo identifica al
asesor que creó el cliente. Las tablas `property_assignments`,
`property_distances` y `client_interests` son tablas de unión y no forman parte
del conjunto de entidades CRUD; representan sus relaciones.

Al iniciar, `PostgresController.initialize_schema()` ejecuta
`CREATE TABLE IF NOT EXISTS`, índices y restricciones en la base configurada.
En bases existentes, también agrega `nombre` a las propiedades y lo inicializa
con la dirección actual, y agrega los campos CRM a clientes con valores
predeterminados compatibles con los registros existentes.
La opción `5. Cargar seed de ejemplo` añade o actualiza 3 asesores, 6
propiedades y 6 clientes, además de sus asignaciones e intereses. Es idempotente:
puede ejecutarse varias veces sin duplicar las relaciones. Las contraseñas nuevas
de asesores se generan con PBKDF2 y una sal aleatoria; nunca se guardan como
texto plano.

### Configuración de PostgreSQL en Aiven

1. Crea un servicio PostgreSQL administrado en Aiven y espera a que esté en
   ejecución.
2. En la consola de Aiven, abre el servicio y copia los datos de conexión
   proporcionados: host, puerto, base de datos, usuario y contraseña.
3. Construye `POSTGRES_URL` en el archivo `.env` con este formato:

```text
postgresql://USUARIO:CONTRASENA@HOST:PUERTO/BASE_DE_DATOS?sslmode=require
```

Por ejemplo:

```text
POSTGRES_URL='postgresql://avnadmin:tu_contrasena@pg-example.aivencloud.com:24960/defaultdb?sslmode=require'
```

En Aiven, `avnadmin` suele ser el usuario proporcionado por el servicio,
`defaultdb` suele ser la base inicial y el puerto es el específico del servicio.
Usa los valores reales de tu consola; no copies el usuario, contraseña, host o
puerto de ejemplo. Mantén `sslmode=require` para exigir una conexión TLS.

Si el usuario o la contraseña contienen caracteres reservados en una URL, como
`@`, `:`, `/`, `#`, `?` o `%`, debes codificarlos con URL encoding. Por ejemplo,
una contraseña `a@b:c` debe escribirse como `a%40b%3Ac`. También puedes volver a
copiar la URI de conexión desde Aiven y confirmar que el esquema contiene
`?sslmode=require`.

Después de configurar el archivo `.env`, inicia la aplicación y selecciona
`postgres` en el selector de backend. La aplicación se conectará a la base
definida por `POSTGRES_URL`, comprobará el esquema y la inicializará si todavía
no existe. Desde Aiven, puedes ver las tablas creadas en el Explorador de bases
de datos o ejecutar consultas en el editor SQL. Por ejemplo:

```sql
SELECT * FROM asesores;
SELECT * FROM propiedades;
SELECT * FROM property_assignments;
SELECT * FROM property_distances;
SELECT * FROM client_interests;
```

`POSTGRES_URL` debe apuntar a una sola base; cambiar de Memgraph a PostgreSQL no
migra ni sincroniza los datos. Para probar PostgreSQL sin una cuenta externa,
usa el perfil Docker `local`, descrito abajo.

## Catálogo de operaciones y consultas

Los siguientes patrones corresponden a `MemgraphController` y describen las
consultas parametrizadas. `$id`, `$properties`, `$updates` y otros `$...` son
parámetros enviados por GQLAlchemy, no texto concatenado en Cypher. En las
consultas genéricas, la etiqueta se sustituye únicamente por `Propiedad`,
`Cliente` o `Asesor`, validadas por el controlador.

### CRUD de nodos

**Create — crear una propiedad** (también se aplica a `Asesor` con su etiqueta).
Si no se proporciona un ID, el controlador lo genera dentro de la consulta de
escritura:

```cypher
CREATE (node:Propiedad)
SET node += $properties,
    node.id = $id_prefix + 'g' + toString(id(node))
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
responsable. El filtro permite que el asesor consulte tanto los clientes que
creó como los que tiene asignados. El jefe consulta sin ese filtro; búsqueda,
estado y vencimiento agregan sus condiciones al mismo `WHERE`:

```cypher
MATCH (node:Propiedad)
RETURN properties(node) AS properties
ORDER BY node.id
```

```cypher
MATCH (node:Cliente)
OPTIONAL MATCH (advisor:Asesor)-[:RESPONSIBLE_FOR]->(node)
WITH node, advisor
WHERE node.created_by = $actor_id OR advisor.id = $actor_id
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
controlador permite al jefe, creador o asesor responsable eliminarlo:

```cypher
MATCH (node:Propiedad {id: $id})
WITH collect(node) AS matches
FOREACH (node IN matches | DETACH DELETE node)
RETURN size(matches) AS deleted
```

Las operaciones de escritura de un nodo o una relación se envían en una sola
consulta Cypher para conservar su atomicidad. En PostgreSQL, cada método de
escritura utiliza el contexto transaccional de la conexión; la actualización y
la eliminación filtran por permisos y modifican la fila en una sola sentencia.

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

Las opciones inválidas mantienen abierto el menú. Si un valor de formulario no
es válido, se cancela esa acción y se vuelve al menú actual. Los errores
recuperables de validación o de Memgraph/PostgreSQL explican la causa y también
regresan al menú, sin mostrar trazas ni credenciales. Los errores de
configuración al iniciar y los defectos inesperados del programa no se ocultan.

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

## Usuarios, roles y privilegios

La aplicación distingue tres niveles de seguridad:

- El jefe de la interfaz protege sus operaciones con `BOSS_PASSWORD`; esta
  contraseña no es una contraseña de PostgreSQL ni de Memgraph.
- Los asesores tienen perfiles propios y autenticación por contraseña. En
  PostgreSQL se valida contra el hash PBKDF2 almacenado en `asesores`; en
  Memgraph se valida contra la cuenta del usuario correspondiente.
- La cadena de conexión de base de datos debe pertenecer a una cuenta técnica
  limitada a la aplicación, no a una cuenta de mantenimiento o administración.

Para PostgreSQL, ejecuta [postgres_roles.sql](sql/postgres_roles.sql) como
administrador después de crear el esquema:

```powershell
psql "$env:POSTGRES_ADMIN_URL" -f sql/postgres_roles.sql
```

El script crea `bda_p2_app` y `bda_p2_readonly`, revoca privilegios públicos,
otorga a la aplicación únicamente `SELECT`, `INSERT`, `UPDATE` y `DELETE` sobre
las tablas del modelo y otorga solo `SELECT` al rol de lectura. No concede
`CREATE`, `DROP`, `TRUNCATE`, altas de rol ni privilegios de administración.
Reemplaza los valores de contraseña antes de ejecutarlo y usa la URL generada
para `bda_p2_app` como `POSTGRES_URL`.

Memgraph también debe usar una cuenta técnica separada para la aplicación y
cuentas individuales para los asesores. [memgraph_roles.cypher](memgraph_roles.cypher)
contiene el modelo reproducible de usuarios y roles. Ejecuta el bloque como
administrador, reemplaza las contraseñas y limita los privilegios Enterprise a
las operaciones del modelo; no uses la cuenta administrativa como
`MEMGRAPH_USERNAME`. Las cuentas Memgraph de asesores se crean por el
controlador al agregar un asesor.

## Respaldos y restauración

Los archivos de respaldo se escriben en `backups/`, excluido por `.gitignore`.
No guardes respaldos con credenciales dentro del repositorio ni los compartas
mediante canales no cifrados.

### PostgreSQL

Desde PowerShell, con `POSTGRES_URL` configurada y `pg_dump`/`pg_restore`
disponibles:

```powershell
.\scripts\backup_postgres.ps1
$backup = ".\backups\bda-p2-postgres-<fecha-hora>.backup"
.\scripts\restore_postgres.ps1 -BackupFile $backup
```

El respaldo usa el formato personalizado de PostgreSQL, excluye metadatos de
propietario y privilegios y puede restaurarse sobre otra instancia de la misma
versión compatible. La restauración es destructiva: usa `--clean --if-exists`
y pide confirmación antes de reemplazar tablas existentes. Realiza una prueba
de restauración sobre una base temporal antes de producir un respaldo para
recuperación real.

Para servicios administrados, también habilita el respaldo automático
administrado por el proveedor y verifica que se puede ejecutar una restauración
de prueba. Mantén al menos una copia fuera de la región principal según la
política de recuperación del proyecto.

### Memgraph local con Docker

Para una instalación local basada en volumen Docker:

```powershell
.\scripts\backup_memgraph.ps1 -VolumeName <nombre-del-volumen>
.\scripts\restore_memgraph.ps1 `
  -BackupFile ".\backups\bda-p2-memgraph-<fecha-hora>.tar.gz" `
  -VolumeName <nombre-del-volumen>
```

Detén el contenedor Memgraph antes de restaurar para evitar que escriba sobre
los datos reemplazados y reinícialo después. Confirma el destino y el nombre
del volumen antes de continuar. Para Memgraph Cloud o un servicio remoto, usa
el respaldo/snapshot del proveedor o una exportación administrada; no copies
datos directos desde un volumen local si el volumen no pertenece a esa
instancia.

Para visualizar los nodos y relaciones en Memgraph Lab, ejecuta esta consulta
(solo aplica al backend Memgraph):

```cypher
MATCH (n)
OPTIONAL MATCH (n)-[r]-(neighbor)
RETURN n, r, neighbor
```

## Filosofía y principios seguidos

Este proyecto prioriza una arquitectura clara y reproducible:

- **Separación por responsabilidades:** los menús gestionan interacción,
  `main.py` configura el backend y cada controlador encapsula el acceso a datos.
- **Compatibilidad entre modelos:** Memgraph y PostgreSQL mantienen el mismo
  conjunto de operaciones, entidades y reglas de permisos.
- **Validación antes de persistir:** las entradas se validan y las operaciones
  SQL y Cypher usan parámetros en lugar de concatenar valores.
- **Seguridad práctica:** las credenciales permanecen en el archivo `.env`, las
  conexiones remotas exigen TLS cuando corresponde y las contraseñas de asesores
  PostgreSQL se almacenan con PBKDF2 y una sal aleatoria.
- **Esquemas explícitos y datos trazables:** las entidades usan identificadores
  visibles y las relaciones se representan mediante aristas o tablas de unión
  según el backend.
- **Operaciones reproducibles e idempotentes:** el seed puede ejecutarse varias
  veces sin duplicar datos y los contenedores permiten probar PostgreSQL sin
  afectar la configuración externa.
- **Documentación basada en el código:** las instrucciones describen comandos,
  variables y tablas que existen en el proyecto, evitando requerir una
  configuración no implementada.

Se prefirió una implementación directa y didáctica sobre abstracciones innecesarias,
de modo que el flujo de consola, las consultas y las diferencias entre grafos y
tablas puedan revisarse y comprenderse en el contexto académico del proyecto.

## Declaración de uso de inteligencia artificial

Durante el desarrollo se utilizaron herramientas de inteligencia artificial como
asistencia técnica para redactar y organizar documentación, revisar el código,
proponer estructura y redactar pruebas o explicaciones. La implementación final,
las decisiones técnicas y la revisión de los resultados fueron realizadas y
validadas por las personas integrantes del proyecto.

La IA no sustituyó la ejecución de pruebas ni la revisión humana. Antes de
integrar cambios se verificó que el código, los comandos y las instrucciones
documentados correspondieran al comportamiento real del repositorio. No se
introdujeron credenciales reales ni datos sensibles en ejemplos o archivos de
configuración; los valores mostrados son ficticios o deben reemplazarse por los
datos propios de cada usuario.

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
