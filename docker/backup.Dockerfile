# Backup image: pg_dump of the database + the uploaded case files, encrypted with BACKUP_PASSPHRASE.
FROM postgres:16-alpine
RUN apk add --no-cache openssl
COPY docker/backup.sh docker/restore.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/backup.sh /usr/local/bin/restore.sh
ENTRYPOINT []
CMD ["backup.sh", "loop"]
