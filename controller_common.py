import heapq
import math


ENTITY_TYPES = [
    {
        "label": "Propiedad",
        "id_prefix": "p",
        "singular": "propiedad",
        "plural": "propiedades",
        "fields": [
            {"name": "id", "prompt": "ID", "value_type": str},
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


def validate_properties(entity, properties):
    validate_entity(entity)
    expected_fields = {field["name"] for field in entity["fields"]}
    if properties.keys() != expected_fields:
        raise ValueError(
            f"Los campos para {entity['singular']} no coinciden con el modelo."
        )


def validate_entity(entity):
    valid_labels = {entity_type["label"] for entity_type in ENTITY_TYPES}
    if not isinstance(entity, dict) or entity.get("label") not in valid_labels:
        raise ValueError("El tipo de entidad no es válido.")
