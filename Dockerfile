# start with base image that has mpy-cross and python installed
FROM mpymgrbase:v1.0

# Create mpymanager directory
WORKDIR /mpymanager

# and copy from current context (my repo root) to WORKDIR
COPY *.py .

# Expose the port (if needed)
EXPOSE 8082

# add /app to the path
ENV PATH="/mpymanager:${PATH}"

# Run the command to start the application (if needed)
# -u run in unbuffered output mode

CMD ["python", "-u", "console.py"]


