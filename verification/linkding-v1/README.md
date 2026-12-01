# Independently check the SingleFile fix

The small request is to run the production SingleFile wrapper against six real
child-process outcomes, before and after one patch. It does not require Chrome,
PostgreSQL, a model, credentials or a GPU. Initial setup downloads free source
and Python packages; the check itself runs locally without HTTP requests.

This verifies the wrapper's file and exit-code handling. It does not reproduce
the browser capture, consumer crash or database transaction experiments.

The [author's minimal-environment check](author-self-check.json) records twelve
matching observations from a fresh environment and clean source checkouts.
That self-check is not independent verification.

## Fixed inputs

* Lab: `355ca0c3865c391477cc078a00d93f47ca8bbc5b`
* linkding baseline: `27b7303baf41bb28babc610ac8eaa486e1ddfab5`
* Independent patch: `integrations/linkding/patches/03-singlefile-output-validation.patch`
* Python 3.13 and Django 6.0.7. Windows is validated; Linux and macOS are unverified.

The lab commit is deliberately fixed before this guide was added. Keep this guide
open while running the commands below in a new working directory.

## Set up

```text
git clone https://github.com/charliehuo6-blip/agent-recovery-lab.git
cd agent-recovery-lab
git checkout --detach 355ca0c3865c391477cc078a00d93f47ca8bbc5b
git clone https://github.com/sissbruecker/linkding.git experiments/local/linkding-original
git -C experiments/local/linkding-original checkout --detach 27b7303baf41bb28babc610ac8eaa486e1ddfab5
git -C experiments/local/linkding-original worktree add --detach ../linkding-checked 27b7303baf41bb28babc610ac8eaa486e1ddfab5
git -C experiments/local/linkding-checked apply ../../../integrations/linkding/patches/03-singlefile-output-validation.patch
```

On Windows PowerShell:

```powershell
py -3.13 -m venv .venv-review
.venv-review/Scripts/python.exe -m pip install Django==6.0.7 asgiref==3.11.0 sqlparse==0.6.0 tzdata==2025.3
.venv-review/Scripts/python.exe integrations/linkding/boundaries/check_singlefile.py --source experiments/local/linkding-original
.venv-review/Scripts/python.exe integrations/linkding/boundaries/check_singlefile.py --source experiments/local/linkding-checked --checked
```

On Linux or macOS, use `python3.13 -m venv .venv-review`, then use
`.venv-review/bin/python` instead of `.venv-review/Scripts/python.exe` in the three
commands that follow. This command substitution has not been live-validated there.

## Expected results

Both checks exit 0 and print JSON with six cases. `accepted` describes whether
the production wrapper accepted the output, not whether the check passed.

| Case | Original accepted | Patched accepted |
| --- | --- | --- |
| `success` | true | true |
| `missing_output` | false | false |
| `failed_no_output` | false | false |
| `failed_stale_output` | true | false |
| `zero_exit_stale_output` | true | false |
| `failed_new_output` | true | false |

The child in `zero_exit_stale_output` deliberately exits successfully without
writing a new file. This is a controlled subprocess case, not an observed
SingleFile browser failure. No dependency is imported from linkding's running
application settings; the check configures only the wrapper's required settings.

## Report what happened

Use the [feedback form](feedback.md). Include both JSON outputs, Python and Django
versions, the two source commits and whether the patch applied cleanly. A mismatched
outcome or installation failure is useful. Review any error output before sharing
it and remove personal paths or credentials. Nothing is uploaded by these commands.

If Django cannot be imported, use the virtual environment's Python for both
installation and execution. If the patch fails to apply, check the upstream SHA
and start from a clean checkout. An assertion or timeout is a failed check;
preserve it and report the case instead of editing the expected result.

For a full application reproduction, use the
[pinned browser guide](https://github.com/charliehuo6-blip/agent-recovery-lab/blob/355ca0c3865c391477cc078a00d93f47ca8bbc5b/integrations/linkding/boundaries/README.md).
For an audit of the already recorded evidence, use the
[pinned report](https://github.com/charliehuo6-blip/agent-recovery-lab/blob/355ca0c3865c391477cc078a00d93f47ca8bbc5b/reports/linkding-boundaries.md).
These are different kinds of validation and should be reported separately.
