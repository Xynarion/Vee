FROM python:3.12-slim-bookworm

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# A normal user, so a bug in the app cannot act as root inside the container.
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin vee

COPY --chown=vee:vee . .

USER vee

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
