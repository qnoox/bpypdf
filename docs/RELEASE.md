# How a release works

1. Write the new number into `python/bpypdf/_version.py`, and describe it in `CHANGELOG.md`.
2. Push to `main`. Only a change of `_version.py` starts [the workflow](../.github/workflows/publish.yml). **Run workflow** on the
   Actions page starts it by hand.
3. GitHub builds five packages and runs every test on Linux, Linux on ARM, macOS, macOS on Intel and Windows, with Python 3.10 and 3.14.
4. It waits for a yes: open the run, choose **Review deployments**, then **Approve and deploy**.
5. PyPI gets the packages, and the [releases page](https://github.com/qnoox/bpypdf/releases) gets them too, with the notes from
   `CHANGELOG.md`.

If a test fails, nothing is published. Fix it, push, and start the workflow by hand. A version that is out cannot be replaced: use the
next number.

## Setup, once

| Where | What |
|---|---|
| [PyPI, Publishing](https://pypi.org/manage/account/publishing/) | Add a pending publisher: project `bpypdf`, owner `qnoox`, repository `bpypdf`, workflow `publish.yml`, environment `pypi` |
| [Repository, Environments](https://github.com/qnoox/bpypdf/settings/environments) | New environment `pypi`, with yourself under **Required reviewers**. The workflow stops when nobody is there |
| [Repository, Actions](https://github.com/qnoox/bpypdf/settings/actions) | Allow actions created by GitHub. The workflow uses three of them, and nothing by others |

There is no token. PyPI trusts this workflow file in this repository, in this environment.

## Pinned versions

`tools/setup.sh` has the versions and digests of uv and Blood, and `tools/lock/` those of every Python package. To renew the lock files:

```sh
lock="uv pip compile - --universal --python-version 3.10 --generate-hashes --no-annotate --no-header"
echo "hatchling>=1.25" | $lock -o tools/lock/build.txt
printf '%s\n' pytest pytest-xdist pypdf==7.4.2 'cryptography<49' pillow pypdfium2 markdown-it-py pdfplumber | $lock -o tools/lock/test.txt
```

`cryptography`, which only the tests use, stays below 49: newer versions have no package for Macs with Intel.
