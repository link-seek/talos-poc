# Talos POC GitOps

Flux-managed manifests for the Huawei IES Talos POC.

- `apps/kyverno-policy.yaml`: Kyverno `ValidatingPolicy` denying privileged Pods.
- `apps/demo.yaml`: demo namespace, Deployment and Service.

Flux `GitRepository` + `Kustomization` in the cluster sync `./apps`.
