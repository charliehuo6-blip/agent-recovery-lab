# Independent reproduction invitation — draft, not sent

Hi [name],

I'm testing how a background job recovers when its worker crashes. I put together
a small Huey example comparing restart, replay, and a transactional recovery path.

Would you be willing to try the 17-case run on your machine and tell me where the
instructions or results don't hold up? It uses Python and local SQLite, with no
API keys or hosted services. The run took about a minute on my Windows machine;
setup depends on your environment. Linux or macOS feedback would be especially useful.

[Verification steps](https://github.com/charliehuo6-blip/agent-recovery-lab/tree/main/verification/v1)
pin the experiment to commit `b51b57c088082246b8ca24d4c91791253d83eba3`.
There's a short feedback template and a local result exporter. An installation
failure or disagreement with the assumptions is useful feedback too.

Thanks,
Charlie

---

Before sending: replace the recipient placeholder, use a fixed packet-commit link
instead of `main`, and keep the request to one run. No endorsement, star or promotion
is requested. Ask separately before quoting any response publicly.
