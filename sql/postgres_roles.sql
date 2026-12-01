-- Run this file once as a PostgreSQL administrator after initialize_schema()
-- has created the application tables. Replace the placeholder passwords
-- before executing this file in a real environment.

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bda_p2_app') THEN
        CREATE ROLE bda_p2_app LOGIN PASSWORD 'replaceWithAPostgresPassword';
    ELSE
        ALTER ROLE bda_p2_app LOGIN PASSWORD 'replaceWithAPostgresPassword';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bda_p2_readonly') THEN
        CREATE ROLE bda_p2_readonly LOGIN PASSWORD 'replaceWithAReadonlyPassword';
    ELSE
        ALTER ROLE bda_p2_readonly LOGIN PASSWORD 'replaceWithAReadonlyPassword';
    END IF;
END
$$;

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bda_p2_app, bda_p2_readonly;

GRANT USAGE ON SCHEMA public TO bda_p2_app, bda_p2_readonly;

GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE
    asesores,
    propiedades,
    clientes,
    entity_id_counters,
    property_assignments,
    property_distances,
    client_interests
TO bda_p2_app;

GRANT SELECT ON TABLE
    asesores,
    propiedades,
    clientes,
    entity_id_counters,
    property_assignments,
    property_distances,
    client_interests
TO bda_p2_readonly;

ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO bda_p2_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
    GRANT SELECT ON TABLES TO bda_p2_readonly;
