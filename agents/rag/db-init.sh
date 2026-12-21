# Entry point of the throwaway demo database (mounted into the pgvector image by scripts/run-rag.ps1).
# Starts a trust-auth cluster under /tmp and logs every statement, so `docker logs` is the server-side record.
set -e
install -d -o postgres /tmp/pg
if [ ! -f /tmp/pg/PG_VERSION ]; then
    gosu postgres initdb -D /tmp/pg --auth=trust >/dev/null
    echo 'host all all all trust' >> /tmp/pg/pg_hba.conf
fi
exec gosu postgres postgres -D /tmp/pg -c 'listen_addresses=*' -c log_statement=all
