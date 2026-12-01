import heapq
import math
from datetime import date


CLIENT_STATUSES = (
    "Nuevo",
    "Contactado",
    "Calificado",
    "Visita programada",
    "Negociación",
    "Ganado",
    "Perdido",
)


def parse_client_status(value):
    if value not in CLIENT_STATUSES:
        raise ValueError("Seleccione un estado válido para el cliente.")
    return value


def parse_optional_date(value):
    if not value:
        return None
    try:
        parsed_date = date.fromisoformat(value)
        if parsed_date.isoformat() != value:
            raise ValueError
        return parsed_date.isoformat()
    except ValueError as exc:
        raise ValueError("Use una fecha válida con formato AAAA-MM-DD.") from exc


ENTITY_TYPES = [
    {
        "label": "Propiedad",
        "id_prefix": "p",
        "singular": "propiedad",
        "plural": "propiedades",
        "fields": [
            {"name": "id", "prompt": "ID", "value_type": str},
            {"name": "nombre", "prompt": "Nombre", "value_type": str},
            {"name": "direccion", "prompt": "Dirección", "value_type": str},
            {"name": "precio", "prompt": "Precio", "value_type": float},
            {
                "name": "habitaciones",
                "prompt": "Número de habitaciones",
                "value_type": int,
            },
            {"name": "baños", "prompt": "Número de baños", "value_type": int},
            {
                "name": "metros_cuadrados",
                "prompt": "Metros cuadrados",
                "value_type": float,
            },
        ],
    },
    {
        "label": "Cliente",
        "id_prefix": "c",
        "singular": "cliente",
        "plural": "clientes",
        "fields": [
            {"name": "id", "prompt": "ID", "value_type": str},
            {"name": "nombre", "prompt": "Nombre", "value_type": str},
            {
                "name": "correo_electronico",
                "prompt": "Correo electrónico",
                "value_type": str,
            },
            {"name": "telefono", "prompt": "Teléfono", "value_type": str},
            {
                "name": "estado",
                "prompt": f"Estado ({', '.join(CLIENT_STATUSES)})",
                "value_type": parse_client_status,
                "default": "Nuevo",
            },
            {"name": "notas", "prompt": "Notas", "value_type": str, "default": ""},
            {
                "name": "proximo_seguimiento",
                "prompt": "Próximo seguimiento (AAAA-MM-DD; opcional)",
                "value_type": parse_optional_date,
                "default": None,
            },
        ],
    },
    {
        "label": "Asesor",
        "id_prefix": "a",
        "singular": "asesor",
        "plural": "asesores",
        "fields": [
            {"name": "id", "prompt": "ID", "value_type": str},
            {"name": "nombre", "prompt": "Nombre", "value_type": str},
            {
                "name": "correo_electronico",
                "prompt": "Correo electrónico",
                "value_type": str,
            },
            {"name": "telefono", "prompt": "Teléfono", "value_type": str},
        ],
    },
]

CLIENT_BOSS_CREATOR = "boss"


def find_shortest_path(start_id, end_id, edges):
    adjacency = {}
    for source_id, target_id, distance in edges:
        if distance is None or not math.isfinite(distance) or distance < 0:
            raise ValueError("Las relaciones deben tener una distancia válida.")
        adjacency.setdefault(source_id, []).append((target_id, distance))
        adjacency.setdefault(target_id, []).append((source_id, distance))

    distances = {start_id: 0}
    previous = {}
    queue = [(0, start_id)]
    while queue:
        current_distance, current_id = heapq.heappop(queue)
        if current_distance != distances[current_id]:
            continue
        if current_id == end_id:
            break
        for neighbor_id, edge_distance in adjacency.get(current_id, []):
            candidate_distance = current_distance + edge_distance
            if candidate_distance < distances.get(neighbor_id, float("inf")):
                distances[neighbor_id] = candidate_distance
                previous[neighbor_id] = current_id
                heapq.heappush(queue, (candidate_distance, neighbor_id))

    if end_id not in distances:
        return None

    path = [end_id]
    while path[-1] != start_id:
        path.append(previous[path[-1]])
    path.reverse()
    return {"properties": path, "distance": distances[end_id]}


def validate_properties(entity, properties, allow_missing_id=False):
    validate_entity(entity)
    expected_fields = {field["name"] for field in entity["fields"]}
    property_fields = set(properties)
    if allow_missing_id:
        expected_fields.discard("id")
    if property_fields != expected_fields and property_fields != expected_fields | {"id"}:
        raise ValueError(
            f"Los campos para {entity['singular']} no coinciden con el modelo."
        )
    validate_client_values(entity, properties)


def validate_updates(entity, updates):
    validate_entity(entity)
    allowed_fields = {
        field["name"] for field in entity["fields"] if field["name"] != "id"
    }
    if not updates or not updates.keys() <= allowed_fields:
        raise ValueError("Seleccione al menos un campo válido para actualizar.")
    validate_client_values(entity, updates)


def validate_client_values(entity, values):
    if entity["label"] != "Cliente":
        return
    if "estado" in values and values["estado"] not in CLIENT_STATUSES:
        raise ValueError("Seleccione un estado válido para el cliente.")
    if "notas" in values and not isinstance(values["notas"], str):
        raise ValueError("Las notas del cliente deben ser texto.")
    follow_up = values.get("proximo_seguimiento")
    if follow_up is not None:
        parse_optional_date(str(follow_up))


def validate_client_query(search, status, follow_up_due, sort_by):
    if search is not None and not isinstance(search, str):
        raise ValueError("El texto de búsqueda debe ser texto.")
    if status is not None and status not in CLIENT_STATUSES:
        raise ValueError("Seleccione un estado válido para el cliente.")
    if not isinstance(follow_up_due, bool):
        raise ValueError("El filtro de seguimiento debe ser verdadero o falso.")
    if sort_by not in {"id", "name", "follow_up"}:
        raise ValueError("Seleccione un criterio de orden válido.")


def validate_entity(entity):
    valid_labels = {entity_type["label"] for entity_type in ENTITY_TYPES}
    if not isinstance(entity, dict) or entity.get("label") not in valid_labels:
        raise ValueError("El tipo de entidad no es válido.")
