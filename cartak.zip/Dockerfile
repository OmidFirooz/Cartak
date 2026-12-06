FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends build-essential pkg-config default-libmysqlclient-dev && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN SECRET_KEY=build HESAB_MODE=mock ALLOW_MOCK_IN_PRODUCTION=1 python manage.py collectstatic --noinput
CMD ["sh","-c","python manage.py migrate --noinput && python manage.py seed_packages && python manage.py bootstrap_admin && gunicorn config.wsgi:application -b 0.0.0.0:${PORT:-8000} --workers 2 --timeout 30 --access-logfile -"]
