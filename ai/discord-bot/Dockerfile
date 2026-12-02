FROM python:3.12-slim
# numpy/pandas/sympy/matplotlib so run_python can do real work in the sandbox
RUN pip install --no-cache-dir "discord.py==2.*" "aiohttp==3.*" \
      numpy pandas sympy matplotlib \
 && useradd -r -u 10001 bot && mkdir /sock && chown bot /sock
COPY bot.py sandbox.py sdxl_workflow.json /app/
USER bot
CMD ["python", "-u", "/app/bot.py"]
