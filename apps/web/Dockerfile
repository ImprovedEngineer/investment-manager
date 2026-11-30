FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
FROM deps AS builder
COPY . .
ENV NEXT_TELEMETRY_DISABLED=1
RUN npm run typecheck && npm run build
FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
RUN addgroup --system --gid 1001 advisor && adduser --system --uid 1001 --ingroup advisor advisor
COPY --from=builder --chown=advisor:advisor /app/.next/standalone ./
COPY --from=builder --chown=advisor:advisor /app/.next/static ./.next/static
USER advisor
EXPOSE 3000
CMD ["node", "server.js"]
