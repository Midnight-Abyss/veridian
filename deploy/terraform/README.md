# Terraform Skeleton

This directory intentionally provides a provider-agnostic skeleton.

## Next steps
1. Choose cloud provider(s) and define `providers.tf`.
2. Implement modules:
   - `network`: VPC/VNet, subnets, routing, private endpoints
   - `compute`: Kubernetes cluster and node pools
   - `data`: relational store, secrets, backup policies
   - `observability`: logs, metrics, traces, alert routes
3. Add environment folders (`env/dev`, `env/stage`, `env/prod`) with remote state config.
