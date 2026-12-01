import math
import re
import time
import uuid
from pathlib import Path

from app_errors import RecoverableOperationError
from controller_common import (
    CLIENT_BOSS_CREATOR,
    ENTITY_TYPES,
    find_shortest_path,
    validate_entity,
    validate_properties,
    validate_client_query,
    validate_updates,
)

try:
    from gqlalchemy.exceptions import GQLAlchemyTransientError
except ModuleNotFoundError as error:
    if error.name != "gqlalchemy":
        raise
    _TRANSIENT_MEMGRAPH_ERRORS = ()
else:
    _TRANSIENT_MEMGRAPH_ERRORS = (GQLAlchemyTransientError,)

_MAX_WRITE_ATTEMPTS = 8


class MemgraphController:
    def __init__(self, connection, advisor_default_password=None):
        self._connection = connection
        self._advisor_default_password = advisor_default_password

    def load_seed_data(self):
        seed_path = Path(__file__).with_name("seed.cypher")
        statements = [
            statement.strip()
            for statement in seed_path.read_text(encoding="utf-8").split(";")
            if statement.strip()
        ]
        if not statements:
            raise RecoverableOperationError(
                f"No se encontraron consultas en {seed_path}."
            )
        for statement in statements:
            self._execute_write(statement, fetch=False)

    def drop_database(self):
        self._connection.drop_database()

    def initialize_schema(self):
        self._execute_write(
            "MATCH (node:Propiedad) "
            "WHERE node.nombre IS NULL "
            "SET node.nombre = coalesce(node.direccion, node.id)",
            fetch=False,
        )
        self._execute_write(
            "MATCH (client:Cliente) "
            "SET client.estado = coalesce(client.estado, $default_status), "
            "client.notas = coalesce(client.notas, '')",
            {"default_status": "Nuevo"},
            fetch=False,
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
        generated_id = "id" not in properties
        if generated_id and entity["label"] == "Asesor":
            properties["id"] = f"a{uuid.uuid4().hex}"
        if entity["label"] == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién creó el cliente.")
            if actor_id != CLIENT_BOSS_CREATOR:
                responsible_advisor_id = actor_id
            query = "CREATE (node:Cliente) SET node += $properties, node.created_by = $actor_id "
            parameters = {"properties": properties, "actor_id": actor_id}
            if generated_id:
                query = (
                    "CREATE (node:Cliente) "
                    "SET node += $properties, "
                    "node.id = $id_prefix + 'g' + toString(id(node)), "
                    "node.created_by = $actor_id "
                )
                parameters["id_prefix"] = entity["id_prefix"]
            if responsible_advisor_id is not None:
                query = (
                    "MATCH (advisor:Asesor {id: $responsible_advisor_id}) "
                    + query
                    + "CREATE (advisor)-[:RESPONSIBLE_FOR]->(node) "
                )
                parameters["responsible_advisor_id"] = responsible_advisor_id
            query += "RETURN node.id AS id"
            return self._execute_write(query, parameters) is not None
        if entity["label"] == "Asesor":
            if self._advisor_default_password is None:
                raise RecoverableOperationError(
                    "Falta configurar la contraseña inicial de asesores."
                )
            self._execute_write(
                f"CREATE USER {self._format_username(properties['id'])} "
                f"IDENTIFIED BY {self._format_password(self._advisor_default_password)}",
                fetch=False,
            )
        if entity["label"] == "Propiedad" and advisor_id is not None:
            query = (
                "MATCH (advisor:Asesor {id: $advisor_id}) "
                "CREATE (node:Propiedad) "
                "SET node += $properties "
                "CREATE (advisor)-[:ASSIGNED_TO]->(node) "
                "RETURN node.id AS id"
            )
            parameters = {"advisor_id": advisor_id, "properties": properties}
            if generated_id:
                query = query.replace(
                    "SET node += $properties ",
                    "SET node += $properties, "
                    "node.id = $id_prefix + 'g' + toString(id(node)) ",
                )
                parameters["id_prefix"] = entity["id_prefix"]
        else:
            query = (
                f"CREATE (node:{entity['label']}) "
                "SET node += $properties "
                "RETURN node.id AS id"
            )
            parameters = {"properties": properties}
            if generated_id:
                query = query.replace(
                    "SET node += $properties ",
                    "SET node += $properties, "
                    "node.id = $id_prefix + 'g' + toString(id(node)) ",
                )
                parameters["id_prefix"] = entity["id_prefix"]
        return self._execute_write(query, parameters) is not None

    def _execute_write(self, query, parameters=None, fetch=True):
        parameters = {} if parameters is None else parameters
        for attempt in range(_MAX_WRITE_ATTEMPTS):
            try:
                if fetch:
                    return next(
                        iter(self._connection.execute_and_fetch(query, parameters)),
                        None,
                    )
                self._connection.execute(query, parameters)
                return None
            except _TRANSIENT_MEMGRAPH_ERRORS:
                if attempt + 1 == _MAX_WRITE_ATTEMPTS:
                    raise
                time.sleep(min(0.01 * (2**attempt), 0.2))

    def get_latest_id(self, entity):
        self._validate_entity(entity)
        query = f"MATCH (node:{entity['label']}) RETURN node.id AS id"
        identifiers = self._connection.execute_and_fetch(query)
        prefix = entity["id_prefix"]
        suffixes = []
        for record in identifiers:
            match = re.fullmatch(rf"{re.escape(prefix)}(\d+)", str(record["id"]))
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
        if entity["label"] == "Propiedad" and advisor_id is not None:
            query = (
                "MATCH (advisor:Asesor {id: $advisor_id})"
                "-[:ASSIGNED_TO]->(node:Propiedad) "
                "RETURN properties(node) AS properties "
                "ORDER BY node.id"
            )
            records = self._connection.execute_and_fetch(
                query, {"advisor_id": advisor_id}
            )
            return [dict(record["properties"]) for record in records]

        if entity["label"] == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién consulta los clientes.")
            validate_client_query(search, status, follow_up_due, sort_by)
            parameters = {}
            filters = []
            if actor_id != CLIENT_BOSS_CREATOR:
                parameters["actor_id"] = actor_id
                filters.append(
                    "(node.created_by = $actor_id OR advisor.id = $actor_id)"
                )
            if search:
                filters.append(
                    "(toLower(node.nombre) CONTAINS toLower($search) "
                    "OR toLower(node.correo_electronico) CONTAINS toLower($search) "
                    "OR toLower(node.telefono) CONTAINS toLower($search))"
                )
                parameters["search"] = search
            if status is not None:
                filters.append("node.estado = $status")
                parameters["status"] = status
            if follow_up_due:
                filters.append(
                    "node.proximo_seguimiento IS NOT NULL "
                    "AND node.proximo_seguimiento <= $today"
                )
                parameters["today"] = time.strftime("%Y-%m-%d")
            order_by = {
                "id": "node.id",
                "name": "toLower(node.nombre), node.id",
                "follow_up": (
                    "node.proximo_seguimiento IS NULL, "
                    "node.proximo_seguimiento, node.id"
                ),
            }[sort_by]
            query = (
                "MATCH (node:Cliente) "
                "OPTIONAL MATCH (advisor:Asesor)-[:RESPONSIBLE_FOR]->(node) "
            )
            if filters:
                query += "WHERE " + " AND ".join(filters) + " "
            query += (
                "RETURN properties(node) AS properties, "
                "advisor.id AS advisor_id, advisor.nombre AS advisor_nombre "
                f"ORDER BY {order_by}"
            )
            records = self._connection.execute_and_fetch(query, parameters)
            clients = []
            for record in records:
                client = dict(record["properties"])
                client.pop("created_by", None)
                client.setdefault("estado", "Nuevo")
                client.setdefault("notas", "")
                client.setdefault("proximo_seguimiento", None)
                advisor_id = record.get("advisor_id")
                advisor_name = record.get("advisor_nombre")
                client["asesor_responsable"] = (
                    f"{advisor_name} ({advisor_id})"
                    if advisor_id is not None
                    else "Sin asignar"
                )
                clients.append(client)
            return clients

        query = (
            f"MATCH (node:{entity['label']}) "
            "RETURN properties(node) AS properties "
            "ORDER BY node.id"
        )
        return [
            dict(record["properties"])
            for record in self._connection.execute_and_fetch(query)
        ]

    def get_advisor(self, identifier):
        query = (
            "MATCH (node:Asesor {id: $id}) "
            "RETURN properties(node) AS properties"
        )
        record = next(
            iter(self._connection.execute_and_fetch(query, {"id": identifier})),
            None,
        )
        return dict(record["properties"]) if record is not None else None

    def update(self, entity, identifier, updates, advisor_id=None, actor_id=None):
        self._validate_entity(entity)
        validate_updates(entity, updates)

        parameters = {"id": identifier, "updates": updates}
        if entity["label"] == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién actualiza el cliente.")
            parameters["actor_id"] = actor_id
            query = (
                "MATCH (node:Cliente {id: $id}) "
                "OPTIONAL MATCH (advisor:Asesor)-[:RESPONSIBLE_FOR]->(node) "
                "WITH node, advisor "
                "WHERE $actor_id = 'boss' OR node.created_by = $actor_id "
                "OR advisor.id = $actor_id "
                "SET node += $updates RETURN properties(node) AS properties"
            )
        elif entity["label"] == "Propiedad" and advisor_id is not None:
            query = (
                "MATCH (advisor:Asesor {id: $advisor_id})"
                "-[:ASSIGNED_TO]->(node:Propiedad {id: $id}) "
                "SET node += $updates "
                "RETURN properties(node) AS properties"
            )
            parameters["advisor_id"] = advisor_id
        else:
            query = (
                f"MATCH (node:{entity['label']} {{id: $id}}) "
                "SET node += $updates "
                "RETURN properties(node) AS properties"
            )
        record = self._execute_write(query, parameters)
        return dict(record["properties"]) if record is not None else None

    def delete(self, entity, identifier, actor_id=None):
        self._validate_entity(entity)
        advisor_username = (
            self._advisor_username(identifier)
            if entity["label"] == "Asesor"
            else None
        )
        advisor_has_user = advisor_username is not None and any(
            record["username"] == advisor_username
            for record in self._connection.execute_and_fetch("SHOW USERS")
        )
        query = f"MATCH (node:{entity['label']} {{id: $id}}) "
        parameters = {"id": identifier}
        if entity["label"] == "Cliente":
            if not actor_id:
                raise ValueError("Se requiere identificar quién elimina el cliente.")
            parameters["actor_id"] = actor_id
            if actor_id != CLIENT_BOSS_CREATOR:
                query += "WHERE node.created_by = $actor_id "
        query += (
            "WITH collect(node) AS matches "
            "FOREACH (node IN matches | DETACH DELETE node) "
            "RETURN size(matches) AS deleted"
        )
        if entity["label"] == "Cliente":
            query = (
                "MATCH (node:Cliente {id: $id}) "
                "OPTIONAL MATCH (advisor:Asesor)-[:RESPONSIBLE_FOR]->(node) "
                "WITH node, collect(advisor.id) AS responsible_ids "
                "WHERE $actor_id = 'boss' OR node.created_by = $actor_id "
                "OR $actor_id IN responsible_ids "
                "WITH collect(node) AS matches "
                "FOREACH (node IN matches | DETACH DELETE node) "
                "RETURN size(matches) AS deleted"
            )
        record = self._execute_write(query, parameters)
        deleted = record is not None and record["deleted"] > 0
        if deleted and advisor_has_user:
            self._execute_write(f"DROP USER {advisor_username}", fetch=False)
        return deleted

    def assign_client_to_advisor(self, client_id, advisor_id, actor_id):
        if not actor_id:
            raise ValueError("Se requiere identificar quién asigna el cliente.")
        query = (
            "MATCH (client:Cliente {id: $client_id}) "
            "MATCH (advisor:Asesor {id: $advisor_id}) "
        )
        parameters = {"client_id": client_id, "advisor_id": advisor_id}
        query += (
            "OPTIONAL MATCH (previous_advisor:Asesor)"
            "-[previous:RESPONSIBLE_FOR]->(client) "
            "WITH client, advisor, collect(previous) AS previous_relations, "
            "collect(previous_advisor.id) AS previous_advisor_ids "
        )
        if actor_id != CLIENT_BOSS_CREATOR:
            query += (
                "WHERE client.created_by = $actor_id "
                "OR $actor_id IN previous_advisor_ids "
            )
            parameters["actor_id"] = actor_id
        query += (
            "FOREACH (previous IN previous_relations | DELETE previous) "
            "MERGE (advisor)-[:RESPONSIBLE_FOR]->(client) "
            "RETURN client.id AS id"
        )
        record = self._execute_write(query, parameters)
        return record is not None

    def change_advisor_password(self, identifier, new_password):
        self._execute_write(
            f"SET PASSWORD FOR {self._format_username(identifier)} "
            f"TO {self._format_password(new_password)}",
            fetch=False,
        )

    @staticmethod
    def _format_username(identifier):
        username = MemgraphController._advisor_username(identifier)
        if username is None:
            raise ValueError("El ID del asesor no es válido para una cuenta de usuario.")
        return username

    @staticmethod
    def _advisor_username(identifier):
        if isinstance(identifier, str) and re.fullmatch(
            r"[A-Za-z][A-Za-z0-9_]*", identifier
        ):
            return identifier
        return None

    @staticmethod
    def _format_password(password):
        if not isinstance(password, str) or not password or not password.isprintable():
            raise ValueError("La contraseña debe contener caracteres imprimibles.")
        escaped = password.replace("\\", "\\\\").replace("'", "\\'")
        return f"'{escaped}'"

    def assign_property_to_advisor(self, property_id, advisor_id):
        query = (
            "MATCH (property:Propiedad {id: $property_id}) "
            "MATCH (advisor:Asesor {id: $advisor_id}) "
            "MERGE (advisor)-[:ASSIGNED_TO]->(property) "
            "RETURN property.id AS id"
        )
        record = self._execute_write(
            query, {"property_id": property_id, "advisor_id": advisor_id}
        )
        return record is not None

    def set_distance_between_properties(self, property1_id, property2_id, distance):
        if not math.isfinite(distance) or distance < 0:
            raise ValueError("La distancia debe ser un número finito no negativo.")
        if property1_id == property2_id:
            return False

        query = (
            "MATCH (p1:Propiedad {id: $property1_id}) "
            "MATCH (p2:Propiedad {id: $property2_id}) "
            "WHERE p1 <> p2 "
            "MERGE (p1)-[r:DISTANCE_TO]-(p2) "
            "SET r.distance = $distance "
            "RETURN r.distance AS distance"
        )
        record = self._execute_write(
            query,
            {
                "property1_id": property1_id,
                "property2_id": property2_id,
                "distance": distance,
            },
        )
        return record is not None

    def query_properties_within_radius(self, entity_id, radius):
        query = (
            "MATCH (p:Propiedad {id: $entity_id})"
            "-[r:DISTANCE_TO]-(other:Propiedad) "
            "WHERE r.distance <= $radius "
            "RETURN other.id AS id, other.nombre AS nombre, "
            "other.direccion AS direccion, "
            "other.precio AS precio, other.habitaciones AS habitaciones, "
            "other.baños AS baños, other.metros_cuadrados AS metros_cuadrados"
        )
        results = self._connection.execute_and_fetch(
            query, {"entity_id": entity_id, "radius": radius}
        )
        return [dict(record) for record in results]

    def find_shortest_property_path(self, start_id, end_id):
        property_records = self._connection.execute_and_fetch(
            "MATCH (p:Propiedad) RETURN p.id AS id"
        )
        property_ids = {record["id"] for record in property_records}
        if start_id not in property_ids or end_id not in property_ids:
            return None
        if start_id == end_id:
            return {"properties": [start_id], "distance": 0}

        query = (
            "MATCH (p1:Propiedad)-[r:DISTANCE_TO]-(p2:Propiedad) "
            "RETURN p1.id AS source_id, p2.id AS target_id, "
            "r.distance AS distance"
        )
        records = self._connection.execute_and_fetch(query)
        edges = (
            (record["source_id"], record["target_id"], record["distance"])
            for record in records
        )
        return find_shortest_path(start_id, end_id, edges)

    @staticmethod
    def _validate_properties(entity, properties, allow_missing_id=False):
        validate_properties(entity, properties, allow_missing_id)

    @staticmethod
    def _validate_entity(entity):
        validate_entity(entity)
