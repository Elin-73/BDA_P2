import unittest
from unittest.mock import Mock, patch

from app_errors import RecoverableOperationError
from controllers import ENTITY_TYPES
from menu import ConsoleMenu
from menu_asesores import ConsoleMenu as AdvisorsMenu
from menu_clientes import ConsoleMenu as ClientsMenu
from menu_errors import RECOVERABLE_BACKEND_ERRORS
from menu_propiedades import ConsoleMenu as PropertiesMenu
from menu_relaciones import ConsoleMenu as RelationsMenu


class ConsoleMenuTests(unittest.TestCase):
    @patch("builtins.input", side_effect=["2", "2", "3", "0", "0", "0"])
    @patch("menu.getpass.getpass", return_value="secret")
    @patch("builtins.print")
    def test_read_action_uses_injected_operations(self, _print, _password, _input):
        operations = Mock()
        operations.read.return_value = []

        ConsoleMenu(operations, boss_password="secret").run()

        operations.read.assert_called_once_with(ENTITY_TYPES[1], actor_id="boss")

    @patch("builtins.input", side_effect=["1", "a1", "3", "3", "0", "0", "0"])
    @patch("menu.getpass.getpass", return_value="secret")
    @patch("builtins.print")
    def test_advisor_reads_only_assigned_properties(self, _print, _password, _input):
        operations = Mock()
        operations.get_advisor.return_value = {"id": "a1", "nombre": "Ana"}
        operations.read.return_value = []

        ConsoleMenu(
            operations,
            authenticate_advisor=lambda identifier, password: password == "secret",
        ).run()

        operations.read.assert_called_once_with(ENTITY_TYPES[0], advisor_id="a1")

    @patch("builtins.input", side_effect=["2", "0"])
    @patch("menu.getpass.getpass", return_value="wrong")
    @patch("builtins.print")
    def test_boss_menu_requires_env_password(self, _print, _password, _input):
        operations = Mock()

        ConsoleMenu(operations, boss_password="correct").run()

        operations.read.assert_not_called()
        operations.create.assert_not_called()

    @patch("builtins.input", side_effect=["2", "5", "0", "0"])
    @patch("menu.getpass.getpass", return_value="secret")
    @patch("builtins.print")
    def test_boss_can_load_seed_from_boss_menu(self, _print, _password, _input):
        operations = Mock()

        ConsoleMenu(operations, boss_password="secret").run()

        operations.load_seed_data.assert_called_once_with()

    @patch("builtins.input", side_effect=["2", "5", "5", "0", "0"])
    @patch("menu.getpass.getpass", return_value="secret")
    @patch("builtins.print")
    def test_seed_error_returns_to_boss_menu(self, print_mock, _password, _input):
        operations = Mock()
        operations.load_seed_data.side_effect = [
            RecoverableOperationError("el seed no está disponible"),
            None,
        ]

        ConsoleMenu(operations, boss_password="secret").run()

        self.assertEqual(operations.load_seed_data.call_count, 2)
        self.assertTrue(
            any(
                "el seed no está disponible" in call.args[0]
                for call in print_mock.call_args_list
            )
        )

    @patch(
        "builtins.input",
        side_effect=["2", "6", "memgraph.example:7687", "DROP", "YES", "0", "0"],
    )
    @patch("menu.getpass.getpass", return_value="secret")
    @patch("builtins.print")
    def test_boss_must_pass_all_three_drop_confirmations(
        self, _print, _password, _input
    ):
        operations = Mock()

        ConsoleMenu(
            operations,
            boss_password="secret",
            database_target="memgraph.example:7687",
        ).run()

        operations.drop_database.assert_called_once_with()

    def test_drop_is_cancelled_when_any_confirmation_does_not_match(self):
        inputs_by_failed_check = (
            ["2", "6", "wrong-target", "0", "0"],
            ["2", "6", "Memgraph", "wrong", "0", "0"],
            ["2", "6", "Memgraph", "DROP", "wrong", "0", "0"],
        )
        for inputs in inputs_by_failed_check:
            with self.subTest(inputs=inputs):
                operations = Mock()
                with (
                    patch("builtins.input", side_effect=inputs),
                    patch("menu.getpass.getpass", return_value="secret"),
                    patch("builtins.print"),
                ):
                    ConsoleMenu(operations, boss_password="secret").run()
                operations.drop_database.assert_not_called()

    @patch("builtins.input", side_effect=["1", "a1", "5", "6", "0", "0"])
    @patch("menu.getpass.getpass", return_value="secret")
    @patch("builtins.print")
    def test_advisor_cannot_access_boss_database_actions(
        self, _print, _password, _input
    ):
        operations = Mock()
        operations.get_advisor.return_value = {"id": "a1", "nombre": "Ana"}

        ConsoleMenu(
            operations,
            authenticate_advisor=lambda _identifier, _password: True,
        ).run()

        operations.load_seed_data.assert_not_called()
        operations.drop_database.assert_not_called()

    @patch("builtins.input", side_effect=["1", "a1", "0", "0"])
    @patch("menu.getpass.getpass", return_value="wrong")
    @patch("builtins.print")
    def test_advisor_menu_requires_account_password(self, _print, _password, _input):
        operations = Mock()
        operations.get_advisor.return_value = {"id": "a1", "nombre": "Ana"}

        ConsoleMenu(
            operations,
            authenticate_advisor=lambda _identifier, password: password == "correct",
        ).run()

        operations.read.assert_not_called()

    @patch("builtins.input", side_effect=["0"])
    @patch("builtins.print")
    def test_advisor_property_menu_does_not_offer_delete(self, print_mock, _input):
        operations = Mock()

        PropertiesMenu(operations, "advisor", "a1").run()

        displayed_options = [call.args[0] for call in print_mock.call_args_list]
        self.assertNotIn("Eliminar", displayed_options)

    @patch("builtins.input", side_effect=["1", "Ana", "555", "0"])
    @patch("builtins.print")
    def test_advisor_creation_generates_email_without_preallocating_id(
        self, _print, _input
    ):
        operations = Mock()
        operations.create.return_value = True

        AdvisorsMenu(operations).run()

        operations.create.assert_called_once_with(
            ENTITY_TYPES[2],
            {
                "nombre": "Ana",
                "telefono": "555",
                "correo_electronico": "Ana@Mendoza.mx",
            },
        )

    @patch(
        "builtins.input",
        side_effect=[
            "1", "Nora", "nora@example.mx", "555", "", "", "", "0"
        ],
    )
    @patch("builtins.print")
    def test_advisor_client_creation_records_creator_and_assigns_self(
        self, _print, _input
    ):
        operations = Mock()
        operations.create.return_value = True

        ClientsMenu(operations, "advisor", "a1").run()

        operations.create.assert_called_once_with(
            ENTITY_TYPES[1],
            {
                "nombre": "Nora",
                "correo_electronico": "nora@example.mx",
                "telefono": "555",
                "estado": "Nuevo",
                "notas": "",
                "proximo_seguimiento": None,
            },
            actor_id="a1",
            responsible_advisor_id="a1",
        )

    @patch(
        "builtins.input",
        side_effect=["1", "Casa Cedro", "Calle 1", "100", "2", "1", "80", "0"],
    )
    @patch("builtins.print")
    def test_property_creation_collects_name_without_preallocating_id(
        self, _print, _input
    ):
        operations = Mock()
        operations.create.return_value = True

        PropertiesMenu(operations).run()

        operations.create.assert_called_once_with(
            ENTITY_TYPES[0],
            {
                "nombre": "Casa Cedro",
                "direccion": "Calle 1",
                "precio": 100.0,
                "habitaciones": 2,
                "baños": 1,
                "metros_cuadrados": 80.0,
            },
        )

    @patch(
        "builtins.input",
        side_effect=["1", "Casa Cedro", "Calle 1", "no-es-precio", "0"],
    )
    @patch("builtins.print")
    def test_invalid_property_value_returns_to_menu_without_creating(
        self, print_mock, _input
    ):
        operations = Mock()

        PropertiesMenu(operations).run()

        operations.create.assert_not_called()
        self.assertTrue(
            any("Precio" in call.args[0] for call in print_mock.call_args_list)
        )

    def test_backend_error_returns_to_entity_menu_and_explains_cause(self):
        backend_error_types = RECOVERABLE_BACKEND_ERRORS
        if not backend_error_types:
            self.skipTest("No hay dependencias de backend instaladas para esta prueba.")
        backend_error = backend_error_types[0]("restricción de unicidad")
        operations = Mock()
        operations.read.side_effect = [backend_error, []]

        with (
            patch("builtins.input", side_effect=["3", "3", "0"]),
            patch("builtins.print") as print_mock,
        ):
            PropertiesMenu(operations).run()

        self.assertEqual(operations.read.call_count, 2)
        self.assertTrue(
            any(
                "restricción de unicidad" in call.args[0]
                for call in print_mock.call_args_list
            )
        )

    def test_unexpected_programming_error_is_not_silenced(self):
        operations = Mock()
        operations.read.side_effect = KeyError("fallo interno")

        with (
            patch("builtins.input", side_effect=["3"]),
            patch("builtins.print"),
            self.assertRaises(KeyError),
        ):
            PropertiesMenu(operations).run()

    @patch("builtins.input", side_effect=["5", "c1", "a2", "0"])
    @patch("builtins.print")
    def test_advisor_can_assign_responsible_advisor_to_own_client(
        self, _print, _input
    ):
        operations = Mock()
        operations.assign_client_to_advisor.return_value = True

        ClientsMenu(operations, "advisor", "a1").run()

        operations.assign_client_to_advisor.assert_called_once_with(
            "c1", "a2", "a1"
        )

    @patch("builtins.input", side_effect=["1", "p1", "a1", "0"])
    @patch("builtins.print")
    def test_relation_error_returns_to_relations_menu(
        self, print_mock, _input
    ):
        operations = Mock()
        operations.assign_property_to_advisor.side_effect = ValueError(
            "no existe la propiedad"
        )

        RelationsMenu(operations).run()

        operations.assign_property_to_advisor.assert_called_once_with("p1", "a1")
        self.assertTrue(
            any(
                "no existe la propiedad" in call.args[0]
                for call in print_mock.call_args_list
            )
        )

    @patch("builtins.input", side_effect=["6", "Ana", "Nuevo", "s", "1", "0"])
    @patch("builtins.print")
    def test_advisor_can_search_filter_and_sort_clients(self, _print, _input):
        operations = Mock()
        operations.read.return_value = [{"id": "c1", "nombre": "Ana"}]

        ClientsMenu(operations, "advisor", "a1").run()

        operations.read.assert_called_once_with(
            ENTITY_TYPES[1],
            actor_id="a1",
            search="Ana",
            status="Nuevo",
            follow_up_due=True,
            sort_by="name",
        )

    @patch("builtins.input", side_effect=["1", "a1", "4", "0", "0"])
    @patch("menu.getpass.getpass", side_effect=["current", "new_password", "new_password"])
    @patch("builtins.print")
    def test_advisor_can_change_own_password(self, _print, _password, _input):
        operations = Mock()
        operations.get_advisor.return_value = {"id": "a1", "nombre": "Ana"}

        ConsoleMenu(
            operations,
            authenticate_advisor=lambda identifier, password: password == "current",
        ).run()

        operations.change_advisor_password.assert_called_once_with(
            "a1", "new_password"
        )


if __name__ == "__main__":
    unittest.main()
