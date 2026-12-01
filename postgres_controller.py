import hashlib
import hmac
import math
import re
import secrets

from app_errors import RecoverableOperationError
from controller_common import (
    CLIENT_BOSS_CREATOR,
    ENTITY_TYPES,
    find_shortest_path,
    validate_client_query,
    validate_entity,
    validate_properties,
    validate_updates,
)


_ENTITY_TABLES = {
    "Propiedad": "propiedades",
    "Cliente": "clientes",
    "Asesor": "asesores",
}
_PASSWORD_HASH_ITERATIONS = 310_000


class PostgresController:
    def __init__(self, connection, advisor_default_password=None):
        self._connection = connection
        self._advisor_default_password = advisor_default_password

    def initialize_schema(self):
        statements = (
            """
            CREATE TABLE IF NOT EXISTS asesores (
                id TEXT PRIMARY KEY,
                nombre TEXT NOT NULL,
                correo_electronico TEXT NOT NULL,
                telefono TEXT NOT NULL,
                password_hash TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS propiedades (
                id TEXT PRIMARY KEY,
                nombre TEXT NOT NULL,
                direccion TEXT NOT NULL,
                precio DOUBLE PRECISION NOT NULL,
                habitaciones INTEGER NOT NULL,
                "baños" INTEGER NOT NULL,
                metros_cuadrados DOUBLE PRECISION NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS clientes (
                id TEXT PRIMARY KEY,
                nombre TEXT NOT NULL,
                correo_electronico TEXT NOT NULL,
                telefono TEXT NOT NULL,
                estado TEXT NOT NULL DEFAULT 'Nuevo'
                    CHECK (estado IN (
                        'Nuevo', 'Contactado', 'Calificado',
                        'Visita programada', 'Negociación', 'Ganado', 'Perdido'
                    )),
                notas TEXT NOT NULL DEFAULT '',
                proximo_seguimiento DATE,
                created_by TEXT NOT NULL,
                responsible_advisor_id TEXT REFERENCES asesores(id)
                    ON DELETE SET NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS entity_id_counters (
                entity TEXT PRIMARY KEY,
                last_value BIGINT NOT NULL CHECK (last_value >= 0)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS property_assignments (
                advisor_id TEXT NOT NULL REFERENCES asesores(id) ON DELETE CASCADE,
                property_id TEXT NOT NULL REFERENCES propiedades(id) ON DELETE CASCADE,
                PRIMARY KEY (advisor_id, property_id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS property_distances (
                property_id_1 TEXT NOT NULL REFERENCES propiedades(id)
                    ON DELETE CASCADE,
                property_id_2 TEXT NOT NULL REFERENCES propiedades(id)
                    ON DELETE CASCADE,
                distance DOUBLE PRECISION NOT NULL CHECK (distance >= 0),
                PRIMARY KEY (property_id_1, property_id_2),
                CHECK (property_id_1 < property_id_2)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS client_interests (
                client_id TEXT NOT NULL REFERENCES clientes(id) ON DELETE CASCADE,
                property_id TEXT NOT NULL REFERENCES propiedades(id)
                    ON DELETE CASCADE,
                PRIMARY KEY (client_id, property_id)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_clientes_created_by
            ON clientes(created_by)
            """,
            """
            ALTER TABLE clientes
            ADD COLUMN IF NOT EXISTS estado TEXT NOT NULL DEFAULT 'Nuevo'
                CHECK (estado IN (
                    'Nuevo', 'Contactado', 'Calificado',
                    'Visita programada', 'Negociación', 'Ganado', 'Perdido'
                ))
            """,
            """
            ALTER TABLE clientes
            ADD COLUMN IF NOT EXISTS notas TEXT NOT NULL DEFAULT ''
            """,
            """
            ALTER TABLE clientes
            ADD COLUMN IF NOT EXISTS proximo_seguimiento DATE
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_clientes_responsible_advisor
            ON clientes(responsible_advisor_id)
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_clientes_estado_follow_up
            ON clientes(estado, proximo_seguimiento)
            """,
            """
            ALTER TABLE propiedades
            ADD COLUMN IF NOT EXISTS nombre TEXT
            """,
            """
            UPDATE propiedades SET nombre = direccion WHERE nombre IS NULL
            """,
            """
            ALTER TABLE propiedades ALTER COLUMN nombre SET NOT NULL
            """,
        )
        with self._connection:
            with self._connection.cursor() as cursor:
                for statement in statements:
                    cursor.execute(statement)

    def load_seed_data(self):
        if self._advisor_default_password is None:
            raise RecoverableOperationError(
                "Falta configurar la contraseña inicial de asesores."
            )
        advisor_profiles = (
            ("a9001", "Ana", "Ana@Mendoza.mx", "5551009001"),
            ("a9002", "Luis", "Luis@Mendoza.mx", "5551009002"),
            ("a9003", "Marta", "Marta@Mendoza.mx", "5551009003"),
        )
        advisors = tuple(
            profile + (self._hash_password(self._advisor_default_password),)
            for profile in advisor_profiles
        )
        properties = (
            ("p9001", "Casa Cedro", "Calle Cedro 101", 1850000.0, 3, 2, 120.0),
            ("p9002", "Residencia Norte", "Avenida Norte 220", 2350000.0, 4, 3, 165.0),
            ("p9003", "Departamento Palma", "Calle Palma 18", 980000.0, 2, 1, 78.0),
            ("p9004", "Casa del Lago", "Privada del Lago 12", 3100000.0, 4, 3, 210.0),
            ("p9005", "Casa Naranjo", "Calle Naranjo 55", 1420000.0, 3, 2, 105.0),
            ("p9006", "Residencia Central", "Boulevard Central 340", 2750000.0, 3, 2, 155.0),
        )
        clients = (
            ("c9001", "Sofia Luna", "sofia@example.mx", "5552009001", "Nuevo", "Contacto inicial", None, "a9001", "a9001"),
            ("c9002", "Diego Cruz", "diego@example.mx", "5552009002", "Contactado", "Interesado en propiedades al norte.", None, "a9001", "a9001"),
            ("c9003", "Elena Paz", "elena@example.mx", "5552009003", "Visita programada", "Coordinar visita para esta semana.", None, "a9002", "a9002"),
            ("c9004", "Pablo Rey", "pablo@example.mx", "5552009004", "Negociación", "Revisar propuesta.", None, "a9002", "a9002"),
            ("c9005", "Lucia Mar", "lucia@example.mx", "5552009005", "Calificado", "Busca una casa con tres habitaciones.", None, "a9003", "a9003"),
            ("c9006", "Tomas Rios", "tomas@example.mx", "5552009006", "Nuevo", "", None, "a9003", "a9003"),
        )
        assignments = (
            ("a9001", "p9001"),
            ("a9001", "p9002"),
            ("a9002", "p9003"),
            ("a9002", "p9004"),
            ("a9003", "p9005"),
            ("a9003", "p9006"),
        )
        interests = (
            ("c9001", "p9001"),
            ("c9001", "p9002"),
            ("c9002", "p9002"),
            ("c9002", "p9006"),
            ("c9003", "p9003"),
            ("c9003", "p9004"),
            ("c9004", "p9004"),
            ("c9004", "p9005"),
            ("c9005", "p9005"),
            ("c9005", "p9006"),
            ("c9006", "p9001"),
            ("c9006", "p9005"),
        )
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.executemany(
                    """
                    INSERT INTO asesores
                        (id, nombre, correo_electronico, telefono, password_hash)
                    VALUES (%s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        nombre = EXCLUDED.nombre,
                        correo_electronico = EXCLUDED.correo_electronico,
                        telefono = EXCLUDED.telefono
                    """,
                    advisors,
                )
                cursor.executemany(
                    """
                    INSERT INTO propiedades
                        (id, nombre, direccion, precio, habitaciones, "baños",
                         metros_cuadrados)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        nombre = EXCLUDED.nombre,
                        direccion = EXCLUDED.direccion,
                        precio = EXCLUDED.precio,
                        habitaciones = EXCLUDED.habitaciones,
                        "baños" = EXCLUDED."baños",
                        metros_cuadrados = EXCLUDED.metros_cuadrados
                    """,
                    properties,
                )
                cursor.executemany(
                    """
                    INSERT INTO clientes
                        (id, nombre, correo_electronico, telefono, estado, notas,
                         proximo_seguimiento, created_by, responsible_advisor_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        nombre = EXCLUDED.nombre,
                        correo_electronico = EXCLUDED.correo_electronico,
                        telefono = EXCLUDED.telefono,
                        estado = EXCLUDED.estado,
                        notas = EXCLUDED.notas,
                        proximo_seguimiento = EXCLUDED.proximo_seguimiento,
                        created_by = EXCLUDED.created_by,
                        responsible_advisor_id = EXCLUDED.responsible_advisor_id
                    """,
                    clients,
                )
                cursor.executemany(
                    """
                    INSERT INTO property_assignments (advisor_id, property_id)
                    VALUES (%s, %s) ON CONFLICT DO NOTHING
                    """,
                    assignments,
                )
                cursor.executemany(
                    """
                    INSERT INTO client_interests (client_id, property_id)
                    VALUES (%s, %s) ON CONFLICT DO NOTHING
                    """,
                    interests,
                )

    def drop_database(self):
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(
                    """
                    TRUNCATE TABLE
                        client_interests,
                        property_distances,
                        property_assignments,
                        clientes,
                        propiedades,
                        asesores,
                        entity_id_counters
                    CASCADE
                    """
                )

    def create(
        self,
        entity,
        properties,
        advisor_id=None,
        actor_id=None,
        responsible_advisor_id=None,
    ):
        properties = dict(properties)
        self._validate_properties(entity, properties, allow_missing_id=True)
        label = entity["label"]
        if label == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién creó el cliente.")
            if actor_id != CLIENT_BOSS_CREATOR:
                responsible_advisor_id = actor_id
        elif label == "Asesor" and self._advisor_default_password is None:
            raise RecoverableOperationError(
                "Falta configurar la contraseña inicial de asesores."
            )

        with self._connection:
            with self._connection.cursor() as cursor:
                if label == "Propiedad" and advisor_id is not None:
                    cursor.execute(
                        "SELECT 1 FROM asesores WHERE id = %s", (advisor_id,)
                    )
                    if cursor.fetchone() is None:
                        return False
                if label == "Cliente" and responsible_advisor_id is not None:
                    cursor.execute(
                        "SELECT 1 FROM asesores WHERE id = %s",
                        (responsible_advisor_id,),
                    )
                    if cursor.fetchone() is None:
                        return False

                if "id" not in properties:
                    properties["id"] = self._allocate_id(cursor, entity)
                columns = [field["name"] for field in entity["fields"]]
                values = [properties[column] for column in columns]
                if label == "Cliente":
                    columns.extend(("created_by", "responsible_advisor_id"))
                    values.extend((actor_id, responsible_advisor_id))
                elif label == "Asesor":
                    columns.append("password_hash")
                    values.append(self._hash_password(self._advisor_default_password))
                query = (
                    f"INSERT INTO {_ENTITY_TABLES[label]} "
                    f"({', '.join(self._quote(column) for column in columns)}) "
                    f"VALUES ({', '.join(self._placeholder(column) for column in columns)}) "
                    f"RETURNING id"
                )
                cursor.execute(query, values)
                created = cursor.fetchone() is not None
                if created and label == "Propiedad" and advisor_id is not None:
                    cursor.execute(
                        """
                        INSERT INTO property_assignments (advisor_id, property_id)
                        VALUES (%s, %s)
                        """,
                        (advisor_id, properties["id"]),
                    )
                return created

    @staticmethod
    def _allocate_id(cursor, entity):
        label = entity["label"]
        table = _ENTITY_TABLES[label]
        prefix = entity["id_prefix"]
        cursor.execute(
            f"""
            INSERT INTO entity_id_counters AS counters (entity, last_value)
            SELECT %s, COALESCE(MAX(substring(id from %s)::BIGINT), 0) + 1
            FROM {table}
            ON CONFLICT (entity) DO UPDATE
            SET last_value = GREATEST(
                counters.last_value + 1,
                EXCLUDED.last_value
            )
            RETURNING last_value
            """,
            (label, f"^{prefix}([0-9]+)$"),
        )
        row = cursor.fetchone()
        if row is None:
            raise RecoverableOperationError(
                f"No se pudo reservar un ID para {entity['singular']}."
            )
        return f"{prefix}{row[0]}"

    def get_latest_id(self, entity):
        self._validate_entity(entity)
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(
                    f"SELECT id FROM {_ENTITY_TABLES[entity['label']]}",
                )
                identifiers = cursor.fetchall()
        prefix = entity["id_prefix"]
        suffixes = []
        for (identifier,) in identifiers:
            match = re.fullmatch(rf"{re.escape(prefix)}(\d+)", str(identifier))
            if match:
                suffixes.append(int(match.group(1)))
        return max(suffixes, default=None)

    def read(
        self,
        entity,
        advisor_id=None,
        actor_id=None,
        search=None,
        status=None,
        follow_up_due=False,
        sort_by="id",
    ):
        self._validate_entity(entity)
        label = entity["label"]
        columns = [field["name"] for field in entity["fields"]]
        selected = ", ".join(f"node.{self._quote(column)}" for column in columns)
        query = f"SELECT {selected} FROM {_ENTITY_TABLES[label]} AS node"
        parameters = ()
        if label == "Propiedad" and advisor_id is not None:
            query += (
                " JOIN property_assignments AS assignment"
                " ON assignment.property_id = node.id"
                " WHERE assignment.advisor_id = %s"
            )
            parameters = (advisor_id,)
            query += " ORDER BY node.id"
        elif label == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién consulta los clientes.")
            validate_client_query(search, status, follow_up_due, sort_by)
            query = (
                "SELECT "
                + ", ".join(f"node.{self._quote(column)}" for column in columns)
                + ", COALESCE(advisor.nombre || ' (' || advisor.id || ')', "
                "'Sin asignar') AS asesor_responsable "
                "FROM clientes AS node "
                "LEFT JOIN asesores AS advisor "
                "ON advisor.id = node.responsible_advisor_id"
            )
            filters = []
            if actor_id != CLIENT_BOSS_CREATOR:
                filters.append(
                    "(node.created_by = %s OR node.responsible_advisor_id = %s)"
                )
                parameters = (actor_id, actor_id)
            if search:
                filters.append(
                    "(node.nombre ILIKE %s OR node.correo_electronico ILIKE %s "
                    "OR node.telefono ILIKE %s)"
                )
                pattern = f"%{search}%"
                parameters += (pattern, pattern, pattern)
            if status is not None:
                filters.append("node.estado = %s")
                parameters += (status,)
            if follow_up_due:
                filters.append(
                    "node.proximo_seguimiento IS NOT NULL "
                    "AND node.proximo_seguimiento <= CURRENT_DATE"
                )
            if filters:
                query += " WHERE " + " AND ".join(filters)
            order_by = {
                "id": "node.id",
                "name": "LOWER(node.nombre), node.id",
                "follow_up": "node.proximo_seguimiento NULLS LAST, node.id",
            }[sort_by]
            query += " ORDER BY " + order_by
        else:
            query += " ORDER BY node.id"
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(query, parameters)
                return self._rows_as_dicts(cursor)

    def get_advisor(self, identifier):
        columns = [field["name"] for field in ENTITY_TYPES[2]["fields"]]
        query = (
            f"SELECT {', '.join(self._quote(column) for column in columns)} "
            "FROM asesores WHERE id = %s"
        )
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(query, (identifier,))
                row = cursor.fetchone()
                return self._row_as_dict(cursor, row) if row is not None else None

    def update(self, entity, identifier, updates, advisor_id=None, actor_id=None):
        self._validate_entity(entity)
        validate_updates(entity, updates)

        label = entity["label"]
        table = _ENTITY_TABLES[label]
        assignments = ", ".join(
            (
                f"{self._quote(column)} = %s::DATE"
                if column == "proximo_seguimiento"
                else f"{self._quote(column)} = %s"
            )
            for column in updates
        )
        parameters = list(updates.values())
        query = f"UPDATE {table} AS node SET {assignments} WHERE node.id = %s"
        parameters.append(identifier)
        if label == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién actualiza el cliente.")
            if actor_id != CLIENT_BOSS_CREATOR:
                query += (
                    " AND (node.created_by = %s "
                    "OR node.responsible_advisor_id = %s)"
                )
                parameters.extend((actor_id, actor_id))
        elif label == "Propiedad" and advisor_id is not None:
            query += (
                " AND EXISTS (SELECT 1 FROM property_assignments AS assignment"
                " WHERE assignment.property_id = node.id"
                " AND assignment.advisor_id = %s)"
            )
            parameters.append(advisor_id)
        columns = [field["name"] for field in entity["fields"]]
        query += " RETURNING " + ", ".join(
            f"node.{self._quote(column)}" for column in columns
        )
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(query, parameters)
                row = cursor.fetchone()
                return self._row_as_dict(cursor, row) if row is not None else None

    def delete(self, entity, identifier, actor_id=None):
        self._validate_entity(entity)
        query = f"DELETE FROM {_ENTITY_TABLES[entity['label']]} WHERE id = %s"
        parameters = [identifier]
        if entity["label"] == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién elimina el cliente.")
            if actor_id != CLIENT_BOSS_CREATOR:
                query += (
                    " AND (created_by = %s OR responsible_advisor_id = %s)"
                )
                parameters.extend((actor_id, actor_id))
        query += " RETURNING id"
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(query, parameters)
                return cursor.fetchone() is not None

    def assign_client_to_advisor(self, client_id, advisor_id, actor_id):
        if not actor_id:
            raise ValueError("Se requiere identificar quién asigna el cliente.")
        query = (
            "UPDATE clientes AS client "
            "SET responsible_advisor_id = advisor.id "
            "FROM asesores AS advisor "
            "WHERE client.id = %s AND advisor.id = %s"
        )
        parameters = [client_id, advisor_id]
        if actor_id != CLIENT_BOSS_CREATOR:
            query += (
                " AND (client.created_by = %s "
                "OR client.responsible_advisor_id = %s)"
            )
            parameters.extend((actor_id, actor_id))
        query += " RETURNING client.id"
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(query, parameters)
                return cursor.fetchone() is not None

    def authenticate_advisor(self, identifier, password):
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(
                    "SELECT password_hash FROM asesores WHERE id = %s",
                    (identifier,),
                )
                row = cursor.fetchone()
        return row is not None and self._verify_password(password, row[0])

    def change_advisor_password(self, identifier, new_password):
        password_hash = self._hash_password(new_password)
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE asesores SET password_hash = %s
                    WHERE id = %s RETURNING id
                    """,
                    (password_hash, identifier),
                )
                if cursor.fetchone() is None:
                    raise RecoverableOperationError(
                        f"No se encontró asesor con ID {identifier}."
                    )

    def assign_property_to_advisor(self, property_id, advisor_id):
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT EXISTS (SELECT 1 FROM propiedades WHERE id = %s),
                           EXISTS (SELECT 1 FROM asesores WHERE id = %s)
                    """,
                    (property_id, advisor_id),
                )
                if cursor.fetchone() != (True, True):
                    return False
                cursor.execute(
                    """
                    INSERT INTO property_assignments (advisor_id, property_id)
                    VALUES (%s, %s) ON CONFLICT DO NOTHING
                    """,
                    (advisor_id, property_id),
                )
                return True

    def set_distance_between_properties(self, property1_id, property2_id, distance):
        if not math.isfinite(distance) or distance < 0:
            raise ValueError("La distancia debe ser un número finito no negativo.")
        if property1_id == property2_id:
            return False
        property_id_1, property_id_2 = sorted((property1_id, property2_id))
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM propiedades WHERE id IN (%s, %s)",
                    (property_id_1, property_id_2),
                )
                if len(cursor.fetchall()) != 2:
                    return False
                cursor.execute(
                    """
                    INSERT INTO property_distances
                        (property_id_1, property_id_2, distance)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (property_id_1, property_id_2)
                    DO UPDATE SET distance = EXCLUDED.distance
                    """,
                    (property_id_1, property_id_2, distance),
                )
                return True

    def query_properties_within_radius(self, entity_id, radius):
        columns = [field["name"] for field in ENTITY_TYPES[0]["fields"]]
        query = (
            "SELECT "
            + ", ".join(f"other.{self._quote(column)}" for column in columns)
            + " FROM property_distances AS distance "
            "JOIN propiedades AS other ON other.id = "
            "CASE WHEN distance.property_id_1 = %s "
            "THEN distance.property_id_2 ELSE distance.property_id_1 END "
            "WHERE %s IN (distance.property_id_1, distance.property_id_2) "
            "AND distance.distance <= %s ORDER BY other.id"
        )
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute(query, (entity_id, entity_id, radius))
                return self._rows_as_dicts(cursor)

    def find_shortest_property_path(self, start_id, end_id):
        with self._connection:
            with self._connection.cursor() as cursor:
                cursor.execute("SELECT id FROM propiedades")
                property_ids = {row[0] for row in cursor.fetchall()}
                if start_id not in property_ids or end_id not in property_ids:
                    return None
                if start_id == end_id:
                    return {"properties": [start_id], "distance": 0}
                cursor.execute(
                    """
                    SELECT property_id_1, property_id_2, distance
                    FROM property_distances
                    """
                )
                edges = cursor.fetchall()
        return find_shortest_path(start_id, end_id, edges)

    @staticmethod
    def _validate_properties(entity, properties, allow_missing_id=False):
        validate_properties(entity, properties, allow_missing_id)

    @staticmethod
    def _validate_entity(entity):
        validate_entity(entity)

    @staticmethod
    def _quote(identifier):
        return '"' + identifier.replace('"', '""') + '"'

    @staticmethod
    def _placeholder(column):
        return "%s::DATE" if column == "proximo_seguimiento" else "%s"

    @staticmethod
    def _row_as_dict(cursor, row):
        return dict(zip((column.name for column in cursor.description), row))

    @staticmethod
    def _rows_as_dicts(cursor):
        columns = [column.name for column in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]

    @staticmethod
    def _hash_password(password):
        if not isinstance(password, str) or not password or not password.isprintable():
            raise ValueError("La contraseña debe contener caracteres imprimibles.")
        salt = secrets.token_bytes(16)
        password_hash = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, _PASSWORD_HASH_ITERATIONS
        )
        return (
            f"pbkdf2_sha256${_PASSWORD_HASH_ITERATIONS}"
            f"${salt.hex()}${password_hash.hex()}"
        )

    @staticmethod
    def _verify_password(password, encoded_hash):
        if not isinstance(password, str):
            return False
        try:
            algorithm, iterations, salt_hex, expected_hex = encoded_hash.split("$")
            if algorithm != "pbkdf2_sha256":
                return False
            expected_hash = bytes.fromhex(expected_hex)
            actual_hash = hashlib.pbkdf2_hmac(
                "sha256",
                password.encode("utf-8"),
                bytes.fromhex(salt_hex),
                int(iterations),
            )
        except (AttributeError, TypeError, ValueError):
            return False
        return hmac.compare_digest(actual_hash, expected_hash)
