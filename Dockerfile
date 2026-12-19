FROM python:3.12.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN addgroup --system ife && adduser --system --ingroup ife ife

COPY pyproject.toml ./
COPY apps ./apps
COPY config ./config
RUN pip install --no-cache-dir .

COPY locale ./locale
COPY static ./static
COPY templates ./templates
COPY manage.py ./
RUN mkdir -p /app/staticfiles && chown ife:ife /app/staticfiles
RUN DJANGO_DEBUG=false \
    DJANGO_SECRET_KEY="$(python -c 'import secrets;print(secrets.token_urlsafe(64))')" \
    python manage.py collectstatic --noinput

RUN chmod -R a+rX /app/apps /app/config /app/locale /app/static /app/templates /app/staticfiles /app/manage.py
USER ife

EXPOSE 8000

CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8000"]
