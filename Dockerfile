FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS runtime-base
RUN apk --no-cache upgrade && apk --no-cache add python3

FROM runtime-base AS dependencies
RUN apk --no-cache add py3-pip
WORKDIR /build
COPY pyproject.toml README.md ./
COPY app/ ./app/
RUN python3 -m pip install --only-binary=:all: --no-cache-dir --target=/opt/packages . \
    && chmod -R a+rX /opt/packages

FROM runtime-base
ENV PYTHONPATH=/opt/packages \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POLYGATE_DEV_LOGIN=1
WORKDIR /app
COPY --from=dependencies /opt/packages /opt/packages
USER 65532:65532
EXPOSE 8000
CMD ["python3", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
