# Use the official Python image as a base
FROM python:latest

# Install necessary build tools and MicroPython dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    git \
    make \
    # Add any other specific dependencies needed for building mpy-cross or your libraries
    && rm -rf /var/lib/apt/lists/*

# Clone the MicroPython repository to get mpy-cross
WORKDIR /micropython
RUN git clone --depth 1 https://github.com/micropython/micropython.git .

# Build mpy-cross (ensure it's for the host architecture)
WORKDIR /micropython/mpy-cross
RUN make

# Copy mpy-cross to a directory in the PATH
RUN cp build/mpy-cross /usr/local/bin/

# Now, add the MicroPython libraries needed for compilation.
# Assuming your libraries are in a 'micropython_lib' directory in your project.
#WORKDIR /app
#COPY ./micropython_lib /lib

# Set the working directory to /app
WORKDIR /app

# Copy the requirements file
COPY requirements.txt .

# Install the required modules
RUN pip install -r requirements.txt

# Copy the application code
#COPY netrepl/ .

# Expose the port (if needed)
EXPOSE 8082

# add /app to the path
ENV PATH="/app:${PATH}"

WORKDIR /netrepl
# Run the command to start the application (if needed)
CMD ["python", "-u", "console.py"]


