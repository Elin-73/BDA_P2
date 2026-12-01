import os
import sys
import types
import unittest
from unittest.mock import Mock, patch

import main


class MainConfigurationTests(unittest.TestCase):
    @patch.dict(
        os.environ,
        {
            "MEMGRAPH_HOST": "db-host",
            "MEMGRAPH_PORT": "7687",
            "MEMGRAPH_USERNAME": "db-user",
            "MEMGRAPH_PASSWORD": "db-password",
            "BOSS_PASSWORD": "boss-password",
            "ASESOR_DEFAULT_PASSWORD": "advisor-default",
        },
    )
    def test_database_and_boss_use_separate_passwords(self):
        gqlalchemy = types.ModuleType("gqlalchemy")
        gqlalchemy.Memgraph = Mock(return_value=object())
        gqlalchemy.__path__ = []
        exceptions = types.ModuleType("gqlalchemy.exceptions")
        exceptions.GQLAlchemyWaitForConnectionError = type(
            "GQLAlchemyWaitForConnectionError", (Exception,), {}
        )
        controller = Mock()
        menu = Mock()

        with (
            patch.dict(
                sys.modules,
                {
                    "gqlalchemy": gqlalchemy,
                    "gqlalchemy.exceptions": exceptions,
                },
            ),
            patch.object(main, "load_dotenv"),
            patch.object(main, "MemgraphController", return_value=controller),
            patch.object(main, "ConsoleMenu", menu),
            patch("builtins.input", return_value="1"),
            patch("builtins.print"),
        ):
            main.main()

        gqlalchemy.Memgraph.assert_called_once_with(
            "db-host",
            7687,
            "db-user",
            "db-password",
            encrypted=True,
        )
        controller.initialize_schema.assert_called_once_with()
        menu.assert_called_once()
        self.assertEqual(menu.call_args.kwargs["boss_password"], "boss-password")
        self.assertEqual(
            menu.call_args.kwargs["database_target"],
            "db-host:7687",
        )
        self.assertNotEqual(
            gqlalchemy.Memgraph.call_args.args[3],
            menu.call_args.kwargs["boss_password"],
        )

    @patch.dict(
        os.environ,
        {
            "POSTGRES_URL": (
                "postgres://db-user:db-password@db-host:12930/defaultdb"
                "?sslmode=require"
            ),
            "BOSS_PASSWORD": "boss-password",
            "ASESOR_DEFAULT_PASSWORD": "advisor-default",
        },
    )
    def test_postgres_backend_initializes_schema_and_uses_application_auth(self):
        psycopg2 = types.ModuleType("psycopg2")
        connection = object()
        psycopg2.connect = Mock(return_value=connection)
        controller = Mock()
        menu = Mock()

        with (
            patch.dict(sys.modules, {"psycopg2": psycopg2}),
            patch.object(main, "load_dotenv"),
            patch.object(main, "PostgresController", return_value=controller),
            patch.object(main, "ConsoleMenu", menu),
            patch("builtins.input", return_value="2"),
            patch("builtins.print"),
        ):
            main.main()

        psycopg2.connect.assert_called_once_with(
            "postgres://db-user:db-password@db-host:12930/defaultdb?sslmode=require"
        )
        controller.initialize_schema.assert_called_once_with()
        menu.assert_called_once()
        self.assertIs(
            menu.call_args.kwargs["authenticate_advisor"],
            controller.authenticate_advisor,
        )
        self.assertEqual(
            menu.call_args.kwargs["database_target"],
            "db-host:12930/defaultdb",
        )

    def test_database_menu_retries_invalid_choice_and_can_select_postgres(self):
        with (
            patch("builtins.input", side_effect=["invalid", "2"]),
            patch("builtins.print"),
        ):
            self.assertEqual(main.choose_database(), "postgres")

    def test_database_menu_can_exit_before_connecting(self):
        with (
            patch("builtins.input", return_value="0"),
            patch("builtins.print"),
        ):
            self.assertIsNone(main.choose_database())


if __name__ == "__main__":
    unittest.main()
