# phone-senses-backups (PRIVATE)

Weekly encrypted backups of the Phone Senses pilot database. **This repository must stay private.** Even
though every file is encrypted, the backups and the database secret belong only here.

- `.github/workflows/backup.yml`: copied from `deploy/backups-repo/` in the code repository.
- **Secrets:**
  - `BACKUP_DATABASE_URL`: Neon's direct connection string.
  - `BACKUP_AGE_RECIPIENT`: the owner's age **public** key.
- **Variables (optional):**
  - `PG_MAJOR` (default 17)
  - `CODE_REF` (default `main`)
  - `RETENTION_DAYS` (default 90; private repositories allow up to 400)
- **Restoring:** see "Step 6" in `DEPLOY_FREE.md` of the code repository. The private key is never stored in
  GitHub.
