# Deployment

The service ships as one container image. Compose runs the API and the ingestion
worker from it; Kubernetes runs the API, worker, seed, and training jobs against
shared storage. Terraform provisions the AWS cluster, image registry, and model
bucket. GitHub Actions runs lint, tests, evaluations, and an image build.

The worker consumes pack topics and writes decisions. It needs the same model
artifacts and reference data as the API, and Postgres persistence is required to
share cases between the two processes.

## Image

```sh
make image
docker run --rm -p 8000:8000 sarathi-api:local
```

The image runs as UID 10001 and contains the API, packs, pipelines, evaluations,
and CLI/SDK. Data, models, and MLflow runs are external to the image. Compose
mounts `./data` at `/app/data`.

## Kubernetes

Manifests live in `infra/k8s/`. They expect a storage class that supports
`ReadWriteMany` because the API reads models while seed and training jobs write
them.

```sh
kubectl apply -f infra/k8s/namespace.yaml
cp infra/k8s/secret.example.yaml infra/k8s/secret.yaml
# replace the database URL placeholder in secret.yaml
kubectl apply -f infra/k8s/secret.yaml
kubectl apply -k infra/k8s

kubectl -n sarathi delete job sarathi-seed sarathi-train --ignore-not-found
kubectl -n sarathi apply -f infra/k8s/jobs.yaml
kubectl -n sarathi rollout status deployment/sarathi-api
```

The deployment exposes port 8000 through the `sarathi-api` service, runs two
replicas, uses CPU-based autoscaling from two to six replicas, and mounts the
`sarathi-data` claim at `/app/data`. Probes call `/v1/health`; the pod is marked
unready while a required dependency is unreachable.

`SARATHI_DATABASE_URL` comes from the secret. Other settings come from the
configmap. The example secret is a template and the real `secret.yaml` is
ignored by git.

The jobs use the same image and write to the shared claim. Run them before
relying on scoring. `make data` downloads the real ULB dataset and converts it;
training requires those events and labels. The cluster needs network access to
the Zenodo mirror for the download, or the data must be copied to the claim in
advance.

## Terraform

`infra/terraform` provisions a VPC, an EKS cluster with a managed node group, an
ECR repository with scan-on-push, and a versioned, encrypted, private S3 bucket
for model artifacts.

```sh
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars
terraform init
terraform plan
terraform apply
```

Use a remote backend for shared state before any team use. The configuration has
not been applied to an AWS account in this environment.

## CI

`.github/workflows/ci.yml` runs on pushes to `main` and on pull requests:

1. install the project with development tools
2. run Ruff checks and formatting
3. run the test suite
4. run pack evaluation cases
5. build the container image

## Local monitoring

Docker Compose includes Prometheus and Grafana. See
[docs/observability.md](docs/observability.md). The API exposes `/metrics` and
the Grafana dashboard is provisioned read-only.

## Verification status

The Docker CLI was not available on PATH in the environment used to prepare this
repository, so Compose, image execution, and the Kubernetes manifests have not
been run here. Terraform is likewise unverified against a live AWS account. The
application, tests, evaluation runner, and static configuration parsing are
verified. Run `docker compose config` and `docker compose up --build` after
opening a shell that can reach Docker to complete deployment verification.
