terraform {
  required_version = ">= 1.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  backend "s3" {
    bucket         = "deus-oculus-terraform-state"
    key            = "prod/terraform.tfstate"
    region         = "us-east-1"
    dynamodb_table = "deus-oculus-terraform-locks"
    encrypt        = true
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "deus-oculus"
      Environment = var.environment
      ManagedBy   = "terraform"
    }
  }
}

# ─── Variables ───────────────────────────────────────────────

variable "aws_region" {
  type    = string
  default = "us-east-1"
}

variable "environment" {
  type    = string
  default = "production"
}

variable "db_username" {
  type      = string
  sensitive = true
}

variable "db_password" {
  type      = string
  sensitive = true
}

# ─── Modules ────────────────────────────────────────────────

module "network" {
  source       = "./modules/network"
  project_name = "deus-oculus"
}

module "data" {
  source             = "./modules/data"
  project_name       = "deus-oculus"
  subnet_ids         = module.network.private_subnet_ids
  security_group_ids = [module.network.default_sg_id]
  db_username        = var.db_username
  db_password        = var.db_password
}

module "compute" {
  source              = "./modules/compute"
  project_name        = "deus-oculus"
  subnet_ids          = module.network.private_subnet_ids
  security_group_ids  = [module.network.default_sg_id]
  db_url              = "postgresql://${var.db_username}:${var.db_password}@${module.data.db_endpoint}/deus_oculus"
}

module "observability" {
  source       = "./modules/observability"
  project_name = "deus-oculus"
}

# ─── Outputs ─────────────────────────────────────────────────

output "db_endpoint" {
  value     = module.data.db_endpoint
  sensitive = true
}

output "vpc_id" {
  value = module.network.vpc_id
}
