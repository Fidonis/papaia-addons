#!/bin/sh
# Prepares the audit delivery of espocrm-mcp on every start of the add-on
# (service espocrm-mcp-audit-init).
#
# 1. The state folder (/var/lib/espocrm-mcp in espocrm-mcp): the kit's audit
#    writer keeps its outbox there (audit/outbox.sqlite3, rows not yet
#    acknowledged and the source_seq counter) and creates the audit folder
#    itself. The folder is handed to the account espocrm-mcp runs as, mode
#    0700. Its content is never touched.
# 2. The client certificate of the audit source mcp-espocrm: the core writes
#    client.crt, client.key (mode 0600) and ca.crt, its ingest CA, into its
#    folder infra/audit/clients/mcp-espocrm, owned by root or by the account
#    that owns its configuration, whichever ran papaia-ctl. This step runs as
#    root with DAC_OVERRIDE, so it reads the key whoever owns it, and with
#    CHOWN, so the copy belongs to the account of espocrm-mcp. espocrm-mcp
#    gets all three files or none: a name that is missing, a link or no regular
#    file leaves no copy, and the old copy goes, since a replaced certificate no
#    longer counts at papaia-audit. The set is staged in a folder of its own and
#    renamed into place, so a running server never reads half of it.
#
# The step itself never stops the start. Without the certificate it leaves no
# copy; espocrm-mcp starts all the same, keeps its audit rows in the outbox and
# delivers them once the core issued the certificate (papaia-ctl audit cert
# mcp-espocrm) and the next start of the add-on copied it.
#
# Usage: prepare.sh <source folder> <target folder> <state folder> <uid:gid>
set -eu

copy_client() { # source target owner
    rm -rf "$2.new"
    for name in ca.crt client.crt client.key; do
        if [ -L "$1/$name" ] || [ ! -f "$1/$name" ]; then
            rm -rf "$2"
            return 1
        fi
    done
    if ! { mkdir -m 0700 "$2.new" &&
        (umask 077 && cp "$1/ca.crt" "$1/client.crt" "$1/client.key" "$2.new/") &&
        chmod 0644 "$2.new/ca.crt" "$2.new/client.crt" &&
        chown -R "$3" "$2.new"; }; then
        rm -rf "$2.new" "$2"
        return 1
    fi
    rm -rf "$2"
    mv "$2.new" "$2"
}

if [ "$#" -ne 4 ]; then
    echo "usage: prepare.sh <source folder> <target folder> <state folder> <uid:gid>" >&2
    exit 2
fi

if [ -L "$3" ] || [ ! -d "$3" ]; then
    echo "espocrm audit: the state folder $3 is missing or a link" >&2
    exit 1
fi
# chmod needs the owner (no FOWNER here): take the folder back, set the mode,
# then hand it over.
chown 0:0 "$3"
chmod 0700 "$3"
chown "$4" "$3"

if copy_client "$1" "$2" "$4"; then
    echo "espocrm audit: the audit client certificate of mcp-espocrm is ready for espocrm-mcp"
else
    echo "espocrm audit: no usable audit client certificate of mcp-espocrm; espocrm-mcp" \
        "keeps its audit rows in the outbox until the core issued one" \
        "(papaia-ctl audit cert mcp-espocrm)" >&2
fi
