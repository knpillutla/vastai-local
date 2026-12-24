# stripe-payments

Standalone, isolated **Stripe Payment Adapter** microservice (port `8771`).

- Set `STRIPE_SECRET_KEY` (and optional `STRIPE_WEBHOOK_SECRET`) to call live Stripe Checkout Sessions.
- Runs in safe `sandbox` mode when keys are unset for local development.
