# SupplyChainX — AWS Terraform Blueprint

Provisions a production-grade, Multi-AZ logistics backend stack in `ap-south-1` (Mumbai):

- **Networking**: VPC (`10.20.0.0/16`), 2 public subnets (ALB), 2 private subnets (compute & data tiers), least-privilege security groups.
- **Compute**: ECS Fargate service (2–10 tasks with CPU target-tracking autoscaling) behind an Application Load Balancer probing `/health/ready`.
- **Database**: Amazon RDS PostgreSQL 16 Multi-AZ with encrypted storage and 7-day automated backups.
- **Cache**: Amazon ElastiCache Redis replication group (TLS + automatic failover) for cache-aside reads & sliding-window rate limiting.
- **Messaging**: Amazon MSK (Apache Kafka 3.7) with partitioned `orders.events`, `inventory.events`, and `shipments.events` topics.
- **Observability**: CloudWatch Container Insights + structured JSON logs (`/ecs/supplychainx-prod-backend`).

> **Production hardening checklist**: store `DATABASE_URL` and `db_password` in **AWS Secrets Manager** (injected via ECS `secrets` block), add NAT Gateways (or VPC endpoints for ECR/CloudWatch/Secrets Manager), and terminate TLS 1.3 via **AWS ACM** on the ALB listener.
