# Contributing to Deus Oculus

Thank you for your interest in contributing to Deus Oculus! This document provides guidelines and instructions for contributing.

## Development Setup

### Prerequisites

- Python 3.10+
- Git

### Getting Started

```bash
# Clone the repository
git clone https://github.com/Abyssal-Genesis/deus_oculus.git
cd deus_oculus

# Create a virtual environment
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
# or: .venv\Scripts\activate  # Windows

# Install in development mode with all dev dependencies
pip install -e ".[dev]"
```

### Running Tests

```bash
# Run all tests
make test

# Run with coverage
make coverage

# Run specific test file
pytest tests/test_engine.py -v
```

### Code Quality

We use **ruff** for linting/formatting and **mypy** for type checking:

```bash
# Lint
make lint

# Type check
make typecheck

# Auto-format
make format

# Run all CI checks locally
make ci
```

### Running the Server Locally

```bash
# Start the API server
python -m deus_oculus.api \
  --host 127.0.0.1 \
  --port 8080 \
  --db-path ./data/deus_oculus.db \
  --jwt-secret your-secret-here \
  --rate-limit-per-minute 120

# Or use the Makefile
make run
```

## Project Structure

```
src/deus_oculus/
├── __init__.py          # Package exports
├── api.py               # HTTP handler layer
├── auth.py              # JWT + legacy API key authentication
├── cli.py               # CLI for local decision evaluation
├── config.py            # Service configuration & CLI parsing
├── engine.py            # Deterministic + advisory decision engine
├── middleware.py         # Rate limiting, metrics, response helpers
├── repositories.py      # SQLite + PostgreSQL persistence
├── rules.py             # Rule processor framework & fraud detection
└── architecture/        # Target architecture scaffolding
```

## Coding Standards

### Style

- **Line length**: 140 characters max
- **Formatting**: Run `make format` before committing
- **Imports**: Use absolute imports from `deus_oculus.*`
- **Type hints**: Add type annotations to all new functions

### Testing

- All new features must include tests
- Tests go in `tests/` with `test_` prefix
- Use `unittest.TestCase` to match existing patterns
- Golden vector tests must remain deterministic

### Commits

- Write clear, descriptive commit messages
- Reference issue numbers where applicable
- Keep commits focused on a single concern

## Pull Request Process

1. Create a feature branch from `main`
2. Make your changes with tests
3. Run `make ci` to verify all checks pass
4. Open a PR with a clear description
5. Address review feedback

## Architecture Decision Records

Significant design decisions are documented as ADRs in `docs/adr/`. When proposing a major architectural change, create a new ADR following the existing format.

## Security

- Never commit secrets or API keys
- Report security vulnerabilities privately (do not open public issues)
- JWT secrets must be configurable via environment variables
- The system rejects default dev secrets at startup with warnings
