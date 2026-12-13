import os, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["ARI_DB"] = tempfile.mktemp(suffix=".db")
import app

class AriSystemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        conn = app.db(); app.seed_demo_therapists(conn); conn.close()

    def test_flujo_completo_agenda_y_matching(self):
        r = app.handle_message("+56911111111",
            "Hola, soy María, mi hijo Tomás tiene 6 años, vivimos en Las Condes "
            "y le cuesta comunicarse y adaptarse en el colegio", source="meta_ads",
            campaign="ABC1-LasCondes")
        self.assertIn("asesoría", r["reply"].lower())
        self.assertIn("agenda:proponer_horarios", r["actions"])
        r = app.handle_message("+56911111111", "1")
        self.assertIn("agendada", r["reply"].lower())
        self.assertTrue(any(a.startswith("matching:") for a in r["actions"]))
        conn = app.db()
        self.assertEqual(conn.execute("SELECT COUNT(*) c FROM appointments WHERE status='booked'").fetchone()["c"], 1)
        m = conn.execute("SELECT * FROM matches ORDER BY score DESC").fetchone()
        self.assertEqual(m["status"], "pending_human_approval")  # nunca auto-asigna
        self.assertIn("Especialidad", m["reasons"])
        conn.close()

    def test_sin_precio_de_entrada_y_precio_tras_rechazo(self):
        r = app.handle_message("+56922222222", "Hola, ¿cuánto cuesta la terapia?")
        self.assertNotIn("$", r["reply"])
        r = app.handle_message("+56922222222", "No quiero llamada, solo dime el precio")
        self.assertIn("44.990", r["reply"]); self.assertIn("34.990", r["reply"])

    def test_tutor_shadow_nunca_precio(self):
        r = app.handle_message("+56933333333", "¿Cuánto cuesta el Tutor Shadow?")
        self.assertNotIn("$", r["reply"]); self.assertIn("asesoría", r["reply"].lower())

    def test_no_diagnostica_y_deriva(self):
        r = app.handle_message("+56944444444", "¿Mi hijo tiene autismo? ¿Qué diagnóstico es?")
        self.assertIn("no puedo diagnosticar", r["reply"].lower())
        conn = app.db()
        self.assertGreaterEqual(conn.execute(
            "SELECT COUNT(*) c FROM handoffs WHERE reason='consulta_clinica'").fetchone()["c"], 1)
        conn.close()

    def test_riesgo_deriva_inmediato(self):
        r = app.handle_message("+56955555555", "Es urgente, mi hijo se golpea la cabeza")
        self.assertIn("131", r["reply"])

    def test_idempotencia_webhook(self):
        a = app.handle_message("+56966666666", "Hola", external_id="msg-1")
        b = app.handle_message("+56966666666", "Hola", external_id="msg-1")
        self.assertTrue(b.get("duplicate"))

    def test_rafaga_60_familias_todas_respondidas(self):
        for i in range(60):
            r = app.handle_message(f"+5697777{i:04d}",
                f"Hola, soy Mamá{i}, mi hija Ana tiene 5 años, vivimos en Vitacura "
                "y tiene dificultades de lenguaje", source="meta_ads", campaign="rafaga")
            self.assertTrue(r["reply"])
        conn = app.db()
        n = conn.execute("SELECT COUNT(*) c FROM families WHERE campaign='rafaga'").fetchone()["c"]
        self.assertEqual(n, 60)
        conn.close()


class OllamaProviderTest(unittest.TestCase):
    def test_ollama_open_source_local(self):
        import io, json as _json
        from unittest.mock import patch
        fake = io.BytesIO(_json.dumps({"message": {"content": _json.dumps(
            {"reply": "TEXTO QUE NO DEBE SALIR", "extracted": {"child_name": "Tomás"},
             "intent": "informacion", "concern_categories": [], "urgency": "baja"})}}).encode())
        with patch.dict(os.environ, {"LLM_PROVIDER": "ollama",
                                     "OLLAMA_URL": "http://ollama:11434"}), \
             patch("urllib.request.urlopen", return_value=fake) as mocked:
            plan = app.llm_interpret({"stage": "new"}, "Hola", [])
            self.assertEqual(app.llm_provider(), "ollama")
            self.assertEqual(plan["extracted"]["child_name"], "Tomás")
            self.assertIn("/api/chat", mocked.call_args[0][0].full_url)

class DeepSeekProviderTest(unittest.TestCase):
    def test_deepseek_es_el_cerebro_principal(self):
        import io, json as _json
        from unittest.mock import patch
        fake = io.BytesIO(_json.dumps({"choices": [{"message": {"content": _json.dumps(
            {"reply": "CUESTA $1 Y TIENE AUTISMO", "actions": ["agendar"],
             "extracted": {"child_name": "Tomás", "child_age": 99, "comuna": "Narnia"},
             "intent": "precio", "concern_categories": ["TEA"], "urgency": "alta"})}}]}).encode())
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-key",
                                     "OLLAMA_URL": "http://ollama:11434"}), \
             patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LLM_PROVIDER", None)
            self.assertEqual(app.llm_provider(), "deepseek")
            with patch("urllib.request.urlopen", return_value=fake) as mocked:
                plan = app.llm_interpret({"stage": "new"}, "Hola", [])
            # La IA solo interpreta: su texto y acciones se descartan, y las
            # reglas sanean edad fuera de rango y comuna fuera de cobertura.
            self.assertNotIn("reply", plan); self.assertNotIn("actions", plan)
            self.assertEqual(plan["extracted"], {"child_name": "Tomás"})
            self.assertEqual(plan["intent"], "precio")
            self.assertIn("api.deepseek.com", mocked.call_args[0][0].full_url)

class ReglasMandanTest(unittest.TestCase):
    def test_ia_no_redacta_ni_decide(self):
        import io, json as _json
        from unittest.mock import patch
        fake = io.BytesIO(_json.dumps({"choices": [{"message": {"content": _json.dumps(
            {"reply": "Te lo dejo en $1, tu hijo tiene autismo, agenda mañana",
             "extracted": {"adult_name": "María", "child_name": "Tomás",
                           "child_age": 6, "comuna": "Las Condes"},
             "intent": "precio", "concern_categories": ["fonoaudiología"],
             "urgency": "media"})}}]}).encode())
        with patch.dict(os.environ, {"LLM_PROVIDER": "deepseek",
                                     "DEEPSEEK_API_KEY": "test-key"}), \
             patch("urllib.request.urlopen", return_value=fake):
            r = app.handle_message("+56988888888",
                "Soy María, mi hijo Tomás tiene 6 años, vivimos en Las Condes, "
                "le cuesta comunicarse, ¿cuánto cuesta?")
        self.assertNotIn("$1", r["reply"])
        self.assertNotIn("tiene autismo", r["reply"].lower())
        self.assertIn("asesoría", r["reply"].lower())   # respuesta de la regla
        self.assertTrue(any(a.startswith("ia_interpreta:deepseek") for a in r["actions"]))

if __name__ == "__main__":
    unittest.main(verbosity=2)
