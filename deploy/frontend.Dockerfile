# Medication Safety Assistant web frontend: Vite production build served by unprivileged nginx,
# which also proxies /api to the internal backend. Build from the repository root:
#   docker build -f deploy/frontend.Dockerfile -t tieubach-frontend .
# Only the compiled static files and the nginx configuration reach the final image.

ARG NODE_IMAGE=node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6
ARG NGINX_IMAGE=nginx:stable-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce

FROM ${NODE_IMAGE} AS build
ENV NODE_ENV=production
WORKDIR /build
COPY apps/frontend/package.json apps/frontend/package-lock.json ./
# Exactly the committed lockfile (dev dependencies included: TypeScript and Vite build the bundle).
RUN npm ci --include=dev --no-audit --no-fund && npm cache clean --force
COPY apps/frontend/index.html apps/frontend/tsconfig.json apps/frontend/vite.config.ts apps/frontend/tokens.css ./
COPY apps/frontend/public public
COPY apps/frontend/src src
# The app calls relative /api URLs only, so the same bundle works behind any origin; refuse a
# bundle with a development endpoint (host:port). react-router's bare "http://localhost" URL
# parsing base is not an endpoint.
RUN npm run build \
 && ! grep -rqE 'https?://(127\.0\.0\.1|localhost|0\.0\.0\.0):[0-9]+' dist

FROM ${NGINX_IMAGE} AS runtime
# No entrypoint templating or default site: a fixed, reviewed configuration only.
RUN rm -f /etc/nginx/conf.d/*.conf /docker-entrypoint.d/*.sh \
 && rm -rf /usr/share/nginx/html/*
COPY deploy/nginx/nginx.conf /etc/nginx/nginx.conf
COPY --from=build /build/dist /usr/share/nginx/html
RUN nginx -t -c /etc/nginx/nginx.conf 2>&1 | grep -q 'successful'
# nginx's own unprivileged user (uid 101); listens on 8080, writes only to /tmp.
USER 101:101
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/healthz"]
ENTRYPOINT ["nginx", "-g", "daemon off;"]
