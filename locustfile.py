"""Locust load testing scenarios for Pulse API."""
from locust import HttpUser, between, task


class PulseUser(HttpUser):
    wait_time = between(1, 3)

    def on_start(self):
        # We just hit login to simulate load, we don't care about the token since MFA is required
        self.client.post(
            "/api/v1/auth/login/",
            json={
                "email": "owner@superstoree.com",
                "password": "TempPass123!",
            },
        )

    @task(10)
    def health_check(self):
        self.client.get("/health/")

    @task(5)
    def login_load_test(self):
        self.client.post(
            "/api/v1/auth/login/",
            json={
                "email": "owner@superstoree.com",
                "password": "TempPass123!",
            },
        )
