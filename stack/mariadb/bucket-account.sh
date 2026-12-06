#!/bin/sh
# WB-16 stack fix: Bucket's own MariaDB account, used only with the p1-bucket overlay.
# stack.ps1 up runs this in the db container after update.php. It is idempotent.
# Bucket's vendor SetupDBPermission.php lists the grants for the existing bucket tables. Bucket creates
# bucket__<name> tables at run time, so the account also needs CREATE on the wiki database. MariaDB cannot
# scope CREATE to a name pattern, so that grant covers the whole wiki database.
# Values come from the container environment; none is passed on the command line or written to a file.
set -eu
: "${CIMWIKI_BUCKET_DB_PASSWORD:?CIMWIKI_BUCKET_DB_PASSWORD is not set}"
MYSQL_PWD="$MARIADB_ROOT_PASSWORD" mariadb -u root wiki <<SQL
CREATE USER IF NOT EXISTS 'bucket'@'%' IDENTIFIED BY '$CIMWIKI_BUCKET_DB_PASSWORD';
ALTER USER 'bucket'@'%' IDENTIFIED BY '$CIMWIKI_BUCKET_DB_PASSWORD';
GRANT SELECT ON wiki.categorylinks TO 'bucket'@'%';
GRANT SELECT ON wiki.linktarget TO 'bucket'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON wiki.bucket_pages TO 'bucket'@'%';
GRANT SELECT, INSERT, UPDATE, DELETE ON wiki.bucket_schemas TO 'bucket'@'%';
GRANT CREATE ON wiki.* TO 'bucket'@'%';
GRANT GRANT OPTION ON wiki.* TO 'wiki'@'%';
SQL
