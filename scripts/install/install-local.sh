#!/bin/bash
# scripts/install/install-local.sh

# Install FV-16 locally (Linux/WSL/macOS)

echo "Installing FV-16 locally..."

# Ensure Docker is installed and running
if ! command -v docker &> /dev/null; then
    echo "ERROR: Docker not found. Please install Docker Desktop or Docker Engine."
    exit 1
fi

# Clone repo if not exists (optional)
# git clone https://github.com/LeelaissakAttota/agentic-deep-research.git
# cd agentic-deep-research

# Copy environment files
if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env from .env.example. Edit with your values."
fi

if [ ! -f .env.selfhost ]; then
    cp .env.selfhost.example .env.selfhost
    echo "Created .env.selfhost from .env.selfhost.example. Edit with your values."
fi

# Verify docker-compose selfhost file exists
if [ ! -f docker-compose.selfhost.yml ]; then
    echo "ERROR: docker-compose.selfhost.yml not found in .worktrees/fv-16-install-profiles"
    exit 1
fi

echo "FV-16 local install complete. Run 'docker compose -p adr-fv16 -f docker-compose.selfhost.yml up -d' to start."