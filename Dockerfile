FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home appuser
COPY app.py models.py account.py organizations.py permissions.py tasks.py settings.py inbox.py identity.py audit.py passkeys.py mfa.py council.py initial_setup.py events.py initiatives.py mobile_auth.py mobile_api.py school_website.py enrollment.py .
COPY deploy deploy
COPY templates templates
COPY static static
COPY migrations migrations
USER appuser
EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--worker-class", "gthread", "--workers", "2", "--threads", "4", "--timeout", "60", "--graceful-timeout", "30", "--keep-alive", "5", "app:create_app()"]
