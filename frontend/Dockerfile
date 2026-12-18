FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build
FROM nginx:stable-alpine
ENV PORT=8080
COPY --from=build /app/dist /usr/share/nginx/html
COPY frontend/nginx/identity.js /etc/nginx/identity.js
COPY frontend/nginx/nginx.conf.template /etc/nginx/lyor.template
COPY frontend/nginx/start.sh /start.sh
USER nginx
ENTRYPOINT ["sh","/start.sh"]
