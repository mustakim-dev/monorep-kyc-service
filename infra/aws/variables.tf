variable "aws_region" {
  type        = string
  default     = "ap-south-1"
  description = "AWS region (ap-south-1 Mumbai for Indian data residency)"
}

variable "environment" {
  type    = string
  default = "production"
}

variable "vpc_cidr" {
  type    = string
  default = "10.20.0.0/16"
}

variable "db_master_username" {
  type      = string
  default   = "feonk_admin"
  sensitive = true
}

variable "db_master_password" {
  type      = string
  sensitive = true
}
