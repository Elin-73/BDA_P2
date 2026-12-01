// Run as a Memgraph administrator. Replace example passwords before use.
// Community users can authenticate and use node/edge labels; Enterprise role
// privileges should be limited to the labels and operations listed below.

CREATE USER IF NOT EXISTS bda_app
IDENTIFIED BY 'replaceWithAMemgraphPassword';

CREATE USER IF NOT EXISTS bda_boss
IDENTIFIED BY 'replaceWithABossDatabasePassword';

CREATE ROLE IF NOT EXISTS bda_advisor;
CREATE ROLE IF NOT EXISTS bda_readonly;

GRANT ROLE bda_advisor TO bda_app;
GRANT ROLE bda_readonly TO bda_boss;
