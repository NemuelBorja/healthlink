# Architecture diagrams (Mermaid)
Paste into https://mermaid.live or render in VS Code/GitHub, then export as PNG for Figures 1, 6 and 7.

## Figure 1 — Final multi-tenant system architecture
```mermaid
flowchart LR
  subgraph Browser[Browser - public and staff]
    UI[static/index.html single-page app]
  end
  subgraph Host[Single host - local deployment, trust boundary]
    API[Flask app.py - tenant context, RBAC, validation, audit hash chain]
    POOL[database.py - MySQL connection pool]
    PRI[(MySQL 8.4 schema healthlink - tenant_id ownership, FK, triggers, views)]
    NOS[(TinyDB document store: notification_events)]
    ETL[etl.py - on-demand batch]
    DW[(Warehouse tables dim_* / fact_* in the same MySQL schema)]
    BAK[(backups/ mysqldump + SHA-256)]
    REP[(Replica schema - snapshot copy)]
  end
  UI -- HTTP JSON + CSRF header --> API
  API --> POOL -- parameterised SQL --> PRI
  API -- best-effort event copy --> NOS
  PRI -- extract --> ETL --> DW
  DW -- /api/bi --> API
  PRI -- ha.backup --> BAK
  PRI -- ha.replicate --> REP
```

## Figure 6 — Replication, failover and backup topology
```mermaid
flowchart TB
  P[(Primary schema healthlink)] -- mysqldump logical backup, on demand --> B[(Verified backup + .sha256, keep 7)]
  P -- asynchronous snapshot replication, mysqldump into replica schema --> R[(Replica schema)]
  P -. failure .-> X{{Primary down}}
  X -- manual failover: start app with DB_NAME = replica schema --> R
  B -- ha.restore: checksum + completion marker, then load --> P2[(Restored primary)]
```

## Figure 7 — Deployment (all local; no cloud component implemented)
```mermaid
flowchart LR
  subgraph Local[Local machine / lab server]
    A[python app.py :5000] --- M[(MySQL 8.4 server :3306)]
    A --- D[(healthlink_events.json)]
  end
  U[Staff / patient browsers on LAN] -- HTTP --> A
```
All schemas (primary, replica, warehouse) live on the same MySQL server. The replica protects against schema loss, not host loss.
