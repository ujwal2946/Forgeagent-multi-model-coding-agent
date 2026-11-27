FROM python:3.12-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN python -m pip install --no-cache-dir playwright==1.64.1 \
    && python -m playwright install --with-deps chromium

RUN useradd --create-home --uid 10001 runner \
    && mkdir -p /workspace \
    && chown runner:runner /workspace

WORKDIR /workspace

USER runner

CMD ["python", "-c", "from importlib.metadata import version; print('Playwright installed:', version('playwright'))"]