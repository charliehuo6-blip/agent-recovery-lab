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

The application integration runs the unmodified Gitea 1.26.4 Windows binary
distributed by [Gitea](https://dl.gitea.com/gitea/1.26.4/). Gitea's source is
[MIT-licensed](https://github.com/go-gitea/gitea/blob/v1.26.4/LICENSE). Neither its
binary nor source is redistributed here. The repository includes original adapter
code and synthetic comments recorded through Gitea's API, with a binary fingerprint
and reproduction instructions. Gitea maintainers have not reviewed or endorsed this study.

The tool-boundary follow-up uses LangGraph and langgraph-prebuilt (MIT),
langchain-core (MIT), HTTPX (BSD-3-Clause), and the pinned dependency environment.
The original asynchronous sibling-lifetime problem and cancellation/draining idea
come from [LangGraph #9678](https://github.com/langchain-ai/langgraph/issues/9678),
reported by `jjhong011001` and discussed by other contributors. Original framework
source is not redistributed or patched. The application adapter, local Gitea
boundary experiment and audit are distinct from the proposed upstream repair.

The linkding case uses the pinned MIT-licensed upstream project by Sascha
Ißbrücker. Its original license is included in
`integrations/linkding/UPSTREAM-LICENSE.txt` alongside a small proposed source
patch. The complete upstream source and runtime dependencies are not bundled.
The test environment uses Django (BSD-3-Clause), Huey (MIT), and packages from
linkding's lock file, excluding uWSGI. Local reproduction scripts and reports
are separate from upstream code. No maintainer review or endorsement is claimed.
