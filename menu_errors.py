from app_errors import RecoverableOperationError


_gqlalchemy_errors = ()
try:
    from gqlalchemy.exceptions import GQLAlchemyError
except ModuleNotFoundError as error:
    if error.name != "gqlalchemy":
        raise
else:
    _gqlalchemy_errors = (GQLAlchemyError,)

_postgres_errors = ()
try:
    import psycopg2
except ModuleNotFoundError as error:
    if error.name != "psycopg2":
        raise
else:
    _postgres_errors = (psycopg2.Error,)

RECOVERABLE_BACKEND_ERRORS = _gqlalchemy_errors + _postgres_errors
RECOVERABLE_MENU_ERRORS = (
    ValueError,
    OverflowError,
    RecoverableOperationError,
    *_gqlalchemy_errors,
    *_postgres_errors,
)


def run_menu_action(action):
    try:
        action()
    except RECOVERABLE_MENU_ERRORS as error:
        _report_error(error)


def _report_error(error):
    detail = _error_detail(error)
    if isinstance(error, (ValueError, OverflowError)):
        print(
            f"Entrada o datos inválidos: {detail}. "
            "La acción se canceló; revise el dato e inténtelo de nuevo."
        )
    elif isinstance(error, RecoverableOperationError):
        print(
            f"No se pudo completar la operación: {detail}. "
            "La acción se canceló; puede continuar desde este menú."
        )
    elif _gqlalchemy_errors and isinstance(error, _gqlalchemy_errors):
        print(
            f"Error de Memgraph: {detail}. "
            "La base de datos rechazó la operación y no se completó; "
            "revise los datos o la conexión."
        )
    else:
        print(
            f"Error de PostgreSQL: {detail}. "
            "La base de datos rechazó la operación y no se completó; "
            "revise los datos o la conexión."
        )


def _error_detail(error):
    diagnostic = getattr(getattr(error, "diag", None), "message_primary", None)
    detail = diagnostic or getattr(error, "message", None) or str(error)
    return str(detail).strip().splitlines()[0][:300] or "sin detalle del sistema"
