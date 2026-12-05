variable "aws_region" {
  description = "AWS region for the cluster and artifacts."
  type        = string
  default     = "ap-south-1"
}

variable "cluster_name" {
  description = "EKS cluster name."
  type        = string
  default     = "sarathi"
}

variable "environment" {
  description = "Deployment environment tag."
  type        = string
  default     = "staging"
}

variable "image_repository" {
  description = "ECR repository name for the API image."
  type        = string
  default     = "sarathi-api"
}
