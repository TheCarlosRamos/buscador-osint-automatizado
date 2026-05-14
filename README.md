[![Review Assignment Due Date](https://classroom.github.com/assets/deadline-readme-button-22041afd0340ce965d47ae6ef1cefeee28c7c493a6346c4f15d667ab976d596c.svg)](https://classroom.github.com/a/CWrJh1tV)

## Local quality gate

Pull-request CI for `main` is temporarily disabled to avoid GitHub Actions
usage-limit failures, so developers must run the local pre-commit checks before
committing.

```bash
python3 -m pip install pre-commit
pre-commit install
pre-commit run --all-files
```

The hooks reuse the project quality checks: Ruff, Ruff format check, Bandit,
the workers ProxyClient import gate, backend/workers unit tests, ESLint,
TypeScript type-check, and Vitest.
