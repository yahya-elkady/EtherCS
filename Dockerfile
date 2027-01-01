FROM python:3.12-slim

WORKDIR /srv/ethercs
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --system ethercs && mkdir /data && chown ethercs /data
USER ethercs

ENTRYPOINT ["sh", "docker/entrypoint.sh"]
EXPOSE 3000
CMD ["web"]
