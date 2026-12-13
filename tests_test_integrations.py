#!/usr/bin/env python3
"""Adaptadores modulares: sin configuración no rompen; eventos idempotentes."""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import integrations

FAM = {"id": 7, "phone": "+56900000001", "adult_name": "María", "child_name": "Tomás",
       "child_age": 6, "comuna": "Las Condes", "stage": "booked",
       "source": "meta_ads", "campaign": "abc1"}


class TestIntegrations(unittest.TestCase):
    def setUp(self):
        for k in list(os.environ):
            if k.startswith(("ESPOCRM_", "EASYAPPOINTMENTS_", "CHATWOOT_",
                             "ACTIVEPIECES_", "MATOMO_")):
                del os.environ[k]

    def test_sin_configuracion_no_rompe(self):
        self.assertTrue(integrations.espo_upsert_family(FAM).get("skipped"))
        self.assertTrue(integrations.easy_book_appointment(FAM, "2026-12-14T10:00:00", "2026-12-14T10:30:00").get("skipped"))
        self.assertTrue(integrations.chatwoot_handoff(FAM, "riesgo").get("skipped"))
        self.assertTrue(integrations.matomo_track("asesoria_agendada", FAM).get("skipped"))
        self.assertTrue(integrations.emit_event("asesoria.agendada", FAM).get("skipped"))

    def test_event_id_idempotente(self):
        a = integrations.emit_event("asesoria.agendada", FAM, ref="3")
        b = integrations.emit_event("asesoria.agendada", FAM, ref="3")
        c = integrations.emit_event("asesoria.agendada", FAM, ref="4")
        self.assertEqual(a["event_id"], b["event_id"])
        self.assertNotEqual(a["event_id"], c["event_id"])

    def test_status_todo_apagado(self):
        self.assertFalse(any(integrations.integrations_status().values()))


if __name__ == "__main__":
    unittest.main()
