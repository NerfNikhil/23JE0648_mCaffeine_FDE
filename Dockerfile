FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY templates templates
COPY static static
RUN useradd --create-home desk && mkdir -p /home/desk/data && chown -R desk:desk /app /home/desk/data
USER desk
ENV APP_MODE=production
CMD ["sh","-c","python -c 'import backend; backend.initialize()' && exec gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 2 --timeout 60 --access-logfile - app:application"]
