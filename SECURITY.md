# Security

## Report a problem

Please do not open a public issue. Use [Report a vulnerability](https://github.com/qnoox/bpypdf/security/advisories/new), which only the
maintainers can see. The most helpful report has:

- a small PDF or script that shows the problem,
- what happens, and what should happen,
- the output of `bpypdf --version`, your Python version and your system.

Fixes go into the latest version only.

## What counts

- A file that crashes Python, reads or writes memory it should not, or runs code
- A file that gets around a limit: it hangs, or uses far more memory than the limits allow
- Active content that `sanitize()` leaves in, or `audit()` does not mention
- Encryption that is weaker than it should be, or text that leaks from a locked document
- A PDF that controls the terminal or picks the path of a file through the `bpypdf` command

`BloodTrapError` means that the engine stopped itself in time. That is a bug, but it can be a public issue.

## What is known

Blood is pre-alpha, nobody has audited the cryptography, and AES is not constant-time. The [README](README.md#security) says what that means
for you. For files from strangers, run bpypdf in a separate process with limits on time and memory.
