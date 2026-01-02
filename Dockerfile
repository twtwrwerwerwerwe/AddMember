# --- Base image ---
FROM python:3.11-slim

# --- Environment ---
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# --- Working directory ---
WORKDIR /app

# --- Copy requirements and upgrade pip ---
COPY requirements.txt .
RUN python -m pip install --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# --- Copy bot code ---
COPY bot.py .

# --- Create sessions folder ---
RUN mkdir -p /app/sessions

# --- Expose ports if needed (Telegram bot usually doesn't need it) ---
# EXPOSE 8080

# --- Run bot ---
CMD ["python", "bot.py"]
