import os
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

from controllers import MemgraphController
from menu import ConsoleMenu
from postgres_controller import PostgresController


def required_env(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Falta la variable de entorno requerida '{name}'.")
    return value


def choose_database():
    while True:
        print("\nSeleccione la base de datos:")
        print("1. Memgraph")
        print("2. PostgreSQL")
        print("0. Salir")
        choice = input("Opción: ").strip()
        if choice == "1":
            return "memgraph"
        if choice == "2":
            return "postgres"
        if choice == "0":
            return None
        print("Opción inválida. Intente de nuevo.")


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    backend = choose_database()
    if backend is None:
        print("Hasta luego.")
        return
    advisor_default_password = required_env("ASESOR_DEFAULT_PASSWORD")

    if backend == "memgraph":
        try:
            from gqlalchemy import Memgraph
            from gqlalchemy.exceptions import GQLAlchemyWaitForConnectionError
        except ModuleNotFoundError as exc:
            if exc.name != "gqlalchemy":
                raise
            raise RuntimeError(
                "Falta la dependencia 'gqlalchemy'. Instálala con: "
                "python -m pip install -r requirements.txt"
            ) from exc

        try:
            port = int(required_env("MEMGRAPH_PORT"))
        except ValueError as exc:
            raise RuntimeError("La variable MEMGRAPH_PORT debe ser un entero.") from exc

        host = required_env("MEMGRAPH_HOST")
        connection = Memgraph(
            host,
            port,
            required_env("MEMGRAPH_USERNAME"),
            required_env("MEMGRAPH_PASSWORD"),
            encrypted=True,
        )
        operations = MemgraphController(connection, advisor_default_password)
        operations.initialize_schema()

        def authenticate_advisor(identifier, password):
            try:
                Memgraph(
                    host,
                    port,
                    identifier,
                    password,
                    encrypted=True,
                )
            except GQLAlchemyWaitForConnectionError:
                return False
            return True

        database_target = f"{host}:{port}"
        print("Conexión a Memgraph configurada.")
    elif backend == "postgres":
        try:
            import psycopg2
        except ModuleNotFoundError as exc:
            if exc.name != "psycopg2":
                raise
            raise RuntimeError(
                "Falta la dependencia 'psycopg2'. Instálala con: "
                "python -m pip install -r requirements.txt"
            ) from exc

        postgres_url = required_env("POSTGRES_URL")
        connection = psycopg2.connect(postgres_url)
        operations = PostgresController(connection, advisor_default_password)
        operations.initialize_schema()
        authenticate_advisor = operations.authenticate_advisor
        parsed_url = urlsplit(postgres_url)
        database_target = parsed_url.hostname or "PostgreSQL"
        if parsed_url.port is not None:
            database_target += f":{parsed_url.port}"
        if parsed_url.path.strip("/"):
            database_target += f"/{parsed_url.path.strip('/')}"
        print("Conexión a PostgreSQL configurada.")

    ConsoleMenu(
        operations,
        boss_password=required_env("BOSS_PASSWORD"),
        authenticate_advisor=authenticate_advisor,
        database_target=database_target,
    ).run()


if __name__ == "__main__":
    main()