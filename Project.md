# The whole project, from scratch

## 1. The problem

A backup is a copy of your data, kept so you can get it back after something goes wrong. Most people create backups and never test them. When the day comes, the backup is corrupted, empty, or weeks old. It is like owning a fire extinguisher that nobody ever checked.
## 2. What the tool does

Backup Verifier is a robot tester for backups. Every night it:

1. Finds the newest backup.
2. Checks that it is recent enough.
3. Checks that the file is not damaged.
4. Restores it into a safe temporary area (called a sandbox), never into your real data.
5. Looks inside to see if the data is real, for example that a file exists or a database table has rows.
6. Measures how long the restore took.
7. Reports OK or FAILED, and sends you an Email message if something failed.

Two words you will hear often:

- **RPO:** how much data you could lose (the age of the newest backup).
- **RTO:** how long it takes to get back to normal (the restore time).

## 3. What you build, in three layers

1. **The tool:** a Python program that does the seven steps above. It works on your laptop first.
2. **The automation:** the tool is packed into a container and runs by itself every night in Kubernetes, updated from Git without manual work.
3. **The eyes:** a dashboard shows the results, and alerts reach your phone.

Around these sit tests, security checks, and documentation, which are part of the deliverable.

## 4. The tools: what, how, and why

You do not need to learn these now. Each one is explained in the week you first need it.

**Workspace**

- **Git:** saves the history of your files. You use `git add`, `commit`, and `push`. Why: you can undo mistakes, and the automation depends on it.
- **GitHub:** a website that stores your repositories and runs automations. The repositories are public, so everything stays free.
- **VS Code:** the editor where you write code.

**The Python tool**

- **Python 3.12:** the programming language. Why: it is readable, and a beginner can still understand the code a month later.
- **Typer:** turns your code into a command, such as `backup-verifier run --config targets.yaml`.
- **Pydantic and PyYAML:** read the YAML config file and check that it is valid, so a typo is caught early.
- **psycopg:** lets Python talk to PostgreSQL.
- **prometheus-client:** creates the numbers (metrics) in the format monitoring understands.

**The backups being tested**

- **restic:** a backup tool that stores encrypted snapshots. You use it by hand to create test backups, and the verifier checks them.
- **PostgreSQL:** a database. It is the second backup type. The verifier loads a database dump into a temporary PostgreSQL and asks it questions.

**Quality**

- **pytest:** runs your tests. A test is code that checks other code works.
- **ruff:** checks code style and obvious mistakes.
- **Broken backups:** backups you damage on purpose, so you can prove the tool catches them.

**Containers**

- **Docker, through OrbStack on your Mac:** packs the tool with everything it needs, so it runs the same everywhere. A Dockerfile is the recipe for that package, called an image.
- **Docker Hub:** the online storage for your images.

**Automation (CI/CD)**

- **GitHub Actions:** a robot that runs on every push. It lints, tests, builds the image, and pushes it to Docker Hub.
- **Gitleaks:** finds passwords you accidentally put in code.
- **Trivy:** scans the image for known security holes.
- **Syft:** lists everything inside the image (an SBOM).

**Kubernetes**

- **Kubernetes:** a system that runs and manages containers and starts them on a schedule.
- **k3d:** a tiny Kubernetes cluster that runs inside Docker on your Mac.
- **kubectl:** the command you use to talk to the cluster.
- **k9s:** a terminal screen that shows what is happening inside.
- **The objects you meet:** Pod (running containers), CronJob (a scheduled task), Secret (stored passwords), ConfigMap (stored settings), and Volume (storage).

**Deployment**

- **Helm:** a package manager for Kubernetes. One chart replaces many YAML files.
- **Terraform:** builds the environment from code. It is optional and the first to cut.
- **ArgoCD:** watches a Git repository and makes the cluster match it. This is called GitOps.
- **Sealed Secrets:** encrypts passwords so they can safely live in Git.

**Monitoring**

- **Pushgateway:** receives the numbers from the short-lived job.
- **Prometheus:** collects and stores the numbers.
- **Grafana:** draws the dashboard.
- **Alertmanager:** sends alerts.
- **Telegram bot:** delivers the alert to your phone.

**Documentation**

- **Markdown and Mermaid:** write documents and diagrams in plain text.
- **MkDocs:** turns the documents into a website on GitHub Pages.

## 5. How many things, in total

About 33 tools in 10 groups, organized in this repository: application code (`src/`), Helm chart (`charts/`), and GitOps deployment manifests (`gitops/`). That sounds like a lot, but you never meet them all at once. In any week you learn only two or three new things, and each one builds on the last.

## 6. Timeline

Today is Friday 30 October.

- **Catch-up (30 Oct to 1 Nov):** install the tools and practise backup and restore by hand with restic.
- **Week 2 (2 to 6 Nov):** write the core Python tool, the first tests, and a Dockerfile.
- **Week 3 (9 to 13 Nov):** CI with GitHub Actions, image push to Docker Hub, and the broken backups.
- **Week 4 (16 to 20 Nov):** PostgreSQL support and integration tests.
- **Week 5 (23 to 27 Nov):** Kubernetes by hand: cluster, CronJob, Secret, and Volume.
- **Week 6 (30 Nov to 4 Dec):** Helm, and Terraform if time allows.
- **Week 7 (7 to 11 Dec):** GitOps with ArgoCD and Sealed Secrets (under `gitops/` in this repository).
- **Week 8 ():** monitoring: Prometheus, Grafana, and Postfix alerts.
- **Week 9 ():** security hardening: non-root, limits, Sealed Secrets, and scans.
- **Week 10 (3 Jan):** point it at your real homelab backups (lighter week).
- **Week 11 (4 to 10 Jan):** full test run and the disaster recovery drill (lighter week).
- **Week 12 (11 Jan to the closing event):** release 1.0.0, documentation website, and the demo.

If you fall behind, cut cosign signing first, then the second plugin, then Terraform. Never cut tests, CI, Kubernetes, monitoring, or documentation.

## 7. The lifecycle

This is the loop every change goes through, from an idea to a running system and back again.
## How to read the loop

- **Plan, Code:** you decide what to build, write it, and save it in Git. This is the work you do yourself.
- **Test, Build:** you push to GitHub, and the robot checks your code, builds the image, scans it, and stores it on Docker Hub. You do not repeat these steps by hand.
- **Deploy:** ArgoCD watches `charts/` and `gitops/` in this repository and automatically syncs changes into the cluster.
- **Run:** every night the CronJob starts the verifier and checks your backups.
- **Monitor:** Prometheus and Grafana show the results, and Postfix tells you about failures.
- **Improve:** a failure, an error, or an idea sends you back to Plan, and the loop repeats.

This loop is the heart of DevOps, and it is the real skill you take away from the project.

## What to do first

Install the tools and do the restic exercise by hand: back up a test folder, delete it, and restore it. Everything else in this document builds on that one skill. Take it one week at a time, and ask me about any word or tool you do not understand yet.

