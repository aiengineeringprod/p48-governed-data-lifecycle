# Azure deployment (not verified in this lab)

`main.bicep` is a deployment template for the P48 API and UI as Container Apps. It was **not deployed
or validated against Azure** in this lab: no subscription was reachable, so no live Azure OpenAI
embedding call was made.

Before use:

1. Build and push `backend/` and `frontend/` images to an existing registry.
2. Provide an existing Container Apps environment with database connectivity, and a PostgreSQL 16
   Flexible Server with the `vector` extension allowed (`azure.extensions`), reached over SSL.
3. Pass `databaseUrl` (`postgresql+asyncpg://...?ssl=require`, URL-encoded credentials) and `authKeys`
   (random keys mapped to tenant, caller and role) as secure parameters. Never commit them.
4. Set `EMBEDDING_PROVIDER=azure_openai` only after the Azure embedding deployment exists. Managed identity
   is the intended credential; the template's Azure OpenAI variables mirror the local `.env.example`.
5. Run `az bicep build --file deploy/azure/main.bicep` and a what-if deployment before any apply.

Known gaps: no private endpoints, no WAF, a single replica, and no backup or retention drill for the database.

## P48 note

The lifecycle slice does not call Azure OpenAI. The OpenAI role assignment above is kept so the template matches the standard layout; remove it if the deployment has no model dependency. Live Azure was not verified.
