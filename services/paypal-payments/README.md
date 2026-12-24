# paypal-payments

Standalone, isolated **PayPal Payment Adapter** microservice (port `8772`).

- Set `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET`, and `PAYPAL_ENV=sandbox|live` to use live PayPal Orders v2.
- Runs in safe local `sandbox` mode when credentials are unset.
