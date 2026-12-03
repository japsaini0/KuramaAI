# Contributing to Kurama

Thanks for your interest! Here's how to get started.

## Setup

```powershell
git clone https://github.com/japsaini0/kuramaai.git
cd kuramaai
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
# Add your API key to .env
```

## Running Tests

```powershell
.venv\Scripts\python.exe -m pytest tests/ -v
```

## Project Layout

```
kurama/api/        → FastAPI server + REST endpoints
kurama/core/       → AI orchestrator / brain
kurama/llm/        → LLM provider adapters
kurama/automation/ → Windows tools (apps, system, safety)
kurama/voice/      → STT, TTS, wake word
kurama/quickbox/   → Floating overlay + hotkey
frontend/static/   → Main web panel
frontend/admin/    → Admin panel
```

## Pull Request Guidelines

1. Fork the repo and create a branch: `git checkout -b feature/my-feature`
2. Keep changes focused — one feature or fix per PR
3. Add tests for new behaviour where possible
4. Make sure existing tests pass: `pytest tests/`
5. Never commit `.env` or any file containing API keys
6. Open a PR with a clear description of what and why

## Adding a New LLM Provider

1. Create `kurama/llm/my_provider.py` implementing the base interface in `kurama/llm/base.py`
2. Register it in `kurama/llm/factory.py`
3. Add the env key to `.env.example` and `kurama/config.py`
4. Update the provider dropdown in `frontend/admin/`

## Building the Distributable

```powershell
python build.py --clean   # → dist/Kurama.exe
```

## Code Style

- Python: follow PEP 8, use type hints
- Keep functions small and focused
- Comment security-sensitive sections clearly
