import os
from contextlib import closing
from pathlib import Path

import psycopg2
from dotenv import load_dotenv


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    postgres_url = os.getenv("POSTGRES_URL")
    if not postgres_url:
        raise RuntimeError("Falta la variable de entorno requerida 'POSTGRES_URL'.")
    with closing(psycopg2.connect(postgres_url)) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT VERSION()")
            version = cursor.fetchone()[0]
            print(version)


if __name__ == "__main__":
    main()