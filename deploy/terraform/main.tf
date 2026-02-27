terraform {
  required_version = ">= 1.6.0"
}

# Skeleton stack: network + compute + data + observability
# Fill provider and module sources as environment choices are finalized.

module "network" {
  source = "./modules/network"
}

module "compute" {
  source = "./modules/compute"
}

module "data" {
  source = "./modules/data"
}

module "observability" {
  source = "./modules/observability"
}
