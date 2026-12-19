FROM node:26.5.1-alpine AS frontend-assets

WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --omit=dev

FROM python:3.10.18-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY manage.py ./
COPY jvmg ./jvmg
COPY jvmg_frontend ./jvmg_frontend
COPY deployment ./deployment
COPY --from=frontend-assets /build/node_modules ./node_modules

RUN useradd --create-home --uid 10001 jvmg && chown -R jvmg:jvmg /app
USER jvmg

EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "--access-logfile", "-", "--error-logfile", "-", "jvmg_frontend.wsgi:application"]
