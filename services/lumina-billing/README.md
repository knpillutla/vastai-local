# lumina-billing

Standalone **Billing, AI Credits & Multi-Provider Payment Orchestrator** (port `8769`).

Routes checkouts across pluggable isolated payment adapters (`stripe-payments:8771`, `paypal-payments:8772`, and future providers) with idempotent PostgreSQL wallet crediting.
