// Writes an Angular environment file with the Microsoft Entra IDs taken from the
// AZURE_TENANT_ID / AZURE_CLIENT_ID environment variables (empty = sign-in off).
// Usage: node scripts/write-env.mjs <output file>
import { writeFileSync } from 'node:fs';

const out = process.argv[2];
if (!out) {
  console.error('usage: node scripts/write-env.mjs <output file>');
  process.exit(1);
}
const q = (v) => JSON.stringify((v ?? '').trim());
writeFileSync(
  out,
  `// Generated from AZURE_TENANT_ID / AZURE_CLIENT_ID. Do not edit or commit.
export const environment = {
  azure: {
    tenantId: ${q(process.env.AZURE_TENANT_ID)},
    clientId: ${q(process.env.AZURE_CLIENT_ID)},
  },
};
`,
);
