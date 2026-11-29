FROM node:22-alpine AS deps
WORKDIR /app
COPY package*.json ./
RUN npm ci
FROM node:22-alpine AS build
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
ARG NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
ENV NEXT_PUBLIC_API_BASE_URL=$NEXT_PUBLIC_API_BASE_URL
# "doc-control" builds Krov Document Control (see src/lib/edition.ts)
ARG NEXT_PUBLIC_EDITION=
ENV NEXT_PUBLIC_EDITION=$NEXT_PUBLIC_EDITION
RUN npm run build
FROM node:22-alpine
WORKDIR /app
ENV NODE_ENV=production
COPY --from=build --chown=node:node /app ./
# Run as the unprivileged "node" account that the image provides.
USER node
EXPOSE 3000
CMD ["npm","start"]
