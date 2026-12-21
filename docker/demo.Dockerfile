# Demo image: the upstream production image plus an in-container Redis. See config/settings/demo.py.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER root
RUN apt-get update && apt-get install --no-install-recommends -y redis-server && rm -rf /var/lib/apt/lists/*
COPY --chmod=0755 --chown=django:django scripts/start-demo.sh /app/start-demo.sh
USER django
ENV DJANGO_SETTINGS_MODULE=config.settings.demo
CMD ["./start-demo.sh"]
