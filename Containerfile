FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
# Corporate SSL inspection: trust PyPI hosts during install
RUN pip install --no-cache-dir \
    --trusted-host pypi.org \
    --trusted-host files.pythonhosted.org \
    --trusted-host pypi.python.org \
    -r requirements.txt

COPY config.py sdp_client.py admin_client.py compact.py main.py ./

ENV PYTHONUNBUFFERED=1
# Avoid corporate proxies for internal SDP hosts (override as needed)
ENV NO_PROXY=servicedesk.example.com,.example.com,localhost,127.0.0.1
ENV no_proxy=servicedesk.example.com,.example.com,localhost,127.0.0.1

ENTRYPOINT ["python", "main.py"]
