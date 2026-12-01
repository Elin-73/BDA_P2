import unittest
from types import SimpleNamespace

from controllers import ENTITY_TYPES
from postgres_controller import PostgresController


class FakeCursor:
    def __init__(self, connection):
        self.connection = connection
        self.results = []
        self.description = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, query, parameters=None):
        self.connection.executed_queries.append((query, parameters))
        self.results, columns = (
            self.connection.responses.pop(0)
            if self.connection.responses
            else ([], [])
        )
        self.description = [SimpleNamespace(name=column) for column in columns]

    def executemany(self, query, parameters):
        self.connection.executed_queries.append((query, parameters))

    def fetchone(self):
        return self.results.pop(0) if self.results else None

    def fetchall(self):
        results, self.results = self.results, []
        return results


class FakeConnection:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.executed_queries = []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def cursor(self):
        return FakeCursor(self)


class PostgresControllerTests(unittest.TestCase):
    def test_initialize_schema_creates_entities_and_relationship_tables(self):
        connection = FakeConnection()

        PostgresController(connection).initialize_schema()

        statements = [query for query, _ in connection.executed_queries]
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS asesores" in q for q in statements))
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS property_assignments" in q for q in statements))
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS property_distances" in q for q in statements))
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS client_interests" in q for q in statements))
        self.assertTrue(any("ADD COLUMN IF NOT EXISTS nombre" in q for q in statements))
        self.assertTrue(any("ADD COLUMN IF NOT EXISTS estado" in q for q in statements))
        self.assertTrue(any("ADD COLUMN IF NOT EXISTS notas" in q for q in statements))
        self.assertTrue(any("CREATE TABLE IF NOT EXISTS entity_id_counters" in q for q in statements))
        self.assertTrue(any("UPDATE propiedades SET nombre = direccion" in q for q in statements))
        self.assertTrue(any("ALTER COLUMN nombre SET NOT NULL" in q for q in statements))

    def test_create_parameterizes_property_values(self):
        connection = FakeConnection([([("p1",)], ["id"])])
        controller = PostgresController(connection)
        properties = {
            "id": "p1",
            "nombre": "Casa Cedro",
            "direccion": "Calle 1''); DROP TABLE propiedades; --",
            "precio": 100.0,
            "habitaciones": 2,
            "baños": 1,
            "metros_cuadrados": 80.0,
        }

        self.assertTrue(controller.create(ENTITY_TYPES[0], properties))

        query, parameters = connection.executed_queries[0]
        self.assertIn("INSERT INTO propiedades", query)
        self.assertIn("nombre", query)
        self.assertNotIn(properties["direccion"], query)
        self.assertIn(properties["nombre"], parameters)
        self.assertIn(properties["direccion"], parameters)

    def test_create_rejects_invalid_entity_and_fields_before_database_access(self):
        connection = FakeConnection()
        controller = PostgresController(connection)
        invalid_entity = {**ENTITY_TYPES[0], "label": "Unknown"}

        with self.assertRaises(ValueError):
            controller.create(invalid_entity, {})
        with self.assertRaises(ValueError):
            controller.create(ENTITY_TYPES[0], {"id": "p1"})

        self.assertEqual(connection.executed_queries, [])

    def test_new_advisor_password_is_hashed(self):
        connection = FakeConnection([([("a1",)], ["id"])])
        password = "initial-password"
        controller = PostgresController(connection, password)
        properties = {
            "id": "a1",
            "nombre": "Ana",
            "correo_electronico": "ana@example.mx",
            "telefono": "555",
        }

        self.assertTrue(controller.create(ENTITY_TYPES[2], properties))

        query, parameters = connection.executed_queries[0]
        self.assertIn("password_hash", query)
        stored_hash = parameters[-1]
        self.assertNotEqual(stored_hash, password)
        self.assertTrue(controller._verify_password(password, stored_hash))
        self.assertFalse(controller._verify_password("wrong", stored_hash))

    def test_seed_advisors_receive_independently_salted_password_hashes(self):
        connection = FakeConnection()
        controller = PostgresController(connection, "initial-password")

        controller.load_seed_data()

        advisors = connection.executed_queries[0][1]
        stored_hashes = [advisor[-1] for advisor in advisors]
        self.assertEqual(len(stored_hashes), 3)
        self.assertEqual(len(set(stored_hashes)), 3)
        self.assertTrue(
            all(
                controller._verify_password("initial-password", password_hash)
                for password_hash in stored_hashes
            )
        )

    def test_client_read_is_scoped_to_creator_or_assignee_and_hides_creator_id(self):
        connection = FakeConnection(
            [
                (
                    [
                        (
                            "c1",
                            "Nora",
                            "nora@example.mx",
                            "555",
                            "Nuevo",
                            "",
                            None,
                            "Luis (a2)",
                        )
                    ],
                    [
                        "id",
                        "nombre",
                        "correo_electronico",
                        "telefono",
                        "estado",
                        "notas",
                        "proximo_seguimiento",
                        "asesor_responsable",
                    ],
                )
            ]
        )

        clients = PostgresController(connection).read(
            ENTITY_TYPES[1], actor_id="a1"
        )

        self.assertEqual(
            clients,
            [
                {
                    "id": "c1",
                    "nombre": "Nora",
                    "correo_electronico": "nora@example.mx",
                    "telefono": "555",
                    "estado": "Nuevo",
                    "notas": "",
                    "proximo_seguimiento": None,
                    "asesor_responsable": "Luis (a2)",
                }
            ],
        )
        query, parameters = connection.executed_queries[0]
        self.assertIn("node.created_by = %s OR node.responsible_advisor_id = %s", query)
        self.assertEqual(parameters, ("a1", "a1"))

    def test_client_read_applies_search_pipeline_due_filter_and_sort(self):
        connection = FakeConnection()

        PostgresController(connection).read(
            ENTITY_TYPES[1],
            actor_id="a1",
            search="Ana",
            status="Nuevo",
            follow_up_due=True,
            sort_by="name",
        )

        query, parameters = connection.executed_queries[0]
        self.assertIn("node.nombre ILIKE %s", query)
        self.assertIn("node.estado = %s", query)
        self.assertIn("node.proximo_seguimiento <= CURRENT_DATE", query)
        self.assertIn("ORDER BY LOWER(node.nombre), node.id", query)
        self.assertEqual(parameters, ("a1", "a1", "%Ana%", "%Ana%", "%Ana%", "Nuevo"))

    def test_create_client_allocates_id_and_inserts_inside_write_transaction(self):
        connection = FakeConnection(
            [
                ([(1,)], ["?"]),
                ([("c2",)], ["id"]),
            ]
        )

        created = PostgresController(connection).create(
            ENTITY_TYPES[1],
            {
                "nombre": "Nora",
                "correo_electronico": "nora@example.mx",
                "telefono": "555",
                "estado": "Nuevo",
                "notas": "",
                "proximo_seguimiento": None,
            },
            actor_id="boss",
        )

        self.assertTrue(created)
        self.assertIn("INSERT INTO entity_id_counters", connection.executed_queries[0][0])
        self.assertIn("INSERT INTO clientes", connection.executed_queries[1][0])
        self.assertIn("proximo_seguimiento", connection.executed_queries[1][0])
        self.assertEqual(connection.executed_queries[1][1][0], "c1")

    def test_client_mutations_allow_creator_or_current_responsible_advisor(self):
        connection = FakeConnection()
        controller = PostgresController(connection)

        controller.update(
            ENTITY_TYPES[1],
            "c1",
            {"estado": "Contactado"},
            actor_id="a1",
        )
        controller.delete(ENTITY_TYPES[1], "c1", actor_id="a1")
        controller.assign_client_to_advisor("c1", "a2", "a1")

        update_query, update_parameters = connection.executed_queries[0]
        delete_query, delete_parameters = connection.executed_queries[1]
        assign_query, assign_parameters = connection.executed_queries[2]
        self.assertIn(
            "node.created_by = %s OR node.responsible_advisor_id = %s",
            update_query,
        )
        self.assertEqual(update_parameters, ["Contactado", "c1", "a1", "a1"])
        self.assertIn(
            "created_by = %s OR responsible_advisor_id = %s",
            delete_query,
        )
        self.assertEqual(delete_parameters, ["c1", "a1", "a1"])
        self.assertIn(
            "client.created_by = %s OR client.responsible_advisor_id = %s",
            assign_query,
        )
        self.assertEqual(assign_parameters, ["c1", "a2", "a1", "a1"])

    def test_distance_is_stored_in_canonical_order(self):
        connection = FakeConnection(
            [
                ([("p1",), ("p2",)], ["id"]),
                ([], []),
            ]
        )

        self.assertTrue(
            PostgresController(connection).set_distance_between_properties(
                "p2", "p1", 5.0
            )
        )

        _, parameters = connection.executed_queries[1]
        self.assertEqual(parameters, ("p1", "p2", 5.0))

    def test_shortest_path_uses_total_edge_distance(self):
        connection = FakeConnection(
            [
                ([("p1",), ("p2",), ("p3",)], ["id"]),
                (
                    [("p1", "p2", 3), ("p1", "p3", 1), ("p3", "p2", 1)],
                    ["property_id_1", "property_id_2", "distance"],
                ),
            ]
        )

        result = PostgresController(connection).find_shortest_property_path(
            "p1", "p2"
        )

        self.assertEqual(result, {"properties": ["p1", "p3", "p2"], "distance": 2})


if __name__ == "__main__":
    unittest.main()
