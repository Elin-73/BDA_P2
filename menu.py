import getpass
import hmac

from menu_asesores import ConsoleMenu as AdvisorsMenu
from menu_clientes import ConsoleMenu as ClientsMenu
from menu_propiedades import ConsoleMenu as PropertiesMenu
from menu_relaciones import ConsoleMenu as RelationsMenu
from menu_errors import run_menu_action
#Existen 4 tipos de menus, aquí solo los importo como su propia variable

class ConsoleMenu:
    def __init__(
        self,
        operations,
        boss_password=None,
        authenticate_advisor=None,
        database_target="Memgraph",
    ):
        self._operations = operations
        self._boss_password = boss_password
        self._authenticate_advisor = authenticate_advisor
        self._database_target = database_target
        #El menú de consola se inicia como objeto con estos parámetros.
    def run(self):
        print("¡Bienvenido al portal de la Inmobiliaria Mendoza!")
        while True:
            print("\nSeleccione su tipo de usuario:")
            print("1. Asesor")
            print("2. Jefe / Captador")
            print("0. Salir")
            role = input("Opción: ").strip()
            #Aquí pedimos el rol del usuario y le pediremos contraseaña, el ID igual si es asesor.
            if role == "0":
                print("Hasta luego.")
                return
            if role == "1":
                run_menu_action(self._run_advisor_menu)
            elif role == "2":
                run_menu_action(self._run_boss_login)
            else:
                print("Opción inválida. Intente de nuevo.")

    def _run_boss_login(self):
        password = getpass.getpass("Contraseña: ")
        if self._boss_password is not None and hmac.compare_digest(
            password, self._boss_password
        ):
            self._run_boss_menu()
        else:
            print("Contraseña incorrecta.")

    def _run_advisor_menu(self):
        advisor_id = input("ID del asesor: ").strip()
        advisor = self._operations.get_advisor(advisor_id)
        if advisor is None:
            print(f"No se encontró asesor con ID {advisor_id}.")
            return
        #Verificamos la identidad del asesor.
        password = getpass.getpass("Contraseña: ")
        if (
            self._authenticate_advisor is None
            or not self._authenticate_advisor(advisor_id, password)
        ):
            print("No se pudo iniciar sesión. Verifique la contraseña y la conexión.")
            return

        while True:
            print(f"\nMenú de Asesor: {advisor.get('nombre', advisor_id)}")
            print("1. Mi perfil")
            print("2. Clientes")
            print("3. Mis propiedades asignadas")
            print("4. Cambiar mi contraseña")
            print("0. Cerrar sesión")
            choice = input("Opción: ").strip()
            if choice == "0":
                return
            if choice == "1":
                run_menu_action(
                    lambda: AdvisorsMenu(
                        self._operations, "advisor", advisor_id
                    ).run()
                )
            elif choice == "2":
                run_menu_action(
                    lambda: ClientsMenu(
                        self._operations, "advisor", advisor_id
                    ).run()
                )
            elif choice == "3":
                run_menu_action(
                    lambda: PropertiesMenu(
                        self._operations, "advisor", advisor_id
                    ).run()
                )
            elif choice == "4":
                run_menu_action(
                    lambda: self._change_advisor_password(advisor_id)
                )
            else:
                print("Opción inválida. Intente de nuevo.")

    def _change_advisor_password(self, advisor_id):
        new_password = getpass.getpass("Nueva contraseña: ")
        confirmation = getpass.getpass("Confirme la nueva contraseña: ")
        if not new_password or not new_password.replace("_", "").isalnum():
            print("La contraseña debe contener letras, números o guiones bajos.")
            return
        if new_password != confirmation:
            print("Las contraseñas no coinciden.")
            return
        self._operations.change_advisor_password(advisor_id, new_password)
        print("Contraseña actualizada correctamente.")

    def _run_boss_menu(self):
        while True:
            print("\nMenú de Jefe / Captador:")
            print("1. Asesores")
            print("2. Clientes")
            print("3. Propiedades")
            print("4. Relaciones")
            print("5. Cargar seed de ejemplo")
            print("6. Vaciar todos los datos")
            print("0. Cerrar sesión")
            choice = input("Opción: ").strip()
            if choice == "0":
                return
            if choice == "1":
                run_menu_action(lambda: AdvisorsMenu(self._operations).run())
            elif choice == "2":
                run_menu_action(lambda: ClientsMenu(self._operations).run())
            elif choice == "3":
                run_menu_action(lambda: PropertiesMenu(self._operations).run())
            elif choice == "4":
                run_menu_action(lambda: RelationsMenu(self._operations).run())
            elif choice == "5":
                run_menu_action(self._load_seed_data)
            elif choice == "6":
                run_menu_action(self._drop_database)
            else:
                print("Opción inválida. Intente de nuevo.")

    def _load_seed_data(self):
        self._operations.load_seed_data()
        print("Datos de ejemplo cargados correctamente.")

    def _drop_database(self):
        print(
            "Esto eliminará todos los nodos y relaciones; "
            "las restricciones y los índices se conservarán."
        )
        confirmations = (
            (
                f"Escriba {self._database_target} para confirmar el destino: ",
                self._database_target,
            ),
            ("Escriba DROP para confirmar el borrado: ", "DROP"),
            ("Confirmación final; escriba YES: ", "YES"),
        )
        for prompt, expected in confirmations:
            if input(prompt).strip() != expected:
                print("Operación cancelada.")
                return
        self._operations.drop_database()
        print("Se eliminaron todos los nodos y relaciones.")
