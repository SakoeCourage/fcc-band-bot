FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BAND_BOT_DATA_DIR=/data \
    BAND_BOT_NONINTERACTIVE=1
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && install -d -o 10001 -g 10001 -m 700 /data
COPY --chmod=0644 bot.py show.py setlist.json ./
USER 10001:10001
CMD ["python", "bot.py"]
