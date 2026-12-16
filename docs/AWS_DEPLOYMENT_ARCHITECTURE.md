# SmartLoan AWS Deployment Architecture

[Open SmartLoan over HTTPS](https://smartloan.duckdns.org/)
[Check application health](https://smartloan.duckdns.org/api/health)

```mermaid
flowchart TB
    Browser["Browser with React frontend"]
    DNS["DuckDNS"]
    SG["EC2 security group"]

    Browser -.->|"Resolves smartloan.duckdns.org"| DNS
    Browser -->|"HTTPS on port 443"| SG
    SG --> Apache

    subgraph EC2["Amazon Linux EC2 instance"]
        Apache["Apache with Let's Encrypt TLS"]
        App["Gunicorn and Flask"]
        Frontend["React frontend build"]
        DB[("PostgreSQL")]

        Apache -->|"HTTP on localhost:5001"| App
        App -->|"Serves frontend assets"| Frontend
        App -->|"SQL on localhost:5432"| DB
    end
```
