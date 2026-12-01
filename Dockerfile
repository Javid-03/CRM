FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --system --uid 10001 --create-home app
COPY --chown=app:app . .
RUN LOCAL_DEV=1 STATE_DIR=/tmp/build-state python -c "import os,secrets,tempfile,json; from pathlib import Path; from suite.links import LINKS,key_name; tmp=tempfile.TemporaryDirectory(); Path(tmp.name,'profile.json').write_text(json.dumps({'display_name':'Build'})); os.environ.update({key_name(*p):secrets.token_urlsafe(48) for p in LINKS},COMPANY_DIR=tmp.name,DJANGO_SETTINGS_MODULE='suite.settings',SECRET_KEY=secrets.token_urlsafe(48)); from django.core.management import execute_from_command_line; execute_from_command_line(['manage.py','collectstatic','--noinput'])"
USER app
EXPOSE 8000
CMD ["gunicorn", "suite.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "4", "--timeout", "45", "--access-logfile", "-"]
