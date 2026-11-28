# Third-party attribution

Project code and synthetic ticket fixtures are Apache-2.0. Python and SQLite are
provided by the runtime. The CPU core requires no third-party Python packages.

The optional local generation uses Qwen/Qwen2.5-1.5B-Instruct (Apache-2.0), Torch
(BSD-style license), Transformers (Apache-2.0) and their installed dependencies.
No model weights, adapters, external datasets or third-party implementations are
bundled. Generated model responses and synthetic experiment traces are included.

The optional build backend is Hatchling (MIT); optional linting uses Ruff (MIT).
Upstream documentation references appear in `research/design.md`. No endorsement
by model vendors, framework maintainers or cited organizations is claimed.
