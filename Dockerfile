# Stage 1: build the web UI frontend
FROM node:22-alpine AS webui

WORKDIR /build

COPY webui/frontend/package.json webui/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY webui/frontend/ ./
RUN npm run build


# Stage 2: the bot
FROM python:3.11-alpine

WORKDIR /app

COPY requirements.txt requirements.txt

RUN apk add --no-cache alpine-sdk ffmpeg libffi-dev \
    && pip3 install -r requirements.txt \
    && apk del alpine-sdk

COPY . .
COPY --from=webui /build/dist /app/webui/frontend/dist

# Web UI (only active when WEB_UI_PASSWORD is set; set WEB_UI_HOST=0.0.0.0 to reach it from outside the container)
EXPOSE 8080

# Set stop signal to SIGTERM to ensure clean shutdown
STOPSIGNAL SIGTERM

CMD ["python3", "/app/discodrome.py"]
