FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPYCACHEPREFIX=/tmp/pycache
ENV PYTHONPATH=/workspace
ENV HOME=/tmp

RUN pip install --no-cache-dir "pytest>=8,<9"

RUN groupadd --gid 10001 runner \
    && useradd \
        --uid 10001 \
        --gid runner \
        --create-home \
        runner

WORKDIR /workspace

USER runner

ENTRYPOINT ["python", "-m", "pytest"]

CMD ["-q", "-p", "no:cacheprovider"]