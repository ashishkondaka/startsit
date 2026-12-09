FROM python:3.13-slim
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PUBLIC=1 PORT=7860 PYTHONUNBUFFERED=1
WORKDIR /home/user/app
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt
COPY --chown=user . .
EXPOSE 7860
CMD ["python", "web/server.py"]
