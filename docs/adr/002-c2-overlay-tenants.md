# ADR-002: Per-Tenant VLAN Overlay with Tenant-Blind Core
Date: 2026-12-10  Owner: Huang Jie  Part: C2  Status: Accepted

## 1. Decision and why it matters to Teras Hub
Teras Hub will use separate VLAN-based overlays for the startup, university research, and building systems tenants. Tenant separation is implemented at the leaf switches, allowing the startup and research tenants to use overlapping IP addresses while preventing communication between different tenants.

## 2. Options considered
- Option A: Use separate VLAN tags for each tenant, classify traffic at the leaf switches, and keep the core switches tenant-blind.
- Option B: Use separate IP subnets for each tenant and rely on IP-based routing and access-control rules to enforce isolation.

## 3. Choice and evidence
Chose Option A because it supports overlapping IP addresses between startup and research tenants while maintaining Layer 2 isolation. VLAN classification is performed at the leaf switches, and the core switches forward traffic without needing to understand individual tenant identities.

Evidence:
- S3 and S4 flow tables show VLAN 1010 for startup, VLAN 1020 for research, and VLAN 1030 for building systems.
- `c2-isolation-test.txt` records the tenant isolation verification.
- `c2-backup-path.txt` records successful connectivity after disabling the primary link, with 10/10 ping replies and 0% packet loss.

## 4. Costs and what would make us change
- Cost: Each tenant requires separate VLAN configuration and corresponding forwarding rules. Configuration errors at the leaf switches could compromise tenant isolation.
- Revisit if: The network grows beyond the practical VLAN-based design, requires more complex inter-tenant communication, or needs centralized Layer 3 segmentation and policy enforcement.