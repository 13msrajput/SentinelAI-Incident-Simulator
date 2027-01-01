# Production API only. Static web output is built separately.
FROM python:3.12-alpine3.25@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc AS python
RUN apk add --no-cache --upgrade apk-tools=3.0.15-r0 libapk=3.0.15-r0 \
    busybox=1.38.0-r13 busybox-binsh=1.38.0-r13 ssl_client=1.38.0-r13 \
    krb5-libs=1.22.5-r0 sqlite-libs=3.54.1-r2
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /srv/backend

FROM python AS wheels
COPY backend/requirements/ requirements/
RUN python -m pip download --timeout 90 --no-cache-dir --require-hashes --only-binary=:all: \
    --dest /wheels -r requirements/hosted-linux-py312.txt

FROM python AS assemble
COPY backend/requirements/ requirements/
RUN --mount=from=wheels,source=/wheels,target=/wheels \
    python -m pip install --no-cache-dir --no-index --find-links=/wheels --require-hashes \
    --only-binary=:all: -r requirements/hosted-linux-py312.txt && python -m pip check
COPY backend/app/ app/
COPY deploy/serving/ /srv/deploy/serving/
COPY docs/ml/evidence/outlook/evaluation.json /srv/docs/ml/evidence/outlook/
COPY scripts/verify-serving.py /srv/scripts/
RUN python /srv/scripts/verify-serving.py

FROM python AS runtime
COPY --from=assemble /usr/local/lib/python3.12/site-packages/ /usr/local/lib/python3.12/site-packages/
RUN python -m pip uninstall --yes pip
COPY --from=assemble /srv/backend/app/ app/
COPY --from=assemble /srv/docs/ /srv/docs/
COPY --from=assemble /srv/ml/artifacts/ /srv/ml/artifacts/
COPY backend/alembic.ini ./
COPY backend/migrations/ migrations/
COPY deploy/001_access.sql ./
COPY deploy/entry.py ./
ENV SENTINEL_PROFILE=public AI_MODE=deterministic PORT=10000
USER 10001:10001
EXPOSE 10000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=6s --start-period=45s --retries=3 CMD ["python", "entry.py", "probe"]
ENTRYPOINT ["python", "entry.py"]
CMD ["serve"]
