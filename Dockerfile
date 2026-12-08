FROM python:3.12-slim


WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY config ./config
COPY db ./db
COPY data/demo ./data/demo
COPY exchange ./exchange
COPY tests ./tests
COPY pyproject.toml .

CMD ["sh", "-c", "python -m app.main init && exec python -m flask --app app.web run --host=0.0.0.0 --port=5000"]
