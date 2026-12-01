import unittest
from unittest.mock import patch

from controller_common import parse_optional_date
from controllers import ENTITY_TYPES, MemgraphController


class FakeConnection:
    def __init__(self, records=None, query_results=None):
        self.records = records or []
        self.query_results = query_results or {}
        self.query = ""
        self.parameters = None
        self.executed_queries = []
        self.fetched_queries = []
        self.database_dropped = False

    def execute_and_fetch(self, query, parameters=None):
        self.query = query
        self.parameters = parameters
        self.fetched_queries.append((query, parameters))
        return self.query_results.get(query, self.records)

    def execute(self, query, parameters=None):
        self.executed_queries.append((query, parameters))

    def drop_database(self):
        self.database_dropped = True


class MemgraphControllerTests(unittest.TestCase):
    def test_optional_follow_up_date_requires_iso_calendar_format(self):
        self.assertEqual(parse_optional_date("2026-03-15"), "2026-03-15")
        self.assertIsNone(parse_optional_date(""))
        with self.assertRaises(ValueError):
            parse_optional_date("20260315")

    def test_load_seed_executes_each_statement_from_workspace_file(self):
        connection = FakeConnection()

        MemgraphController(connection).load_seed_data()

        self.assertEqual(len(connection.executed_queries), 6)
        self.assertIn("CREATE CONSTRAINT", connection.executed_queries[0][0])
        self.assertIn("CREATE INDEX", connection.executed_queries[3][0])
        self.assertIn(
            "MERGE (c6)-[:INTERESTED_IN]->(p5)", connection.executed_queries[4][0]
        )
        self.assertNotIn("MATCH (n)", connection.executed_queries[4][0])
        self.assertIn("RETURN n, r, neighbor", connection.executed_queries[5][0])

    def test_drop_database_uses_gqlalchemy_drop_database(self):
        connection = FakeConnection()

        MemgraphController(connection).drop_database()

        self.assertTrue(connection.database_dropped)

    def test_initialize_schema_backfills_missing_property_names(self):
        connection = FakeConnection()

        MemgraphController(connection).initialize_schema()

        query, parameters = connection.executed_queries[0]
        self.assertIn("MATCH (node:Propiedad)", query)
        self.assertIn("SET node.nombre = coalesce(node.direccion, node.id)", query)
        self.assertEqual(parameters, {})

    def test_create_passes_values_as_query_parameters(self):
        connection = FakeConnection([{"id": "p1"}])
        controller = MemgraphController(connection)
        properties = {
            "id": "p1",
            "nombre": "Casa Cedro",
            "direccion": "Calle 1' RETURN node //",
            "precio": 100.0,
            "habitaciones": 2,
            "baños": 1,
            "metros_cuadrados": 80.0,
        }

        created = controller.create(ENTITY_TYPES[0], properties)

        self.assertTrue(created)
        self.assertNotIn("Calle 1", connection.query)
        self.assertEqual(connection.parameters, {"properties": properties})

    def test_create_advisor_issues_create_user_with_configured_password(self):
        connection = FakeConnection([{"id": "a1"}])
        controller = MemgraphController(connection, "default'pass")
        properties = {
            "id": "a1",
            "nombre": "Ana",
            "correo_electronico": "Ana@Mendoza.mx",
            "telefono": "555",
        }

        self.assertTrue(controller.create(ENTITY_TYPES[2], properties))

        self.assertEqual(
            connection.executed_queries[0][0],
            "CREATE USER a1 IDENTIFIED BY 'default\\'pass'",
        )
        self.assertIn("CREATE (node:Asesor)", connection.query)

    def test_create_advisor_rejects_invalid_username_before_cypher_execution(self):
        connection = FakeConnection()
        properties = {
            "id": "a1' RETURN true //",
            "nombre": "Ana",
            "correo_electronico": "Ana@Mendoza.mx",
            "telefono": "555",
        }

        with self.assertRaises(ValueError):
            MemgraphController(connection, "default-password").create(
                ENTITY_TYPES[2], properties
            )

        self.assertEqual(connection.executed_queries, [])
        self.assertEqual(connection.query, "")

    def test_get_latest_id_returns_highest_numeric_suffix(self):
        connection = FakeConnection(
            [{"id": "p9"}, {"id": "p12"}, {"id": "p2"}, {"id": "other"}]
        )

        latest_id = MemgraphController(connection).get_latest_id(ENTITY_TYPES[0])

        self.assertEqual(latest_id, 12)
        self.assertIn("MATCH (node:Propiedad)", connection.query)

    def test_create_for_advisor_assigns_property_to_existing_advisor(self):
        connection = FakeConnection([{"id": "p1"}])
        controller = MemgraphController(connection)
        properties = {
            "id": "p1",
            "nombre": "Casa Cedro",
            "direccion": "Calle 1",
            "precio": 100.0,
            "habitaciones": 2,
            "baños": 1,
            "metros_cuadrados": 80.0,
        }

        created = controller.create(ENTITY_TYPES[0], properties, advisor_id="a1")

        self.assertTrue(created)
        self.assertIn("MATCH (advisor:Asesor", connection.query)
        self.assertIn("CREATE (advisor)-[:ASSIGNED_TO]->(node)", connection.query)
        self.assertEqual(
            connection.parameters, {"advisor_id": "a1", "properties": properties}
        )

    def test_create_client_records_creator_and_responsible_advisor(self):
        connection = FakeConnection([{"id": "c1"}])
        properties = {
            "id": "c1",
            "nombre": "Nora",
            "correo_electronico": "nora@example.mx",
            "telefono": "555",
            "estado": "Nuevo",
            "notas": "",
            "proximo_seguimiento": None,
        }

        created = MemgraphController(connection).create(
            ENTITY_TYPES[1],
            properties,
            actor_id="a1",
            responsible_advisor_id="a1",
        )

        self.assertTrue(created)
        self.assertIn("node.created_by = $actor_id", connection.query)
        self.assertIn("CREATE (advisor)-[:RESPONSIBLE_FOR]->(node)", connection.query)
        self.assertEqual(
            connection.parameters,
            {
                "properties": properties,
                "actor_id": "a1",
                "responsible_advisor_id": "a1",
            },
        )

    def test_create_client_requires_creator(self):
        with self.assertRaises(ValueError):
            MemgraphController(FakeConnection()).create(
                ENTITY_TYPES[1], {"id": "c1"}
            )

    def test_create_generates_property_id_in_the_write_query(self):
        connection = FakeConnection([{"id": "pg1"}])
        properties = {
            "nombre": "Casa",
            "direccion": "Calle 1",
            "precio": 100.0,
            "habitaciones": 2,
            "baños": 1,
            "metros_cuadrados": 80.0,
        }

        self.assertTrue(MemgraphController(connection).create(ENTITY_TYPES[0], properties))

        self.assertIn("toString(id(node))", connection.query)
        self.assertEqual(connection.parameters, {"properties": properties, "id_prefix": "p"})

    def test_read_returns_records_for_selected_entity(self):
        connection = FakeConnection([{"properties": {"id": "c1", "nombre": "Ana"}}])
        controller = MemgraphController(connection)

        records = controller.read(ENTITY_TYPES[1], actor_id="boss")

        self.assertEqual(
            records,
            [
                {
                    "id": "c1",
                    "nombre": "Ana",
                    "estado": "Nuevo",
                    "notas": "",
                    "proximo_seguimiento": None,
                    "asesor_responsable": "Sin asignar",
                }
            ],
        )
        self.assertIn("MATCH (node:Cliente)", connection.query)

    def test_read_client_only_returns_records_created_by_advisor(self):
        connection = FakeConnection(
            [
                {
                    "properties": {
                        "id": "c1",
                        "nombre": "Ana",
                        "created_by": "a1",
                    },
                    "advisor_id": "a2",
                    "advisor_nombre": "Luis",
                }
            ]
        )

        records = MemgraphController(connection).read(
            ENTITY_TYPES[1], actor_id="a1"
        )

        self.assertEqual(
            records,
            [
                {
                    "id": "c1",
                    "nombre": "Ana",
                    "estado": "Nuevo",
                    "notas": "",
                    "proximo_seguimiento": None,
                    "asesor_responsable": "Luis (a2)",
                }
            ],
        )
        self.assertIn("node.created_by = $actor_id OR advisor.id = $actor_id", connection.query)
        self.assertIn(
            "OPTIONAL MATCH (advisor:Asesor)-[:RESPONSIBLE_FOR]->(node)",
            connection.query,
        )
        self.assertEqual(connection.parameters, {"actor_id": "a1"})

    def test_client_read_applies_search_pipeline_due_filter_and_sort(self):
        connection = FakeConnection([])

        MemgraphController(connection).read(
            ENTITY_TYPES[1],
            actor_id="a1",
            search="Ana",
            status="Nuevo",
            follow_up_due=True,
            sort_by="name",
        )

        self.assertIn("toLower(node.nombre) CONTAINS", connection.query)
        self.assertIn("node.estado = $status", connection.query)
        self.assertIn("node.proximo_seguimiento <= $today", connection.query)
        self.assertIn("ORDER BY toLower(node.nombre), node.id", connection.query)
        self.assertEqual(
            connection.parameters,
            {
                "actor_id": "a1",
                "search": "Ana",
                "status": "Nuevo",
                "today": connection.parameters["today"],
            },
        )

    def test_update_rejects_id_and_unknown_fields(self):
        controller = MemgraphController(FakeConnection())

        with self.assertRaises(ValueError):
            controller.update(ENTITY_TYPES[1], "c1", {"id": "c2"})

        with self.assertRaises(ValueError):
            controller.update(ENTITY_TYPES[1], "c1", {"unknown": "value"})

        with self.assertRaises(ValueError):
            controller.update(ENTITY_TYPES[1], "c1", {"estado": "Pendiente"})

    def test_update_client_is_scoped_to_creator(self):
        connection = FakeConnection([{"properties": {"id": "c1"}}])

        MemgraphController(connection).update(
            ENTITY_TYPES[1],
            "c1",
            {"nombre": "Nuevo"},
            actor_id="a1",
        )

        self.assertIn("node.created_by = $actor_id", connection.query)
        self.assertIn("OR advisor.id = $actor_id", connection.query)
        self.assertEqual(
            connection.parameters,
            {"id": "c1", "updates": {"nombre": "Nuevo"}, "actor_id": "a1"},
        )

    def test_advisor_property_read_and_update_are_scoped_to_assignment(self):
        connection = FakeConnection([{"properties": {"id": "p1"}}])
        controller = MemgraphController(connection)

        controller.read(ENTITY_TYPES[0], advisor_id="a1")
        self.assertIn("(advisor:Asesor {id: $advisor_id})-[:ASSIGNED_TO]", connection.query)
        self.assertEqual(connection.parameters, {"advisor_id": "a1"})

        controller.update(
            ENTITY_TYPES[0], "p1", {"precio": 200.0}, advisor_id="a1"
        )
        self.assertIn("(advisor:Asesor {id: $advisor_id})-[:ASSIGNED_TO]", connection.query)
        self.assertEqual(
            connection.parameters,
            {"id": "p1", "updates": {"precio": 200.0}, "advisor_id": "a1"},
        )

    def test_get_advisor_uses_parameterized_identifier(self):
        connection = FakeConnection([{"properties": {"id": "a1"}}])

        advisor = MemgraphController(connection).get_advisor("a1")

        self.assertEqual(advisor, {"id": "a1"})
        self.assertEqual(connection.parameters, {"id": "a1"})

    def test_delete_uses_id_parameter_and_reports_missing_records(self):
        connection = FakeConnection([{"deleted": 0}])
        controller = MemgraphController(connection)

        deleted = controller.delete(ENTITY_TYPES[0], "p' OR true //")

        self.assertFalse(deleted)
        self.assertNotIn("p' OR true", connection.query)
        self.assertEqual(connection.parameters, {"id": "p' OR true //"})

    def test_delete_client_is_scoped_to_creator(self):
        connection = FakeConnection([{"deleted": 0}])

        deleted = MemgraphController(connection).delete(
            ENTITY_TYPES[1], "c1", actor_id="a1"
        )

        self.assertFalse(deleted)
        self.assertIn("OR $actor_id IN responsible_ids", connection.query)
        self.assertEqual(connection.parameters, {"id": "c1", "actor_id": "a1"})

    def test_assign_client_replaces_responsible_advisor_and_checks_creator(self):
        connection = FakeConnection([{"id": "c1"}])

        assigned = MemgraphController(connection).assign_client_to_advisor(
            "c1", "a2", "a1"
        )

        self.assertTrue(assigned)
        self.assertIn("client.created_by = $actor_id", connection.query)
        self.assertIn("$actor_id IN previous_advisor_ids", connection.query)
        self.assertIn("collect(previous) AS previous_relations", connection.query)
        self.assertIn("MERGE (advisor)-[:RESPONSIBLE_FOR]->(client)", connection.query)
        self.assertEqual(
            connection.parameters,
            {"client_id": "c1", "advisor_id": "a2", "actor_id": "a1"},
        )

    def test_write_retries_memgraph_transient_conflicts(self):
        class TransientConflict(Exception):
            pass

        class ConflictOnceConnection(FakeConnection):
            def __init__(self):
                super().__init__([{"id": "p1"}])
                self.calls = 0

            def execute_and_fetch(self, query, parameters=None):
                self.calls += 1
                if self.calls == 1:
                    raise TransientConflict()
                return super().execute_and_fetch(query, parameters)

        connection = ConflictOnceConnection()
        with (
            patch("controllers._TRANSIENT_MEMGRAPH_ERRORS", (TransientConflict,)),
            patch("controllers.time.sleep"),
        ):
            result = MemgraphController(connection)._execute_write("CREATE ...")

        self.assertEqual(result, {"id": "p1"})
        self.assertEqual(connection.calls, 2)

    def test_entity_labels_are_allowlisted_before_query_interpolation(self):
        connection = FakeConnection()
        controller = MemgraphController(connection)
        invalid_entity = {
            **ENTITY_TYPES[0],
            "label": "Propiedad) MATCH (n) DETACH DELETE n //",
        }

        operations = (
            lambda: controller.create(invalid_entity, {}),
            lambda: controller.get_latest_id(invalid_entity),
            lambda: controller.read(invalid_entity),
            lambda: controller.update(invalid_entity, "p1", {"precio": 1}),
            lambda: controller.delete(invalid_entity, "p1"),
        )
        for operation in operations:
            with self.subTest(operation=operation):
                with self.assertRaises(ValueError):
                    operation()

        self.assertEqual(connection.query, "")

    def test_delete_legacy_numeric_advisor_without_user_account(self):
        connection = FakeConnection([{"deleted": 1}])

        deleted = MemgraphController(connection).delete(ENTITY_TYPES[2], 1)

        self.assertTrue(deleted)
        self.assertIn("MATCH (node:Asesor", connection.query)
        self.assertEqual(connection.parameters, {"id": 1})
        self.assertEqual(connection.executed_queries, [])

    def test_delete_advisor_with_non_username_id_does_not_run_user_command(self):
        connection = FakeConnection([{"deleted": 1}])

        deleted = MemgraphController(connection).delete(
            ENTITY_TYPES[2], "a' OR true //"
        )

        self.assertTrue(deleted)
        self.assertNotIn("a' OR true", connection.query)
        self.assertEqual(connection.parameters, {"id": "a' OR true //"})
        self.assertEqual(connection.executed_queries, [])

    def test_delete_seeded_advisor_without_user_account(self):
        connection = FakeConnection(
            [{"deleted": 1}],
            query_results={"SHOW USERS": []},
        )

        deleted = MemgraphController(connection).delete(ENTITY_TYPES[2], "a9003")

        self.assertTrue(deleted)
        self.assertEqual(connection.fetched_queries[0], ("SHOW USERS", None))
        self.assertEqual(connection.executed_queries, [])

    def test_delete_advisor_drops_user_after_deleting_node(self):
        connection = FakeConnection(
            [{"deleted": 1}],
            query_results={"SHOW USERS": [{"username": "a1"}]},
        )

        deleted = MemgraphController(connection).delete(ENTITY_TYPES[2], "a1")

        self.assertTrue(deleted)
        self.assertEqual(connection.fetched_queries[0], ("SHOW USERS", None))
        self.assertEqual(connection.executed_queries, [("DROP USER a1", {})])

    def test_change_advisor_password_escapes_password_and_validates_id(self):
        connection = FakeConnection()
        controller = MemgraphController(connection)

        controller.change_advisor_password("a1", "new'pass")

        self.assertEqual(
            connection.executed_queries,
            [("SET PASSWORD FOR a1 TO 'new\\'pass'", {})],
        )
        with self.assertRaises(ValueError):
            controller.change_advisor_password("a1' OR true //", "password")

    def test_set_distance_uses_property_ids_as_parameters(self):
        connection = FakeConnection([{"distance": 5.0}])
        controller = MemgraphController(connection)

        created = controller.set_distance_between_properties("p1", "p2", 5.0)

        self.assertTrue(created)
        self.assertIn("MATCH (p1:Propiedad", connection.query)
        self.assertIn("MATCH (p2:Propiedad", connection.query)
        self.assertIn("MERGE (p1)-[r:DISTANCE_TO]-(p2)", connection.query)
        self.assertNotIn("CREATE", connection.query)
        self.assertEqual(
            connection.parameters,
            {"property1_id": "p1", "property2_id": "p2", "distance": 5.0},
        )

    def test_property_assignment_links_existing_nodes(self):
        connection = FakeConnection([{"id": "p1"}])

        assigned = MemgraphController(connection).assign_property_to_advisor(
            "p1", "a1"
        )

        self.assertTrue(assigned)
        self.assertIn("MATCH (property:Propiedad", connection.query)
        self.assertIn("MATCH (advisor:Asesor", connection.query)
        self.assertIn("MERGE (advisor)-[:ASSIGNED_TO]->(property)", connection.query)
        self.assertEqual(
            connection.parameters, {"property_id": "p1", "advisor_id": "a1"}
        )

    def test_set_distance_returns_false_when_properties_do_not_exist(self):
        controller = MemgraphController(FakeConnection())

        self.assertFalse(
            controller.set_distance_between_properties("missing1", "missing2", 5)
        )

    def test_set_distance_rejects_negative_or_non_finite_values(self):
        controller = MemgraphController(FakeConnection())

        for distance in (-1, float("inf"), float("nan")):
            with self.subTest(distance=distance):
                with self.assertRaises(ValueError):
                    controller.set_distance_between_properties("p1", "p2", distance)

    def test_radius_query_uses_stored_distance_relationship(self):
        connection = FakeConnection(
            [{"id": "p2", "nombre": "Casa Palma", "direccion": "Calle 2"}]
        )
        controller = MemgraphController(connection)

        properties = controller.query_properties_within_radius("p1", 6.0)

        self.assertEqual(
            properties,
            [{"id": "p2", "nombre": "Casa Palma", "direccion": "Calle 2"}],
        )
        self.assertIn("-[r:DISTANCE_TO]-(other:Propiedad)", connection.query)
        self.assertIn("other.nombre AS nombre", connection.query)
        self.assertIn("r.distance <= $radius", connection.query)
        self.assertNotIn("distance(", connection.query)
        self.assertEqual(connection.parameters, {"entity_id": "p1", "radius": 6.0})

    def test_shortest_property_path_uses_total_distance(self):
        class PathConnection:
            def execute_and_fetch(self, query, parameters=None):
                if "RETURN p.id AS id" in query:
                    return [{"id": property_id} for property_id in ("p1", "p2", "p3")]
                return [
                    {"source_id": "p1", "target_id": "p2", "distance": 3},
                    {"source_id": "p1", "target_id": "p3", "distance": 1},
                    {"source_id": "p3", "target_id": "p2", "distance": 1},
                ]

        result = MemgraphController(PathConnection()).find_shortest_property_path(
            "p1", "p2"
        )

        self.assertEqual(result, {"properties": ["p1", "p3", "p2"], "distance": 2})

    def test_shortest_property_path_returns_none_when_unreachable(self):
        class PathConnection:
            def execute_and_fetch(self, query, parameters=None):
                if "RETURN p.id AS id" in query:
                    return [{"id": "p1"}, {"id": "p2"}]
                return []

        result = MemgraphController(PathConnection()).find_shortest_property_path(
            "p1", "p2"
        )

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
