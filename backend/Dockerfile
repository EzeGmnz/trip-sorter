# The API and the worker. Both run from this image, with a different command.
FROM python:3.13-slim-trixie

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /usr/local/bin/uv
# Finds faces (MIT license). The same file as in media/faces.py, checked the same way.
ADD --checksum=sha256:8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4 --chmod=644 \
    https://github.com/opencv/opencv_zoo/raw/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet/face_detection_yunet_2023mar.onnx /opt/face-finder.onnx

RUN useradd --uid 1000 --create-home sorter && mkdir /data /trips /inbox && chown sorter /data /trips /inbox
WORKDIR /app/backend
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY . .

ENV PATH=/app/backend/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    SORTER_DATA=/data SORTER_WORKSPACE=/trips SORTER_INBOX=/inbox SORTER_FACE_FINDER=/opt/face-finder.onnx
USER sorter
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate -v 0 && exec waitress-serve --listen=0.0.0.0:8000 --threads=12 --channel-request-lookahead=1 --max-request-body-size=5000000 config.wsgi:application"]
