from backend.services import integration_client


def test_turbine_output_uses_performance_v1_route(monkeypatch):
    monkeypatch.setattr(integration_client.get_settings(), "gas_turbine_base", "http://peer:8011/")
    monkeypatch.setattr(integration_client, "_get", lambda url: {"requested_url": url})
    assert integration_client.fetch_turbine_output() == {
        "requested_url": "http://peer:8011/api/v1/integration/turbine-output"
    }
