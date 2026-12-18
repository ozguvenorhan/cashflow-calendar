// Microsoft Entra ID settings. Empty = run without sign-in (everything belongs to one local user).
// The real IDs are not kept in the repo: the Docker build writes this file from AZURE_TENANT_ID /
// AZURE_CLIENT_ID (see frontend/Dockerfile), and ./start.sh writes environment.local.ts from .env for dev.
// See README.md -> "Sign-in".
export const environment = {
  azure: {
    tenantId: '',
    clientId: '',
  },
};
