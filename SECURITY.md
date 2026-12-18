# Security policy

## Reporting a vulnerability

Report a suspected vulnerability through GitHub private vulnerability reporting on this repository: open the repository Security tab and choose the private reporting option. Private reporting keeps the details out of public view while the maintainer assesses the report and prepares a fix.

Do not open a public issue for a suspected vulnerability, and do not include secrets, credentials, personal paths, or mailbox contents from a real machine in any report. A useful report includes the worker and verb involved, a sanitized example job file with placeholder paths, the result file or halt reason the job produced, the verb catalog entry for the verb, and the platform and Python version. Sanitized evidence reproduces the issue without exposing the reporter's machine.

If private vulnerability reporting is unavailable for any reason, open a public issue that states a security report is waiting and names the affected component in general terms, without exploit details, and the maintainer will open a private channel from that issue.

## Scope and expectations

Mailbox Runners is an early release, version 0.1.0, proven on macOS. The threat model is documented in [docs/security.md](docs/security.md), and reports are assessed against that threat model. The core facts of the threat model: mailbox write access is authority over the worker's verb list, the confirm argument is an intent gate and not authentication, verbs run with the full permissions of the user account that started the worker, and the runners reduce agent authority without sandboxing the verbs themselves. Behavior that matches the documented threat model is a design discussion for a public issue. Behavior that breaks the documented guarantees, such as a path fence escape, a confirm bypass, a stranger process being signalled, or a job executing an unlisted verb, is a vulnerability and belongs in a private report.

## Supported versions

The latest release receives security fixes. Early releases move quickly, and a fix may land as a new minor version with the change recorded in the changelog.
