# Demo image: the upstream production image plus an in-container Redis. See config/settings/demo.py.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER root
RUN apt-get update && apt-get install --no-install-recommends -y redis-server && rm -rf /var/lib/apt/lists/*
# Faker is a dev dependency (Pipfile); upstream's fixture helpers import it, and the dev seed job uses them
RUN /app/.venv/bin/pip install --no-cache-dir Faker==38.2.0
COPY --chmod=0755 --chown=django:django scripts/start-demo.sh /app/start-demo.sh
ENV DJANGO_SETTINGS_MODULE=config.settings.demo
# Neon Object Storage only accepts SigV4; boto3 presigns with SigV2 for custom endpoints unless told otherwise
RUN printf '[default]\ns3 =\n    signature_version = s3v4\n' > /app/.aws-config
ENV AWS_CONFIG_FILE=/app/.aws-config
USER django
CMD ["./start-demo.sh"]
