FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm install --no-audit --no-fund
COPY . .
# Entra IDs are build-time values taken from .env (see docker-compose.yml); they are not stored in the repo.
ARG AZURE_TENANT_ID=""
ARG AZURE_CLIENT_ID=""
RUN node scripts/write-env.mjs src/environments/environment.ts && npm run build

FROM nginx:1.27-alpine
COPY --from=build /app/dist/frontend/browser /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
